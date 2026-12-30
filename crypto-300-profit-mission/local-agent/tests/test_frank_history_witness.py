"""Independent signature checks. Never infer completeness from a matching balance."""
from contextlib import closing
from copy import deepcopy
import json
from pathlib import Path

import pytest

from mission_agent.mission_control.history_recovery import RecoveryStore, match, project, reference
from mission_agent.mission_control.history_witness import CheckedHistory, HistoryDisagreement, agree
from mission_agent.mission_control.history_worker import HistoryWorker
from mission_agent.mission_control.evidence_manifests import EvidenceManifests
from mission_agent.mission_control.wallet_cost_fifo import build_cost_ledger
from test_frank_history_recovery import (ACCOUNT, NOW, WALLET, Source, gap, insert, item, make_db,
                                         sig, snapshot)


def fixture(name):
    # Two real route shapes with synthetic keys, signatures, slots, block times
    # and no original instruction data. Keep instruction order and integer flows.
    row = json.loads((Path(__file__).parent / "fixtures/frank_offsetting_routes.json").read_bytes())[name]
    tx = row["tx"]
    ref = dict(signature=tx["transaction"]["signatures"][0], slot=tx["slot"],
               blockTime=tx["blockTime"], err=None, confirmationStatus="finalized",
               transactionIndex=tx["transactionIndex"])
    return tx, ref, row["target"]


def test_round_trip_hidden_by_equal_balances_and_truncated_first_page(tmp_path):
    buy, a, target = fixture("route_buy")
    sell, b, other = fixture("route_sale")
    assert target == other
    window = dict(gap(), **target, left_slot=100, right_slot=104, next_pre_raw="0")
    primary = Source([b], [a], [], sell, buy, account=target["account"])
    peer = Source([b, a], [a], [], sell, buy, account=target["account"])
    with closing(RecoveryStore(tmp_path).db) as db:
        assert not match(db, window)
    store = RecoveryStore(tmp_path)
    store.enqueue(window)
    for i in range(5):
        if i == 2:
            store.db.close()
            store = RecoveryStore(tmp_path)
        store.tick(CheckedHistory(store.db, primary, peer, i), i, source="dual-rpc")
        if i < 4:
            assert not match(store.db, window)
    rows = match(store.db, window)["observations"]
    assert [(x["classification"], x["change_raw"]) for x in rows] == [
        ("BUY", "4561981676928"), ("SELL", "-4561981676928")]
    assert [t["economic_exchange"]["quotes"][0]["raw_delta"] for t in rows] == [
        "-24079740696", "23843839578"]
    assert [r[2]["before"] for r in primary.requests[:3]] == [window["right"], b["signature"], a["signature"]]
    assert all(o["maxSupportedTransactionVersion"] == 1 for m, _, o in peer.requests[3:])
    store.db.execute("DELETE FROM pages WHERE cursor=?", (a["signature"],))
    with pytest.raises(ValueError, match="UNFINISHED"):
        match(store.db, window)
    store.db.close()


def test_credited_stablecoin_and_two_outgoing_legs_use_net_proceeds():
    tx, ref, target = fixture("net_sale")
    row = project(tx, reference(ref), target)
    assert row["classification"] == "SELL" and row["cost_raw"] is None
    amount = row["economic_exchange"]["quotes"][0]["raw_delta"]
    assert int(amount) == 3444730865 - 7578407 - 7732436
    bad = deepcopy(tx)
    bad["transaction"]["message"]["instructions"][2]["parsed"]["info"]["tokenAmount"]["amount"] = "1"
    assert project(bad, reference(ref), target)["economic_exchange"] is None


def test_zero_only_worker_attaches_new_evidence_without_creating_balance_gap(tmp_path):
    source = tmp_path / "forward.sqlite"
    raw = tmp_path / "raw"
    raw.mkdir()
    make_db(source, 0)
    a, buy = item(6, 20, 0, 50)
    b, sell = item(7, 30, 50, 0)
    info = sell["transaction"]["message"]["instructions"][0]["parsed"]["info"]
    info.update(source=ACCOUNT, destination=info["source"], amount="50")
    insert(source, snapshot(raw, 10, 19, 0))
    rpc = Source([b, a], [], sell, buy)
    worker = HistoryWorker(tmp_path, WALLET, rpc)
    assert worker.cycle(1)["status"] == "IDLE" and not rpc.requests
    insert(source, snapshot(raw, 40, 0, 9))
    store = EvidenceManifests(tmp_path/"artifacts", source, archive_root=raw, clock=lambda: NOW)
    old = store.create("facts", "a")
    before = store.activity(old["manifest_id"])
    for turn in range(2, 6):
        status = worker.cycle(turn)
    assert status["windows"] == {"BRIDGED": 1}
    new = store.create("facts", "b", old["manifest_id"])
    page = store.activity(new["manifest_id"])
    assert page["balance_gap_count"] == before["balance_gap_count"] == 0
    assert store.activity(old["manifest_id"]) == before
    assert page["account_recovery"]["signature_windows"] == 1
    assert page["account_recovery"]["bridged"] == 0
    assert page["account_recovery"]["signed_buys"] == page["account_recovery"]["signed_sells"] == 0
    _, rows = store.cost_input(new["manifest_id"])
    asset, = build_cost_ledger(rows)["assets"]
    assert [(x["slot"], x["delta_raw"]) for x in asset["movements"] if 10 < x["slot"] < 40] == [
        (20, "50"), (30, "-50")]
    assert not asset["realized"]
    assert worker.cycle(3600)["status"] == "IDLE"
    worker.db.close()


