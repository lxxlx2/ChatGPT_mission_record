"""Account-only recovery is separate from live decisions and immutable past facts."""
from contextlib import closing
from copy import deepcopy
import gzip
import hashlib
import json
import sqlite3

import pytest

from mission_agent.mission_control.evidence_manifests import EvidenceManifests
from mission_agent.mission_control.history_recovery import RecoveryStore, encode, match, reconcile
from mission_agent.mission_control.history_worker import HistoryWorker
from mission_agent.mission_control.wallet_activity import connect
from mission_agent.mission_control.wallet_cost_fifo import build_cost_ledger
from test_frank_activity_paging import NOW, make_db
from test_frank_recovered_observation import clip
from test_frank_wallet_close_history import ACCOUNT, MINT, P, WALLET, snapshot


def sig(n):
    return "1"*63 + "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"[n]


def item(n, slot, pre, post):
    ref = dict(signature=sig(n), slot=slot, blockTime=NOW, err=None, confirmationStatus="finalized")
    tx = clip(before=str(pre), after=str(post), program=P)
    tx.update(slot=slot, blockTime=NOW)
    tx["transaction"]["signatures"] = [sig(n)]
    message = tx["transaction"]["message"]
    message["accountKeys"][1]["pubkey"] = ACCOUNT
    message["instructions"][0]["parsed"]["info"].update(destination=ACCOUNT, amount=str(post-pre))
    for side in ("pre","post"):
        tx["meta"][side+"TokenBalances"][0].update(owner=WALLET,mint=MINT)
    return ref,tx


def gap():
    return dict(wallet=WALLET, account=ACCOUNT, mint=MINT, program_id=P, decimals=6,
                left=sig(0), right=sig(9), left_slot=10, right_slot=40, post_raw="0", next_pre_raw="105",
                left_sha256="a"*64, right_sha256="b"*64)


class Source:
    def __init__(self, *answers, account=ACCOUNT):
        self.account = account
        self.answers = list(answers)
        self.requests = []

    def call(self, method, params):
        target, opts = params
        assert opts["commitment"] == "finalized"
        if method == "getSignaturesForAddress":
            assert target == self.account and opts["before"] and opts["until"]
        else:
            assert method == "getTransaction" and opts["encoding"] == "jsonParsed"
        self.requests.append((method,target,opts))
        assert self.answers, "unexpected RPC"
        value = self.answers.pop(0)
        if isinstance(value, Exception):
            raise value
        return value


def test_short_pages_reboot_mid_capture_and_frozen_identity(tmp_path):
    a, first = item(1, 20, 0, 95)
    b, last = item(2, 30, 95, 105)
    rpc = Source([b], [a], [], last, first)
    store = RecoveryStore(tmp_path)
    g = gap()
    key = store.enqueue(g)
    for now in range(2):
        assert store.tick(rpc,now) == key
    assert not match(store.db,g)
    store.db.close()
    store = RecoveryStore(tmp_path)
    assert store.enqueue(g) == key
    for now in (5,6,7):
        store.tick(rpc,now)
    assert store.tick(rpc,100000) is None
    assert [r[2]["before"] for r in rpc.requests[:3]] == [sig(9),b["signature"],a["signature"]]
    assert all(r[2]["until"] == g["left"] for r in rpc.requests[:3])
    assert [r[1] for r in rpc.requests[3:]] == [b["signature"],a["signature"]]
    assert [e["change_raw"] for e in match(store.db,g)["observations"]] == ["95","10"]
    assert not match(store.db,dict(g,left_sha256="3"*64))
    assert not match(store.db,dict(g,checkpoints=[dict(slot=25,raw="96")]))
    # The shared WAL connection uses explicit transactions. Isolate the two corruption probes.
    store.db.execute("BEGIN IMMEDIATE")
    store.db.execute("UPDATE pages SET digest='0'")
    with pytest.raises(ValueError,match="INVALID_RECOVERY_PAGE"):
        match(store.db,g)
    store.db.rollback()
    assert match(store.db, g)
    store.db.execute("UPDATE originals SET body=x'00'")
    with pytest.raises(ValueError,match="DIGEST_MISMATCH"):
        match(store.db,g)
    store.db.close()


