"""A dated owner observation can narrow a gap but cannot prove a trade."""
import hashlib
import json
import sqlite3

import pytest

from mission_agent.mission_control.evidence_manifests import EvidenceManifests, ManifestError
from mission_agent.mission_control.wallet_close_history import WalletCloseHistory
from test_frank_activity_paging import NOW, make_db
from test_frank_wallet_close_history import ACCOUNT, MINT, P, P22, WALLET, snapshot
from test_meme_holder_ranks import key


def receipt(slot, value, *, mint=MINT, owner=WALLET, program=P, decimals=6, address=ACCOUNT):
    info = {"owner": owner, "mint": mint, "tokenAmount": {"decimals": decimals, "amount": str(value)}}
    item = {"pubkey": address, "account": {"owner": program, "executable": False,
            "data": {"parsed": {"type": "account", "info": info}}}}
    data = json.dumps({"jsonrpc": "2.0", "id": 1, "result": {
        "context": {"slot": slot}, "value": [] if value is None else [item]}}).encode()
    return data, dict(slot=slot, wallet=WALLET, program_id=P, sha256_hex=hashlib.sha256(data).hexdigest())


def endpoints(tmp_path):
    history = WalletCloseHistory()
    history.add(snapshot(tmp_path, 30, 894672623, 0))
    history.add(snapshot(tmp_path, 10, 123, 0))
    return history


def test_delayed_original_and_owner_points_are_distinct(tmp_path):
    history = endpoints(tmp_path)
    for when in [27, 13, 27]:
        raw, binding = receipt(when, 894370574)
        history.add_owner_snapshot(raw, **binding)
    gap, = history.gaps()
    assert [v["slot"] for v in gap["checkpoints"]] == [13, 27]
    assert [(s["from_slot"], s["to_slot"], s["change_raw"]) for s in gap["intervals"]] == [
        (10, 13, "894370574"), (27, 30, "302049")]
    assert gap["unobserved_change_raw"] == "894672623"
    assert gap["transaction_signature"] is gap["classification"] is gap["cost_raw"] is None
    history.add(snapshot(tmp_path, 11, 0, 894370574))
    narrowed, = history.gaps()
    assert narrowed["unobserved_change_raw"] == "302049"
    history.add(snapshot(tmp_path, 29, 894370574, 894672623))
    assert not list(history.gaps())
    assert history.summary()["full_chain_verified"] is False


@pytest.mark.parametrize("kwargs", [{"slot": 10}, {"slot": 30}, {"slot": 31}, {"slot": 4},
                                    {"mint": key(971)}, {"address": key(991)}, {"decimals": 8}, {"value": None}])
def test_outside_or_unmatched_points_are_not_used(tmp_path, kwargs):
    history = endpoints(tmp_path)
    data, ref = receipt(**{"slot": 11, "value": 42, **kwargs})
    history.add_owner_snapshot(data, **ref)
    gap, = history.gaps()
    assert gap["checkpoints"] == [] and len(gap["intervals"]) == 1


@pytest.mark.parametrize("problem", ["wrong_slot", "hash", "owner", "program", "duplicate_key", "duplicate_account",
                                     "negative", "float", "uint64", "boolean"])
def test_reject_unbound_points(tmp_path, problem):
    data, ref = receipt(15, 100)
    if problem == "wrong_slot":
        ref["slot"] += 1
    if problem == "hash":
        ref["sha256_hex"] = "a" * 64
    if problem == "owner":
        data, ref = receipt(15, 100, owner=key(771))
    if problem == "program":
        ref["program_id"] = P22
    if problem in ("negative", "float", "uint64"):
        data, ref = receipt(15, {"negative": -1, "float": 1.1, "uint64": 2**64}[problem])
    if problem == "boolean":
        data, ref = receipt(15, 4, decimals=True)
    if problem == "duplicate_key":
        data = data.replace(b'"id":', b'"id": 1, "id":')
        ref["sha256_hex"] = hashlib.sha256(data).hexdigest()
    if problem == "duplicate_account":
        doc = json.loads(data)
        doc["result"]["value"] *= 2
        data = json.dumps(doc).encode()
        ref["sha256_hex"] = hashlib.sha256(data).hexdigest()
    history = endpoints(tmp_path)
    with pytest.raises(ValueError):
        history.add_owner_snapshot(data, **ref)
    assert next(history.gaps())["checkpoints"] == []


