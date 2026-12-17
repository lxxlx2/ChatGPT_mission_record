"""Temporary Ledgers and actual pending/verified projections. Only the wire is simulated."""
from contextlib import closing
import gzip
import json
import sqlite3
import threading
from urllib.error import HTTPError

import pytest

from mission_agent.meme.holder_ranks import _b58
from mission_agent.mission_control.frank_buys import read_buys
from mission_agent.mission_control.frank_category_history import FrankCategoryHistory
from mission_agent.mission_control.frank_category_index import DIRECTORY, HISTORY_NAME, detail_url, read_index
from mission_agent.signals.auto_buy_category import KeylessBuyCategory
from mission_agent.signals.buy_admission import BuyDeliveryGate
from mission_agent.signals.classifier import classify
from mission_agent.signals.store import Ledger
from test_frank_category_index import receipt, write
from test_frank_rebuild_buys import AS_OF, MINT, UNKNOWN, BP, config, put
from test_frank_route_receipt import _route, SIGNATURE, WALLET, MINT as ROUTE_MINT
from test_frank_scanner_continuity import Source, start, buy, ANCHOR, SEED, SAME, WALLET as SCANNER_WALLET


def listing(*pairs):
    return json.dumps([dict(id=key, platforms={"solana": mint}) for key, mint in pairs]).encode()


class History:
    def __init__(self, path):
        self.root, self.db = path, path / "ledger.sqlite"
        self.cfg = path / "assets"
        self.index = path / "frank-buy-category-index.json"
        self.now, self.calls, self.answers = AS_OF, [], []

    def page(self, **kw):
        return read_buys(self.db, self.cfg, as_of=self.now, category_index_path=self.index,
                         archive_root=self.root / "raw", **kw)

    def fetch(self, url):
        self.calls.append(url)
        response = self.answers.pop(0)
        if isinstance(response, BaseException):
            raise response
        if isinstance(response, int):
            raise HTTPError(url, response, "fixture", {"Retry-After": "131"}, None)
        return response

    def worker(self, **kw):
        return FrankCategoryHistory(kw.get("buys", self.page), self.db, self.root,
                                    fetch_url=kw.get("fetch", self.fetch), clock=lambda: self.now)

    def tick(self, elapsed=0):
        self.now += elapsed
        return self.worker().run_once()["status"]

    def queue(self):
        with closing(sqlite3.connect(self.root / HISTORY_NAME)) as db:
            return db.execute("""SELECT mint,buys,scope,outcome,retry_at FROM history_queue
                                 WHERE active=1 ORDER BY mint""").fetchall()


def test_history_pagination_migration_rollback_and_manual_conflict(tmp_path):
    h = History(tmp_path)
    conflict, manual, extra, timed = [_b58(bytes([n])*32) for n in (80, 81, 82, 83)]
    config(h.cfg)
    doc = json.loads(h.cfg.read_text())
    doc["records"].append(dict(doc["records"][0], mint=manual, status="PENDING"))
    h.cfg.write_text(json.dumps(doc))
    write(h.index, receipt("Meme", "Stablecoins", mint=conflict), receipt("Unrelated"))
    l = Ledger(h.db)
    for i in range(35):
        put(l, 4000+i, mint=UNKNOWN)
    for i, mint in enumerate([MINT, BP, conflict, manual, extra, timed]):
        put(l, 5000+i, mint=mint)
    KeylessBuyCategory(l.db)
    l.db.executemany("""INSERT INTO buy_category_keyless_pending
                     (mint,trade_rowid,buy_slot,block_time,outcome,retry_at)
                     VALUES(?,1,1,?,'SOURCE_NO_RECORD',?)""",
                     [(timed, AS_OF-1, AS_OF+3600), (extra, AS_OF-1, None)])
    before = list(l.db.iterdump())
    assert not any(key.startswith("_") for row in h.page(days="all", scope="pending")["rows"] for key in row)
    assert not (h.root / HISTORY_NAME).exists()
    stats = h.worker().discover()
    assert stats == dict(buys=36, mints=2, lookup_mints=1, lookup_buys=1, recheck_mints=1, recheck_buys=35,
                         live_mints=1, live_buys=1, blocked_mints=2, blocked_buys=2)
    prior = h.queue()
    assert h.worker().discover() == stats

    def interrupted(**kw):
        if kw["cursor"]:
            return {"status": "UNAVAILABLE"}
        return h.page(**kw)

    with pytest.raises(ValueError, match="INCOMPLETE_PENDING"):
        h.worker(buys=interrupted).discover()
    assert h.queue() == prior and not h.calls
    assert list(l.db.iterdump()) == before
    l.db.close()


