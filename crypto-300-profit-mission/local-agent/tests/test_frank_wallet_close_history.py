"""Bound archive replay for holder-specific close and continuity evidence."""
import gzip
import hashlib
import json
import sqlite3

import pytest

from mission_agent.mission_control.archived_wallet_facts import read_archived_fact
from mission_agent.mission_control.ata_backfill import B58
from mission_agent.mission_control.evidence_manifests import EvidenceManifests
from mission_agent.mission_control.wallet_close_history import WalletCloseHistory
from test_frank_activity_paging import NOW, make_db
from test_frank_token_closures import ACCOUNT, AUTHORITY, MINT, P, P22, REFUND, WALLET, fragment


def replay(root, tx, wallet=WALLET, tag=1):
    sig = "1" * 63 + B58[tag]
    tx["transaction"]["signatures"] = [sig]
    tx["blockTime"] = 1700000000
    tx["meta"].update(fee=0, logMessages=[])
    for entry in tx["transaction"]["message"]["accountKeys"]:
        entry.update(signer=entry["pubkey"] == wallet)
    data = json.dumps(tx, sort_keys=True, separators=(",", ":")).encode()
    (root / (sig + ".json.gz")).write_bytes(gzip.compress(data))
    row = {"wallet": wallet, "sig": sig, "class": "UNKNOWN_NEEDS_REVIEW", "slot": tx["slot"],
           "at": tx["blockTime"], "raw_sha256": hashlib.sha256(data).hexdigest()}
    result = read_archived_fact(root, row)
    assert result["status"] == "VERIFIED"
    return result


@pytest.mark.parametrize("label,wallet,shape,init,delegate,recreated", [
    ("delegated", WALLET, "pre_only", 0, 1, 0),
    ("temporary", WALLET, "neither", 1, 0, 0),
    ("reopened", AUTHORITY, "both", 0, 0, 1),
])
def test_minimized_archived_spl_lifetimes(tmp_path, label, wallet, shape, init, delegate, recreated):
    item = replay(tmp_path, fragment(label), wallet)
    history = WalletCloseHistory([MINT])
    history.add(item)
    row, = history.accounts()
    assert (row["account"], row["wallet"], row["mint"], row["program_id"]) == (ACCOUNT, wallet, MINT, P)
    assert (row["observations"], row[shape], row["closes"], row["initialized_closes"],
            row["other_authority_closes"], row["reinitialized_after_close"]) == (1, 1, 1, init, delegate, recreated)
    assert row["zero_pre"] == int(shape != "neither")
    assert row["zero_post"] == int(shape == "both")
    assert row["unexplained_pre_only"] == 0
    assert history.summary()["full_chain_verified"] is False


@pytest.mark.parametrize("wallet", [AUTHORITY, REFUND])
def test_no_attribution_to_authority_or_destination(tmp_path, wallet):
    history = WalletCloseHistory()
    history.add(replay(tmp_path, fragment("delegated"), wallet))
    assert history.summary()["closes"] == 0
    assert history.accounts() == []


def snapshot(root, slot, pre, post, *, program=P, tag=None):
    tx = fragment("delegated")
    tx["slot"] = slot
    meta = tx["meta"]
    meta["innerInstructions"] = []
    for side, amount in (("pre", pre), ("post", post)):
        meta[side + "Balances"][1] = int(amount is not None)
        meta[side + "TokenBalances"] = [] if amount is None else [
            {"owner": WALLET, "mint": MINT, "programId": program, "accountIndex": 1,
             "uiTokenAmount": {"amount": str(amount), "decimals": 6}}]
    return replay(root, tx, tag=tag or slot)


def test_missing_sides_zero_and_balance_breaks_are_distinct(tmp_path):
    history = WalletCloseHistory()
    for item in (snapshot(tmp_path, 13, 2**60, 0), snapshot(tmp_path, 12, None, 2**60 + 3),
                 snapshot(tmp_path, 17, 0, None), snapshot(tmp_path, 19, None, 0)):
        history.add(item)
    row, = history.accounts()
    assert (row["first_pre"], row["last_post"], row["zero_pre"], row["zero_post"]) == (None, "0", 1, 2)
    assert (row["both"], row["post_only"], row["pre_only"], row["unexplained_pre_only"]) == (1, 2, 1, 1)
    assert (row["closes"], row["balance_discontinuities"]) == (0, 1)
    gap, = row["balance_gaps"]
    assert (gap["left_slot"], gap["right_slot"], gap["unobserved_change_raw"]) == (12, 13, "-3")
    # Recover an intervening observation out of ingestion order.
    history.add(snapshot(tmp_path, 15, 0, 10))
    assert history.summary()["balance_discontinuities"] == 2
    assert history.summary()["observations"] == 5