def test_zero_net_can_hide_two_unexplained_changes(tmp_path):
    history = WalletCloseHistory()
    history.add(snapshot(tmp_path, 2, 10, 0))
    history.add(snapshot(tmp_path, 9, 0, 30))
    data, ref = receipt(7, 2**61 + 1)
    history.add_owner_snapshot(data, **ref)
    data2, ref2 = receipt(7, 2**61 + 2)
    with pytest.raises(ValueError, match="CONFLICTING_OWNER_SNAPSHOT"):
        history.add_owner_snapshot(data2, **ref2)
    gap, = history.gaps()
    assert gap["unobserved_change_raw"] == "0"
    assert [v["change_raw"] for v in gap["intervals"]] == [str(2**61 + 1), str(-(2**61 + 1))]


def test_manifest_gap_is_bound_to_right_row_and_immutable(tmp_path):
    root = tmp_path / "raw"
    root.mkdir()
    left, right = snapshot(root, 10, 100, 0), snapshot(root, 40, 803474923, 440)
    source = tmp_path / "ledger.sqlite"
    make_db(source, 0)

    def insert(original):
        f = original["fact"]
        with sqlite3.connect(source) as db:
            db.execute("INSERT INTO signatures VALUES(?,?,?,?,?,?,?,?)",
                       (WALLET, f["signature"], "frank", f["slot"], f["event_at"], None,
                        original["raw_sha256"], json.dumps({"classification": "UNKNOWN_NEEDS_REVIEW"})))

    insert(left)
    insert(right)
    store = EvidenceManifests(tmp_path / "store", source, archive_root=root, clock=lambda: NOW)
    receipts = [receipt(20, 803474923)]
    old = store.create("facts", "one", owner_receipts=receipts)
    with pytest.raises(ManifestError, match="IDEMPOTENCY_CONFLICT"):
        store.create("facts", "one", owner_receipts=[receipt(21, 803474923)])
    page = store.activity(old["manifest_id"], limit=1)
    assert page["balance_gap_count"] == 1
    gap, = page["rows"][0]["balance_gaps_before"]
    assert gap["right"] == right["fact"]["signature"]
    assert gap["left_sha256"] == left["raw_sha256"] and gap["right_sha256"] == right["raw_sha256"]
    assert gap["intervals"] == [{"from_slot": 10, "to_slot": 20, "from_raw": "0",
                                 "to_raw": "803474923", "change_raw": "803474923"}]
    older = store.activity(old["manifest_id"], cursor=page["next_cursor"], limit=1)
    assert older["rows"][0]["balance_gaps_before"] == []
    insert(snapshot(root, 14, 0, 803474923))
    new = store.create("facts", "two", old["manifest_id"], owner_receipts=receipts)
    assert store.activity(new["manifest_id"])["balance_gap_count"] == 0
    assert store.activity(old["manifest_id"], limit=1) == page


def test_single_slot_identity_conflict_is_atomic(tmp_path):
    history = endpoints(tmp_path)
    data, ref = receipt(18, 33)
    history.add_owner_snapshot(data, **ref)
    other, ref2 = receipt(18, 33, mint=key(173))
    with pytest.raises(ValueError, match="CONFLICTING_OWNER_SNAPSHOT"):
        history.add_owner_snapshot(other, **ref2)
    assert next(history.gaps())["checkpoints"] == [
        dict(slot=18, raw="33", decimals=6, sha256=ref["sha256_hex"])]