def test_replayed_route_automatic_label_preserves_no_payment_and_cannot_send(tmp_path):
    h = History(tmp_path)
    raw = _route(change=312, prior=48)
    h.now = raw["blockTime"] + 5
    event = classify(SIGNATURE, raw, WALLET)
    ledger = Ledger(h.db)
    ledger.put("frank", event, event["evidence"]["raw_transaction_sha256"], "fixture")
    archive = tmp_path / "raw"
    archive.mkdir()
    (archive / (SIGNATURE + ".json.gz")).write_bytes(gzip.compress(json.dumps(raw).encode()))
    h.cfg.write_text(json.dumps(dict(version=1, records=[])))
    write(h.index, receipt("Unknown", mint=ROUTE_MINT, key="route", observed_at=h.now-1))
    baseline = (list(ledger.db.iterdump()), h.index.read_bytes())
    h.answers = [listing(("router-token", ROUTE_MINT)),
                 receipt("Solana Meme", mint=ROUTE_MINT, key="router-token")["body"].encode()]
    assert h.worker().discover()["recheck_buys"] == 1
    assert h.tick() == "DIRECTORY"
    assert h.tick(60) == "VERIFIED_MEME"
    assert h.calls == [DIRECTORY, detail_url("router-token")] and all(ROUTE_MINT not in url for url in h.calls)
    verified, = h.page(days="all")["rows"]
    assert verified["signature"] == SIGNATURE and verified["paid"] is verified["spent_usd"] is None
    assert not h.page(days="all", scope="pending")["rows"] and h.tick(600) == "IDLE"
    gate = BuyDeliveryGate(h.cfg, clock=lambda: h.now)
    signal = dict(person_id="frank", delivery_mode="LIVE", triggering_signature=SIGNATURE, latest_trade_signature=SIGNATURE,
                  latest_buy_signature=SIGNATURE, mint=ROUTE_MINT, triggered_at=h.now)
    assert gate.block_reason(ledger.db, signal) == "MEME_QUALIFICATION_UNPROVEN"
    assert baseline == (list(ledger.db.iterdump()), h.index.read_bytes())
    with closing(sqlite3.connect(h.root / HISTORY_NAME)) as db:
        with db:
            db.execute("UPDATE history_receipts SET record=json_set(record,'$.sha256','bogus')")
    assert not h.page(days="all")["rows"]
    ledger.db.close()


def test_late_multileg_original_contributes_each_purchase_only_once(tmp_path):
    h = History(tmp_path)
    source = Source()
    ledger, scanner = start(tmp_path, source)
    scanner.cycle(SCANNER_WALLET)
    source.pages[None] = [ANCHOR, SAME, SEED]
    source.records[SAME["signature"]] = buy(SAME, (UNKNOWN, MINT))
    assert scanner.cycle(SCANNER_WALLET)["late_trade_reviews"] == 1
    before = list(ledger.db.iterdump())
    def repeated(**kw):
        data = h.page(**kw)
        data["rows"] *= 2
        return data
    assert h.worker(buys=repeated).discover()["buys"] == 2
    assert {row[0] for row in h.queue()} == {MINT, UNKNOWN}
    assert list(ledger.db.iterdump()) == before
    ledger.db.close()


def test_restart_after_crash_and_429_cannot_repeat_until_due(tmp_path):
    h = History(tmp_path)
    ledger = Ledger(h.db)
    put(ledger, 6000, mint=UNKNOWN)
    key = "token-6000"
    h.answers = [SystemExit(), 429, listing((key, UNKNOWN)), TimeoutError(),
                 receipt("Meme", key=key)["body"].encode()]
    with pytest.raises(SystemExit):
        h.tick()
    assert h.tick(119) == "SOURCE_BACKOFF"
    assert h.tick(1) == "RATE_LIMITED" and h.tick(130) == "SOURCE_BACKOFF"
    assert h.tick(1) == "DIRECTORY" and h.tick(59) == "SOURCE_BACKOFF"
    assert h.tick(1) == "SOURCE_ERROR" and h.tick(59) == "SOURCE_BACKOFF"
    assert h.tick(1) == "VERIFIED_MEME"
    assert h.calls == [DIRECTORY] * 3 + [detail_url(key)] * 2
    assert h.page(days="all")["rows"][0]["mint"] == UNKNOWN
    ledger.db.close()