def test_retry_throttle_null_and_another_body_first(tmp_path):
    a, first = item(1, 20, 0, 95)
    b, last = item(2, 30, 95, 105)
    rpc = Source(RuntimeError("429"), [b,a], [], None, first, last)
    store = RecoveryStore(tmp_path)
    store.enqueue(gap())
    store.tick(rpc,0)
    store.db.close()
    store = RecoveryStore(tmp_path)
    assert store.tick(rpc,59) is None
    for now in (60,61,62,63):
        store.tick(rpc,now)
    assert store.db.execute("SELECT sig FROM originals").fetchone()[0] == sig(1)
    assert not match(store.db,gap())
    store.tick(rpc,181)
    assert not match(store.db,gap())
    store.tick(rpc,182)
    assert match(store.db,gap())
    assert [target for _,target,_ in rpc.requests[3:]] == [sig(2),sig(1),sig(2)]
    store.db.close()


def test_empty_index_not_complete_and_late_publication(tmp_path):
    a, original = item(1, 20, 0, 105)
    store = RecoveryStore(tmp_path)
    store.enqueue(gap())
    rpc = Source([], [a], [], original)
    for now in (0,1):
        store.tick(rpc,now)
    assert not match(store.db,gap())
    assert store.tick(rpc,3600) is None
    for now in (3601,3602,3603):
        store.tick(rpc,now)
    assert match(store.db,gap())
    store.db.close()


@pytest.mark.parametrize("bad", ["repeat","old","future","wrong_order","unfinalized","boundary","bad_sig"])
def test_bad_page_rejected_atomically(tmp_path,bad):
    a,_ = item(1,20,0,105)
    b = dict(a,signature=sig(2),slot=18)
    if bad == "repeat": b.update(signature=a["signature"])
    if bad == "old": b.update(slot=9)
    if bad == "future": b.update(slot=42)
    if bad == "wrong_order": b.update(slot=21)
    if bad == "unfinalized": b.update(confirmationStatus="confirmed")
    if bad == "boundary": b.update(signature=gap()["left"])
    if bad == "bad_sig": b.update(signature="fake")
    store=RecoveryStore(tmp_path)
    store.enqueue(gap())
    rpc=Source([a,b])
    store.tick(rpc,0)
    assert not store.db.execute("SELECT 1 FROM members").fetchone()
    assert tuple(store.db.execute("SELECT cursor,state,failures FROM jobs").fetchone())==(sig(9),"PAGE",1)
    assert store.tick(rpc,59) is None
    store.db.close()


def test_never_accept_net_only_or_unordered_same_slot():
    row = dict(slot=22,status="VERIFIED",pre="0",post="5",closed=False,decimals=6,transactionIndex=100)
    right = dict(row,pre="5",post="105",transactionIndex=105)
    assert reconcile(gap(),[row,right])
    for change in (dict(transactionIndex=None),dict(transactionIndex=99),dict(slot=40),
                   dict(pre="9"),dict(decimals=7),dict(status="PARTIAL"),dict(closed=True)):
        assert not reconcile(gap(),[row,dict(right,**change)])
    assert not reconcile(gap(),[row,dict(row,status="FAILED",pre="9",post="9"),right])
    assert not reconcile(gap(),[dict(row,pre="7",post="12"),right])


def insert(source, original):
    f = original["fact"]
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("INSERT INTO signatures VALUES(?,?,?,?,?,?,?,?)",
                   (WALLET, f["signature"], "frank", f["slot"], f["event_at"], None,
                    original["raw_sha256"], encode({"classification":"UNKNOWN_NEEDS_REVIEW","mint":MINT})))