def test_no_order_guessed_across_same_slot_or_programs(tmp_path):
    history = WalletCloseHistory()
    for item in (snapshot(tmp_path, 1, 1, 22), snapshot(tmp_path, 2, 23, 24),
                 snapshot(tmp_path, 2, 25, 26, tag=3), snapshot(tmp_path, 4, 97, 98, program=P22)):
        history.add(item)
    rows = {row["program_id"]: row for row in history.accounts()}
    assert rows[P]["last_slot"] == 2
    assert rows[P]["last_signature"] is None and rows[P]["last_post"] is None
    assert rows[P22]["last_post"] == "98"
    assert (history.summary()["same_slot_groups"], history.summary()["balance_discontinuities"]) == (1, 0)


def test_unverified_failed_and_unassigned_are_not_credited(tmp_path):
    history = WalletCloseHistory()
    history.add({"status": "UNAVAILABLE", "reason": "ARCHIVE_NOT_FOUND"})
    history.add({"status": "UNRESOLVED", "reason": "ARCHIVE_HASH_MISMATCH"})
    tx = fragment("delegated")
    tx["meta"]["err"] = {"InstructionError": [0, "Custom"]}
    history.add(replay(tmp_path, tx))
    tx = fragment("delegated")
    tx["meta"]["preTokenBalances"] = []
    pending = replay(tmp_path, tx, tag=2)
    history.add(pending)
    counts = history.summary()
    assert (counts["missing_archives"], counts["unresolved_archives"], counts["failed_transactions"]) == (1, 1, 1)
    assert (counts["closes"], counts["pending_closes"], counts["unattributed_closes"]) == (0, 1, 1)
    selected = WalletCloseHistory([MINT])
    selected.add(pending)
    selected.add(replay(tmp_path, fragment("delegated"), tag=3))
    excluded = WalletCloseHistory([REFUND])
    excluded.add(pending)
    excluded.add(replay(tmp_path, fragment("delegated"), tag=3))
    assert selected.summary()["closes"] == 1 and not excluded.accounts()
    assert selected.summary()["pending_closes"] == excluded.summary()["pending_closes"] == 0
    assert excluded.summary()["unattributed_closes"] == 1


def test_overlap_deduplicates_and_conflicting_originals_stop(tmp_path):
    history = WalletCloseHistory()
    item = snapshot(tmp_path, 1, 42, 10)
    history.add(item)
    history.add(item)
    assert (history.summary()["observations"], history.summary()["duplicate_archives"]) == (1, 1)
    with pytest.raises(ValueError, match="CONFLICTING_ARCHIVED_TRANSACTION"):
        history.add(snapshot(tmp_path, 1, 42, 11))


def test_manifest_recovers_delayed_close_without_changing_prior_snapshot(tmp_path):
    archive = tmp_path / "raw"
    archive.mkdir()
    opening = snapshot(archive, 85, None, 0, tag=2)
    delayed = replay(archive, fragment("delegated"))
    closing_path = archive / (delayed["fact"]["signature"] + ".json.gz")
    staged = closing_path.rename(tmp_path / "staged.gz")
    source = tmp_path / "source.sqlite"
    make_db(source, 0)
    with sqlite3.connect(source) as db:
        for original in (delayed, opening):
            fact = original["fact"]
            db.execute("INSERT INTO signatures VALUES(?,?,?,?,?,?,?,?)",
                       (WALLET, fact["signature"], "frank", fact["slot"], fact["event_at"], None,
                        original["raw_sha256"], json.dumps({"classification": "UNKNOWN_NEEDS_REVIEW"})))
    before = source.read_bytes()
    manifests = EvidenceManifests(tmp_path / "audit", source, archive_root=archive, clock=lambda: NOW)
    partial = manifests.create("facts", "partial")
    summary = partial["counts"]["wallet_close_history"]
    assert (summary["missing_archives"], summary["zero_post"], summary["closes"]) == (1, 1, 0)
    frozen = manifests.activity(partial["manifest_id"])
    staged.rename(closing_path)
    recovered = manifests.create("facts", "recovered", partial["manifest_id"])
    counts = recovered["counts"]["wallet_close_history"]
    assert (counts["missing_archives"], counts["closes"], counts["other_authority_closes"]) == (0, 1, 1)
    assert (counts["post_only"], counts["pre_only"], counts["accounts"], counts["observations"]) == (1, 1, 1, 2)
    assert manifests.activity(partial["manifest_id"]) == frozen
    assert source.read_bytes() == before
