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


def _round():
    buy, a, target = fixture("route_buy")
    sell, b, _ = fixture("route_sale")
    return dict(gap(), **target, left_slot=100, right_slot=104, next_pre_raw="0"), a, buy, b, sell


def _paired(store, primary, peer, *turns):
    for turn in turns:
        store.tick(CheckedHistory(store.db, primary, peer, turn), turn)


@pytest.mark.parametrize("reverse", [False, True])
def test_longer_page_tail_cannot_vanish_across_restart(tmp_path, reverse):
    window, a, buy, b, sell = _round()
    x = dict(a, signature=sig(4))
    primary = Source([b], [a], [x], account=window['account'])
    peer = Source([b, x], [a], [x], account=window['account'])
    if reverse:
        primary, peer = peer, primary
    store = RecoveryStore(tmp_path)
    store.enqueue(window)
    _paired(store, primary, peer, 0)
    store.db.close()
    store = RecoveryStore(tmp_path)
    _paired(store, primary, peer, 1)
    assert store.db.execute("SELECT 1 FROM witness_checks WHERE status='CONFLICT'").fetchone()
    assert [r[0] for r in store.db.execute("SELECT sig FROM members")] == [b["signature"]]
    assert not match(store.db, window)
    _paired(store, primary, peer, 61)
    assert {r[0] for r in store.db.execute("SELECT sig FROM members")} == {b["signature"], x["signature"]}
    store.db.close()


@pytest.mark.parametrize("stage", ["index", "body"])
def test_known_conflict_cannot_fall_back_to_single_source(tmp_path, stage):
    window, a, buy, b, sell = _round()
    store = RecoveryStore(tmp_path)
    store.enqueue(window)
    if stage == "index":
        pa, pb = [[b, a]], [[b, dict(a, signature=sig(4))]]
    else:
        bad = deepcopy(sell)
        bad["meta"]["fee"] += 1
        pa, pb = [[b, a], [], sell], [[b, a], [], bad]
    correct = [[b, a], [], sell, buy] if stage == "index" else [sell, buy]
    primary = Source(*pa, *correct, account=window["account"])
    peer = Source(*pb, *correct, account=window["account"])
    _paired(store, primary, peer, *range(len(pa)))
    store.db.close()
    store = RecoveryStore(tmp_path)
    single = Source(*correct, account=window["account"])
    for turn in range(65, 70):
        store.tick(single, turn)
    assert not match(store.db, window) and not single.requests
    assert store.db.execute("SELECT 1 FROM witness_checks WHERE status='CONFLICT'").fetchone()
    _paired(store, primary, peer, *range(300, 300+len(correct)))
    assert match(store.db, window)
    assert not store.db.execute("SELECT 1 FROM witness_checks WHERE status='CONFLICT'").fetchone()
    store.db.close()


def test_single_source_cache_needs_peer_original_before_bridge(tmp_path):
    from mission_agent.mission_control.history_recovery import encode, sha
    window, a, buy, b, sell = _round()
    store = RecoveryStore(tmp_path)
    store.enqueue(window)
    with store.db:
        for ref, tx in ((a, buy), (b, sell)):
            store.db.execute("INSERT INTO originals VALUES(?,?,?,?)",
                             (ref["signature"], encode(tx).encode(), sha(tx), 'solana-public'))
    primary = Source([b, a], [], account=window["account"])
    peer = Source([b, a], [], sell, buy, account=window["account"])
    _paired(store, primary, peer, 0, 1, 2)
    assert not match(store.db, window)
    _paired(store, primary, peer, 3)
    assert match(store.db, window)
    assert len(primary.requests) == 2 and len(peer.requests) == 4
    store.db.close()


@pytest.mark.parametrize("late", [True, False])
def test_delayed_empty_index_rechecked_once(tmp_path, late):
    window, a, buy, b, sell = _round()
    store = RecoveryStore(tmp_path)
    store.enqueue(window)
    replies = [[], [b, a], [], sell, buy] if late else [[], []]
    primary, peer = (Source(*replies, account=window["account"]) for _ in range(2))
    _paired(store, primary, peer, 0, 3599)
    assert len(primary.requests) == 1 and not match(store.db, window)
    store.db.close()
    store = RecoveryStore(tmp_path)
    _paired(store, primary, peer, 3600, 3601, 3602, 3603, 100000)
    assert bool(match(store.db, window)) == late
    assert len(primary.requests) == len(peer.requests) == len(replies)
    store.db.close()


def test_two_matching_wrong_bodies_do_not_block_late_correction(tmp_path):
    row, tx = item(1, 20, 0, 105)
    store = RecoveryStore(tmp_path)
    store.enqueue(gap())
    primary, peer = (Source([row], [], dict(tx, slot=21), tx) for _ in range(2))
    _paired(store, primary, peer, 0, 1, 2)
    assert not match(store.db, gap())
    _paired(store, primary, peer, 62)
    assert match(store.db, gap())
    assert len(primary.requests) == len(peer.requests) == 4
    store.db.close()