def test_incremental_from_local_neighbor_to_snapshot_and_fifo(tmp_path):
    raw = tmp_path/"raw"
    raw.mkdir()
    source = tmp_path/"forward.sqlite"
    make_db(source,0)
    left = snapshot(raw,10,100,0)
    insert(source,left)
    row, tx = item(4,20,0,105)
    rpc = Source([row],[],tx)
    worker = HistoryWorker(tmp_path,WALLET,rpc)
    assert worker.cycle(1)["status"] == "IDLE" and not rpc.requests
    insert(source,snapshot(raw,40,105,110))
    digest = hashlib.sha256(source.read_bytes()).digest()
    manifests = EvidenceManifests(tmp_path/"artifacts",source,archive_root=raw,clock=lambda:NOW)
    prior = manifests.create("facts","before")
    old = manifests.activity(prior["manifest_id"])
    assert old["balance_gap_count"] == 1
    assert worker.cycle(2)["outstanding"] == 1
    worker.db.close()
    worker = HistoryWorker(tmp_path,WALLET,rpc)
    assert worker.cycle(3)["outstanding"] == 1
    assert worker.cycle(4)["windows"] == {"BRIDGED":1}
    assert worker.cycle(10000)["outstanding"] == 0 and len(rpc.requests)==3
    after = manifests.create("facts","after",prior["manifest_id"])
    page = manifests.activity(after["manifest_id"],limit=1)
    assert page["balance_gap_count"] == 0 and page["account_recovery"]["body_count"] == 1
    event, = page["rows"][0]["recovered_windows"][0]["observations"]
    assert event["classification"] == "TRANSFER_IN" and event["cost_raw"] is None
    assert manifests.activity(prior["manifest_id"]) == old
    _,rows = manifests.cost_input(after["manifest_id"])
    asset, = build_cost_ledger(rows)["assets"]
    assert not any(m["kind"]=="RECONCILIATION_UNKNOWN" for m in asset["movements"])
    assert any(m["kind"]=="INFLOW_UNKNOWN_COST" and m["delta_raw"]=="105" for m in asset["movements"])
    assert all(lot["costs"] is None for lot in asset["lots"])
    bad = deepcopy(rows)
    next(r for r in bad if r["recovered_windows"])["recovered_windows"][0]["left_sha256"]="0"*64
    with pytest.raises(ValueError,match="ENDPOINT_MISMATCH"):
        build_cost_ledger(bad)
    assert hashlib.sha256(source.read_bytes()).digest()==digest
    worker.db.close()


def test_missing_hash_bound_original_restored_only_to_sidecar(tmp_path):
    raw=tmp_path/"raw"
    raw.mkdir()
    source=tmp_path/"forward.sqlite"
    make_db(source,0)
    event=snapshot(raw,13,12,15)
    path=raw/(event["fact"]["signature"]+".json.gz")
    tx=json.loads(gzip.decompress(path.read_bytes()))
    path.unlink()
    rpc=Source(dict(tx,slot=33),tx)
    worker=HistoryWorker(tmp_path,WALLET,rpc)
    worker.cycle(0)
    insert(source,event)
    digest=source.read_bytes()
    assert worker.cycle(1)["outstanding"]==1
    assert worker.cycle(2)["outstanding"]==1
    assert worker.cycle(61)["originals"]=={"RECOVERED":1}
    manifests=EvidenceManifests(tmp_path/"artifacts",source,archive_root=raw,clock=lambda:NOW)
    facts=manifests.create("facts","now")
    assert facts["counts"]["archive_replay"]["verified"]==1
    assert not path.exists() and digest==source.read_bytes()
    worker.db.close()