def test_no_unique_directory_identity_missing_label_and_corrupt_detail_stay_pending(tmp_path):
    h = History(tmp_path)
    ledger = Ledger(h.db)
    for n, mint in enumerate([MINT, UNKNOWN, BP]):
        put(ledger, 7000+n, mint=mint)
    directory = listing(("ambiguous", MINT), ("more", MINT), ("awaiting", UNKNOWN))
    h.answers = [directory, receipt("Meme", key="awaiting", mint=BP)["body"].encode(),
                 receipt("AI", key="awaiting")["body"].encode()]
    assert h.tick() == "DIRECTORY"
    assert sum(r[3] == "NO_UNIQUE_MATCH" for r in h.queue()) == 2
    assert h.tick(60) == "INVALID_RESPONSE" and not read_index(h.index, h.now)
    assert h.tick(4 * 3600 - 1) == "IDLE" and h.tick(1) == "PENDING"
    assert h.calls == [DIRECTORY, detail_url("awaiting"), detail_url("awaiting")]
    assert h.tick(3600) == "IDLE"
    assert len(h.page(days="all", scope="pending")["rows"]) == 3
    assert read_index(h.index, h.now)[UNKNOWN].status == "PENDING"
    ledger.db.close()


def test_new_scanner_buy_preempts_directory_and_in_flight_history_result(tmp_path):
    h = History(tmp_path)
    l = Ledger(h.db)
    put(l, 8000, mint=UNKNOWN)
    scanner = KeylessBuyCategory(l.db, clock=lambda: h.now)
    h.answers = [listing(("waiting", UNKNOWN))]
    l.db.execute("INSERT INTO buy_category_source_state VALUES('coingecko-keyless',?)", (h.now + 72,))
    assert h.tick(71) == "LIVE_PRIORITY"
    put(l, 8001, mint=MINT)
    assert h.tick(1) == "LIVE_PRIORITY"
    scanner._discover()
    assert h.tick(1) == "LIVE_PRIORITY" and not h.calls
    l.db.execute("UPDATE buy_category_keyless_pending SET outcome='SOURCE_NO_RECORD',retry_at=?", (h.now + 7200,))
    assert h.tick(1) == "DIRECTORY"
    h.now += 60
    def intervening(url):
        assert url == detail_url("waiting")
        put(l, 8002, mint=UNKNOWN)
        scanner._discover()
        return receipt("Meme", key="waiting")["body"].encode()
    assert h.worker(fetch=intervening).run_once()["status"] == "SUPERSEDED"
    assert not read_index(h.index, h.now) and h.worker().discover()["live_mints"] == 2
    l.db.close()


def test_concurrent_background_reservations_without_open_dashboard(tmp_path):
    h = History(tmp_path)
    l = Ledger(h.db)
    put(l, 9000, mint=UNKNOWN)
    entered, release = threading.Event(), threading.Event()
    def held(url):
        assert url == DIRECTORY
        entered.set()
        assert release.wait(5)
        return listing(("isolated", UNKNOWN))
    with h.worker(fetch=held):
        try:
            assert entered.wait(5)
            assert h.tick() == "SOURCE_BACKOFF" and not h.calls
        finally:
            release.set()
    assert h.queue()[0][3] == "MATCHED"
    l.db.close()


def test_one_directory_shared_across_migrations_restart_and_detail_rate_limit(tmp_path):
    h = History(tmp_path)
    ledger = Ledger(h.db)
    put(ledger, 9100, mint=UNKNOWN)
    h.answers = [listing(("early", UNKNOWN), ("late", MINT)), 429,
                 receipt("Stablecoins", mint=MINT, key="late")["body"].encode(),
                 receipt("Meme", mint=UNKNOWN, key="early")["body"].encode()]
    assert h.tick() == "DIRECTORY" and h.tick(60) == "RATE_LIMITED"
    put(ledger, 9101, mint=MINT)
    assert h.worker().discover()["mints"] == 2
    assert h.tick(130) == "SOURCE_BACKOFF"
    assert h.tick(1) == "EXCLUDED"
    assert h.tick(60) == "VERIFIED_MEME"
    assert h.calls == [DIRECTORY, detail_url("early"), detail_url("late"), detail_url("early")]
    assert not h.page(days="all", scope="pending")["rows"]
    assert [r["mint"] for r in h.page(days="all")["rows"]] == [UNKNOWN]
    ledger.db.close()