@pytest.mark.parametrize("field", ["slot", "blockTime", "signature", "transactionIndex", "err", "empty"])
def test_conflicting_indexes_never_fetch_or_label_a_trade(tmp_path, field):
    a, _ = item(3, 20, 0, 9)
    a.update(transactionIndex=7)
    b = dict(a)
    if field != "empty":
        b[field] = dict(slot=21, blockTime=NOW-5, signature=sig(5), transactionIndex=6, err="Aborted")[field]
    store = RecoveryStore(tmp_path)
    window = dict(gap(), next_pre_raw="0")
    store.enqueue(window)
    pair = CheckedHistory(store.db, Source([a]), Source([] if field == "empty" else [b]), 0)
    store.tick(pair, 0)
    assert store.db.execute("SELECT status FROM witness_checks").fetchone()[0] == "CONFLICT"
    assert not store.db.execute("SELECT 1 FROM members").fetchone()
    assert not match(store.db, window)
    store.db.close()


def test_peer_throttle_and_restart_only_retry_missing_side(tmp_path):
    a, tx = item(5, 20, 0, 105)
    primary = Source([a], [], tx)
    second = Source([a], [], RuntimeError("429"), tx)
    store = RecoveryStore(tmp_path)
    store.enqueue(gap())
    for i in range(3):
        store.tick(CheckedHistory(store.db, primary, second, i), i)
    assert not match(store.db, gap())
    store.db.close()
    store = RecoveryStore(tmp_path)
    assert store.tick(CheckedHistory(store.db, primary, second, 61), 61) is None
    store.tick(CheckedHistory(store.db, primary, second, 62), 62)
    assert match(store.db, gap())
    assert len(primary.requests) == 3 and len(second.requests) == 4
    store.db.close()


def test_differences_beyond_explicit_truncated_log_prefix_rejected():
    _, a = item(3, 20, 0, 9)
    a["meta"]["logMessages"] = ["Program success", "Log truncated"]
    b = deepcopy(a)
    b["meta"]["logMessages"][1] = "Program log: rest"
    assert agree("getTransaction", a, b) == a
    b["meta"]["logMessages"][0] = "different"
    with pytest.raises(HistoryDisagreement):
        agree("getTransaction", a, b)
    b["meta"]["logMessages"][0] = "Program success"
    b["meta"]["postTokenBalances"][0]["uiTokenAmount"]["amount"] = "10"
    with pytest.raises(HistoryDisagreement):
        agree("getTransaction", a, b)


def test_balanced_suffix_still_fetched_after_visible_gap_is_explained(tmp_path):
    a, original = item(3, 30, 0, 105)
    b, second = item(2, 25, 0, 0)
    rpc = Source([a], [b], [], original, second)
    store = RecoveryStore(tmp_path)
    store.enqueue(gap())
    for turn in range(5):
        store.tick(rpc, turn)
    assert [o["signature"] for o in match(store.db, gap())["observations"]] == [sig(2), sig(3)]
    store.db.close()


def test_already_indexed_failed_signature_does_not_hide_missing_credit(tmp_path):
    from mission_agent.mission_control.history_recovery import freeze_windows
    import sqlite3
    a, original = item(5, 20, 0, 105)
    b, failed = item(6, 30, 105, 105)
    failed["meta"]["err"] = b["err"] = "AlreadyProcessed"
    window = dict(gap(), status="UNATTRIBUTED_BALANCE_CHANGE")
    store = RecoveryStore(tmp_path)
    store.enqueue(window)
    rpc = Source([b, a], [], failed, original)
    for n in range(4):
        store.tick(rpc, n)
    store.db.close()

    class History:
        def gaps(self, *, include_flat):
            yield window

    with closing(sqlite3.connect(":memory:")) as frozen:
        frozen.execute("CREATE TABLE signatures(wallet,signature)")
        frozen.execute("INSERT INTO signatures VALUES(?,?)", (WALLET, b["signature"]))
        summary = freeze_windows(tmp_path, frozen, History())
        assert summary["body_count"] == summary["bridged"] == 1
        assert summary["remaining"] == 0 and summary["signed_buys"] == 0


def test_same_slot_order_requires_unique_index():
    from mission_agent.mission_control.history_recovery import reconcile
    g = dict(gap(), next_pre_raw="0")
    row = dict(slot=22, status="VERIFIED", pre="0", post="5", closed=False, decimals=6, transactionIndex=3)
    back = dict(row, pre="5", post="0", transactionIndex=4)
    assert reconcile(g, [row, back])
    for order in (None, 1, 3):
        assert not reconcile(g, [row, dict(back, transactionIndex=order)])