@pytest.mark.parametrize("issue", ["missing_both", "missing_ledger"])
def test_reference_only_signature_is_recovered_without_creating_alerts(tmp_path, issue):
    raw = tmp_path / "raw"
    raw.mkdir()
    source = tmp_path / "forward.sqlite"
    make_db(source, 0)
    event = snapshot(raw, 26, 17, 26)
    signature = event["fact"]["signature"]
    path = raw / (signature + ".json.gz")
    tx = json.loads(gzip.decompress(path.read_bytes()))
    path.unlink()
    with closing(sqlite3.connect(source)) as db, db:
        db.executescript("""
            CREATE TABLE frank_reference(wallet, signature, slot, block_time, tx_err, issue);
            CREATE TABLE outbox(signature);
            CREATE TABLE signals(signature);
        """)
        db.executemany("INSERT INTO frank_reference VALUES(?,?,?,?,?,?)", [
            (WALLET, signature, 26, tx["blockTime"], "null", issue),
            (WALLET, sig(3), 27, tx["blockTime"], "null", "detection_not_durable"),
        ])
    digest = source.read_bytes()
    bad = deepcopy(tx)
    bad["meta"]["err"] = {"InstructionError": [1, "InvalidArgument"]}
    rpc = Source(bad, tx)
    first = HistoryWorker(tmp_path, WALLET, rpc)
    assert first.cycle(1)["outstanding"] == 1
    first.db.close()
    second = HistoryWorker(tmp_path, WALLET, rpc)
    assert second.cycle(60)["outstanding"] == 1
    assert second.cycle(61)["originals"] == {"RECOVERED": 1}
    assert second.cycle(5000)["outstanding"] == 0
    assert [(m, k) for m, k, _ in rpc.requests] == [("getTransaction", signature)] * 2
    body, proof = second.db.execute("SELECT body,digest FROM originals WHERE sig=?", (signature,)).fetchone()
    assert json.loads(body) == tx and proof == event["raw_sha256"]
    assert digest == source.read_bytes() and not path.exists()
    second.db.close()