def test_cache_corruption_and_duplicate_keys_cannot_prove_directory_miss(tmp_path):
    h = History(tmp_path)
    ledger = Ledger(h.db)
    put(ledger, 9200, mint=UNKNOWN)
    h.answers = [listing(("other", BP)), b'[{"id":"x","id":"duplicate","platforms":{}}]',
                 listing(("current", MINT)), 404]
    assert h.tick() == "DIRECTORY"
    with closing(sqlite3.connect(h.root / HISTORY_NAME)) as db:
        with db:
            db.execute("UPDATE current_directory SET body=?", (listing(("bad-cache", MINT)),))
    put(ledger, 9201, mint=MINT)
    assert h.tick(60) == "INVALID_RESPONSE"
    assert h.tick(60) == "DIRECTORY"
    assert h.tick(60) == "NO_RECORD"
    assert h.calls == [DIRECTORY, DIRECTORY, DIRECTORY, detail_url("current")]
    assert len(h.page(days="all", scope="pending")["rows"]) == 2
    ledger.db.close()


@pytest.mark.parametrize("dormant", [None, "SOURCE_AUTH_REQUIRED", "SOURCE_FORBIDDEN",
                                     "ALREADY_CLASSIFIED", "VERIFIED_MEME"])
def test_mixed_preupgrade_history_has_no_orphan_and_never_replays_mail(tmp_path, dormant):
    """Upgrade a populated ledger, then race both workers against a fresh buy."""
    from functools import partial
    from mission_agent.signals.category_capture import capture
    from mission_agent.signals.category_evidence import COINGECKO_SOLANA
    from mission_agent.signals.engine import Engine
    from mission_agent.signals.policy import load_policy
    from mission_agent.signals.scanner import Scanner
    from test_frank_auto_buy_category import Reply
    from test_frank_v1 import POLICY

    h = History(tmp_path)
    old, missing, late, excluded, manual, conflict, fresh, stale = (
        _b58(bytes([n])*32) for n in range(111, 119))
    source = Source()
    ledger, scanner = start(tmp_path, source)
    db = ledger.db
    scanner.cycle(SCANNER_WALLET)
    source.pages[None] = [ANCHOR, SAME, SEED]
    source.records[SAME["signature"]] = buy(SAME, (late,))
    assert scanner.cycle(SCANNER_WALLET)["late_trade_reviews"] == 1
    assert db.execute("SELECT alert_reason FROM signatures WHERE signature=?",
                      (SAME["signature"],)).fetchone()[0] == "LATE_ACTIVE_TRADE_REVIEW"

    # Real signed route ingestion leaves only a signature and an archived raw
    # transaction. Neither it nor the late purchase has a trades row.
    route = _route(change=312, prior=48)
    h.now = route["blockTime"] + 20
    route_source = Source()
    route_source.pages[None] = [dict(signature=SIGNATURE, slot=route["slot"],
                                     blockTime=route["blockTime"]), SEED]
    route_source.records[SIGNATURE] = route
    ledger.checkpoint(WALLET, SEED["signature"], SEED["slot"])
    Scanner(ledger, {WALLET: "frank"}, tmp_path / "raw", {WALLET: route_source}, mode="LIVE").cycle(WALLET)
    assert db.execute("SELECT json_extract(body,'$.research_buy.mint') FROM signatures WHERE signature=?",
                      (SIGNATURE,)).fetchone()[0] == ROUTE_MINT
    assert not db.execute("SELECT 1 FROM trades").fetchone()

    h.cfg.write_text(json.dumps(dict(version=1, records=[
        dict(chain="solana", mint=mint, observed_at=AS_OF-5, source="manual", status=status)
        for mint, status in ((excluded, "EXCLUDED"), (manual, "PENDING"))
    ])))
    write(h.index, receipt("Meme", "Stablecoins", mint=conflict))
    for n, mint in enumerate([old, missing, manual, conflict, excluded] + ([stale] if dormant else [])):
        put(ledger, 16000+n, mint=mint)
    db.executescript("""
        CREATE TABLE buy_category_keyless_cursor(id INTEGER PRIMARY KEY, trade_rowid INTEGER NOT NULL);
        INSERT INTO buy_category_keyless_cursor SELECT 1,max(rowid) FROM trades;
        CREATE TABLE buy_category_keyless_pending(mint TEXT PRIMARY KEY, trade_rowid INTEGER NOT NULL,
            buy_slot INTEGER NOT NULL,block_time INTEGER NOT NULL,outcome TEXT,retry_at INTEGER);
    """)
    for mint, outcome in ((missing, "SOURCE_NO_RECORD"), (stale, dormant)):
        if outcome:
            db.execute("""INSERT INTO buy_category_keyless_pending
                          SELECT mint,rowid,12,block_time,?,NULL FROM trades WHERE mint=?""", (outcome, mint))
    engine = Engine(ledger, load_policy(POLICY))
    engine.drain()

    def wire(request, timeout):
        h.calls.append(request.full_url)
        return Reply(request.full_url, request.full_url.removeprefix(COINGECKO_SOLANA), ["Meme"])

    runner = KeylessBuyCategory(db, manual_path=h.cfg, clock=lambda: h.now,
                                collect=partial(capture, open_url=wire))
    assert runner.refresh()["requests"] == 0
    expected = {old, missing, late, ROUTE_MINT} | ({stale} if dormant else set())
    held = {conflict, manual}

    def covered():
        visible = {r["mint"] for r in h.page(days="all", scope="pending")["rows"]}
        live = {r[0] for r in db.execute(
            "SELECT mint FROM buy_category_keyless_pending WHERE retry_at IS NOT NULL AND retry_at>=0")}
        history = {m for m, _, _, _, due in h.queue() if type(due) is int and due > 0}
        assert visible - (live | history) == held
        assert not (live | history) & (held | {excluded})
        return visible

    h.worker().discover()
    assert covered() == expected | held
    assert not h.calls

    # New inference takes priority over a whole already-due historical queue.
    put(ledger, 17000, mint=fresh, at=h.now)
    assert h.tick() == "LIVE_PRIORITY" and not h.calls
    assert runner.refresh()["receipts"] == 1
    assert h.calls == [COINGECKO_SOLANA + fresh]
    assert covered() == expected | held
    assert {r["mint"] for r in h.page(days="all")["rows"]} == {fresh}
    engine.drain()

    def notification_snapshot():
        return {t: [tuple(r) for r in db.execute(f"SELECT * FROM {t} ORDER BY rowid")]
                for t in ("signals", "outbox", "email_content")}

    before = notification_snapshot()
    keys = {mint: f"history-{i}" for i, mint in enumerate(sorted(expected))}
    h.answers = [listing(*[(key, mint) for mint, key in keys.items()])]
    assert h.tick(60) == "DIRECTORY"
    for mint, key in keys.items():
        h.answers.append(receipt("Meme", key=key, mint=mint)["body"].encode())
        assert h.tick(60) == "VERIFIED_MEME"
        assert h.calls[-1] == detail_url(key)
        covered()
    assert covered() == held
    verified = {r["mint"]: r for r in h.page(days="all")["rows"]}
    assert set(verified) == expected | {fresh}
    assert verified[ROUTE_MINT]["paid"] is None
    assert h.tick(900) == "IDLE"
    assert engine.drain() == 0 and before == notification_snapshot()
    ledger.db.close()