@pytest.mark.parametrize("order", ["body", "first", "second"])
def test_same_slot_order_needs_agreement_independent_of_provider_order(tmp_path, order):
    window, a, buy, b, sell = _round()
    for obj in (a, buy, b, sell):
        obj["slot"] = 102
    a["transactionIndex"] = buy["transactionIndex"] = 0
    b["transactionIndex"] = sell["transactionIndex"] = 1
    bare = deepcopy([b, a])
    for r in bare:
        r.pop("transactionIndex")
    if order != "body":
        for tx in (buy, sell):
            tx.pop("transactionIndex")
    store = RecoveryStore(tmp_path)
    store.enqueue(window)
    primary = Source([b, a] if order == "first" else bare, [], sell, buy, account=window["account"])
    peer = Source([b, a] if order == "second" else bare, [], sell, buy, account=window["account"])
    _paired(store, primary, peer, 0, 1, 2, 3)
    result = match(store.db, window)
    assert bool(result) == (order == "body")
    if result:
        assert [r['transactionIndex'] for r in result['observations']] == [0, 1]
    store.db.close()


def test_only_failed_signature_closes_equal_window_without_trade(tmp_path):
    window = dict(gap(), next_pre_raw="0")
    row, tx = item(1, 20, 0, 0)
    tx['meta']['err'] = row['err'] = 'AlreadyProcessed'
    store = RecoveryStore(tmp_path)
    store.enqueue(window)
    primary, peer = (Source([row], [], tx) for _ in range(2))
    _paired(store, primary, peer, 0, 1, 2, 7200)
    obs, = match(store.db, window)['observations']
    assert obs['status'] == 'FAILED' and obs['cost_raw'] is None and obs['classification'] is None
    assert len(primary.requests) == len(peer.requests) == 3
    store.db.close()


def test_cached_signature_list_after_peer_rate_limit_survives_restart(tmp_path):
    row, tx = item(1, 20, 0, 105)
    store = RecoveryStore(tmp_path)
    store.enqueue(gap())
    primary = Source([row], [], tx)
    peer = Source(RuntimeError("rate limited"), [row], [], tx)
    _paired(store, primary, peer, 0)
    store.db.close()
    store = RecoveryStore(tmp_path)
    _paired(store, primary, peer, 60, 61, 62)
    assert match(store.db, gap())
    assert len(primary.requests) == 3 and len(peer.requests) == 4
    store.db.close()


def test_pair_upgrade_cannot_erase_prior_single_signature(tmp_path):
    window, a, buy, b, sell = _round()
    store = RecoveryStore(tmp_path)
    store.enqueue(window)
    store.tick(Source([b], account=window["account"]), 0)
    primary, peer = (Source([], [b, a], [], sell, buy, account=window["account"]) for _ in range(2))
    _paired(store, primary, peer, 1)
    assert store.db.execute('SELECT state FROM jobs').fetchone()[0] == "UNRESOLVED"
    _paired(store, primary, peer, 3601, 3602, 3603, 3604)
    assert match(store.db, window)
    store.db.close()


def test_same_slot_local_bounds_require_verified_transaction_indices(tmp_path):
    import gzip
    from test_frank_wallet_close_history import replay
    from mission_agent.mission_control.wallet_close_history import WalletCloseHistory
    from mission_agent.mission_control.history_recovery import bounds, reconcile
    raw = tmp_path/"raw"
    raw.mkdir()
    source = tmp_path/"forward.sqlite"
    make_db(source, 0)
    def ordered(tag, index, pre, post):
        event = snapshot(raw, 15, pre, post, tag=tag)
        payload = json.loads(gzip.decompress((raw/(event["fact"]["signature"]+".json.gz")).read_bytes()))
        return replay(raw, dict(payload, transactionIndex=index), tag=tag)
    left = ordered(18, 0, 9, 0)
    right = ordered(14, 5, 0, 7)
    history = WalletCloseHistory()
    history.add(right)
    history.add(left)
    window, = history.gaps(include_flat=True)
    assert bounds(window)["left_index"] == 0 and bounds(window)["right_index"] == 5
    for bad in [None, 0, False]:
        with pytest.raises(ValueError):
            bounds(dict(window, right_index=bad))
    a, incoming = item(1, 15, 0, 50)
    b, outgoing = item(2, 15, 50, 0)
    info = outgoing["transaction"]["message"]["instructions"][0]["parsed"]["info"]
    info.update(source=ACCOUNT, destination=info["source"], amount="50")
    a["transactionIndex"] = 2
    b["transactionIndex"] = 4
    insert(source, right)
    primary, peer = (Source([b,a], [], outgoing, incoming) for _ in range(2))
    worker = HistoryWorker(tmp_path, WALLET, primary, independent=peer)
    worker.cycle(0)
    insert(source, left)
    for turn in range(1, 5):
        health = worker.cycle(turn)
    assert health['windows'] == {'BRIDGED': 1}
    rows = match(worker.db, window)['observations']
    assert [r['change_raw'] for r in rows] == ['50', '-50']
    assert not reconcile(window, [dict(rows[0], transactionIndex=0), rows[1]])
    assert not reconcile(window, [rows[0], dict(rows[1], transactionIndex=5)])
    assert not reconcile(window, [rows[0], dict(rows[1], transactionIndex=None)])
    worker.db.close()


@pytest.mark.parametrize("name,side", [("route_buy", "BUY"), ("route_sale", "SELL")])
def test_recovered_target_and_payment_share_one_index(monkeypatch, name, side):
    from mission_agent.frank.parser import ParsedTransaction
    tx, ref, target = fixture(name)
    seen = []
    init = ParsedTransaction.__init__

    def measured(self, raw):
        seen.append(raw)
        init(self, raw)

    monkeypatch.setattr(ParsedTransaction, "__init__", measured)
    observed = project(tx, reference(ref), target)
    assert observed["classification"] == side and observed["economic_exchange"]["quotes"]
    assert seen == [tx]