def test_uninspected_signatures_remain_pending_after_local_batch(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    source = tmp_path / "forward.sqlite"
    make_db(source, 0)
    rpc = Source(*[[] for _ in range(64)])
    worker = HistoryWorker(tmp_path, WALLET, rpc)
    worker.cycle(0)
    template = snapshot(raw, 10, 10, 10)
    tx = json.loads(gzip.decompress((raw / (template["fact"]["signature"] + ".json.gz")).read_bytes()))
    for n in range(65):
        signature = "1" * 62 + sig(6 + n // 10)[-1] + sig(n % 10)[-1]
        tx["transaction"]["signatures"] = [signature]
        tx["slot"] = 100 + n
        body = encode(tx).encode()
        (raw / (signature + ".json.gz")).write_bytes(gzip.compress(body))
        insert(source, dict(fact=dict(signature=signature, slot=tx["slot"], event_at=tx["blockTime"]),
                            raw_sha256=hashlib.sha256(body).hexdigest()))
    status = worker.cycle(1)
    assert status["status"] == "PENDING" and status["uninspected"] == 1
    assert worker.cycle(2)["uninspected"] == 0
    for turn in range(3, 64):
        assert worker.cycle(turn)["status"] == "PENDING"
    assert worker.cycle(64)["status"] == "IDLE"
    assert worker.cycle(65)["windows"] == {"EMPTY_INDEX": 64}
    assert len(set(r[2]["before"] for r in rpc.requests)) == 64
    worker.db.close()


def test_wal_reader_sees_atomic_page_and_rolls_back_member_failure(tmp_path):
    store = RecoveryStore(tmp_path)
    with closing(store.db) as db:
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert db.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
        store.enqueue(gap())
        ref, _ = item(1, 20, 0, 105)
        db.execute("""CREATE TEMP TRIGGER reject_member BEFORE INSERT ON members
                      BEGIN SELECT RAISE(ABORT, 'reject test member'); END""")
        with pytest.raises(sqlite3.IntegrityError, match="reject test member"):
            store.tick(Source([ref]), 1)
        assert not db.in_transaction
        assert not db.execute("SELECT 1 FROM pages").fetchone()
        assert db.execute("SELECT cursor FROM jobs").fetchone()[0] == gap()["right"]
        db.execute("DROP TRIGGER reject_member")
        with closing(sqlite3.connect(db.execute("PRAGMA database_list").fetchone()[2])) as reader:
            reader.execute("BEGIN")
            assert not reader.execute("SELECT 1 FROM members").fetchone()
            store.tick(Source([ref]), 2)
            assert not reader.execute("SELECT 1 FROM pages").fetchone()
            reader.rollback()
            assert reader.execute("SELECT sig FROM members").fetchone()[0] == ref["signature"]
            assert reader.execute("SELECT count(*) FROM pages").fetchone()[0] == 1


def test_history_error_survives_reopen_without_endpoint_text(tmp_path):
    from mission_agent.frank.rpc import RPCFailure
    from mission_agent.mission_control.history_worker import retry_summary
    make_db(tmp_path / "forward.sqlite", 0)
    worker = HistoryWorker(tmp_path, WALLET, Source(RPCFailure(429)))
    with closing(worker.db):
        worker.store.enqueue(gap())
        assert worker.cycle(1)["last_error"] == "PAGE:RPCFailure:429"
    worker = HistoryWorker(tmp_path, WALLET, Source([]))
    with closing(worker.db):
        assert worker.cycle(2)["last_error"] == "PAGE:RPCFailure:429"
        assert worker.cycle(62)["last_error"] is None
    for exc in (RPCFailure("https://secret.invalid/key"), ValueError("secret"), OSError("secret")):
        err = retry_summary(exc)
        assert err["status"] == "RETRY_PENDING" and err["last_error"] and "secret" not in str(err)


def test_history_opt_in_distinct_host_and_interruptible_shutdown(tmp_path, monkeypatch):
    from mission_agent.mission_control import history_worker as hw
    import threading
    make_db(tmp_path / "forward.sqlite", 0)
    for endpoint in (None, hw.PUBLIC, "https://api.mainnet-beta.solana.com./rpc"):
        single = hw.BackgroundHistory(tmp_path, WALLET, endpoint)
        assert single.secondary is None
        assert single.close()["source_count"] == 1
    endpoint = "https://offline.example/secret"
    both = hw.BackgroundHistory(tmp_path, WALLET, endpoint)
    entered = threading.Event()

    def stalled_cycle(worker, now):
        assert worker.rpc.endpoint == hw.PUBLIC and worker.independent.endpoint == endpoint
        entered.set()
        worker.rpc.sleep(60)
        pytest.fail("shutdown must interrupt backoff")

    monkeypatch.setattr(hw.HistoryWorker, "cycle", stalled_cycle)
    both.tick()
    assert entered.wait(5)
    thread = both.thread
    assert both.tick()["source_count"] == 2 and both.thread is thread
    stopped = both.close()
    assert stopped["last_error"] == "INTERRUPTED" and "secret" not in str(stopped)
    assert not thread.is_alive()
    assert both.tick() == stopped and both.thread is thread


def test_local_neighbours_late_slot_no_body_rescan(tmp_path):
    from mission_agent.mission_control.history_worker import Neighbours
    source = tmp_path / "forward.sqlite"
    make_db(source, 0)
    with closing(sqlite3.connect(source, isolation_level=None)) as db:
        db.row_factory = sqlite3.Row
        index = Neighbours()
        row = dict(wallet=WALLET, slot=50, sig=sig(0))
        def add(n, slot, mint=MINT, person="frank"):
            db.execute("INSERT INTO signatures VALUES(?,?,?,?,?,?,?,?)",
                       (WALLET, sig(n), person, slot, NOW, None, "x", encode({"legs":[{"mint":mint}]})))
        add(1, 70)
        add(2, 10)
        add(3, 20, person="other")
        add(4, 30, mint=MINT + "1")
        index.refresh(db, WALLET)
        add(5, 40)
        add(6, 50)
        queries = []
        db.set_trace_callback(queries.append)
        index.refresh(db, WALLET)
        assert [[r["slot"] for r in side if r] for side in index.sides(db, row, MINT)] == [[40, 10], [50, 70]]
        assert "rowid>4" in queries[0] and "instr(" not in " ".join(queries).lower()