def test_receipt_table_cannot_own_stale_demo_work_or_override_new_live_success(tmp_path):
    from functools import partial
    from mission_agent.signals.category_capture import capture
    from test_frank_auto_buy_category import Reply

    h = History(tmp_path)
    ledger = Ledger(h.db)
    put(ledger, 19000, mint=UNKNOWN)
    live = KeylessBuyCategory(ledger.db, clock=lambda: h.now, collect=partial(
        capture, open_url=lambda request, timeout: Reply(request.full_url, UNKNOWN, ["Meme"])))
    # Keyless mode writes current receipts here too, but does not execute old
    # Demo-mode work, including a deadline inherited from a previous process.
    ledger.db.execute("""INSERT INTO buy_category_auto(mint,last_buy_slot,attempted_buy_slot,retry_at,outcome)
                         VALUES(?,12,12,?,'SOURCE_NO_RECORD')""", (UNKNOWN, h.now - 3600))
    assert live.refresh()["requests"] == 0
    h.answers = [listing(("old", UNKNOWN))]
    assert h.tick() == "DIRECTORY"
    h.now += 60

    def live_completion(url):
        assert url == detail_url("old")
        put(ledger, 19001, mint=UNKNOWN, at=h.now)
        assert live.refresh()["receipts"] == 1
        return receipt("Stablecoins", mint=UNKNOWN, key="old")["body"].encode()

    assert h.worker(fetch=live_completion).run_once()["status"] == "SUPERSEDED"
    assert not read_index(h.index, h.now)
    assert len(h.page(days="all")["rows"]) == 2
    ledger.db.close()


def test_rate_limit_defers_wire_but_not_discovery_after_restart(tmp_path):
    h = History(tmp_path)
    config(h.cfg)
    ledger = Ledger(h.db)
    put(ledger, 7077, mint=UNKNOWN)
    h.answers = [429]
    assert h.tick() == 'RATE_LIMITED'
    new = _b58(bytes([90])*32)
    put(ledger, 7078, mint=new)
    assert h.tick(60) == 'SOURCE_BACKOFF'
    assert h.calls == [DIRECTORY]
    assert {r[0] for r in h.queue()} == {UNKNOWN, new}
    ledger.db.close()
