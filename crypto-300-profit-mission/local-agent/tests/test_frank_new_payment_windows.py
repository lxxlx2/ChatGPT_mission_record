"""Incremental exact-second receipts without a browser, live sources or delivery."""
import base64
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from functools import partial
import json
from threading import Event
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest

from mission_agent.frank.parser import WSOL
from mission_agent.mission_control import frank_public_markets as markets, frank_usd_source, server
from mission_agent.mission_control.frank_buys import read_buys
from mission_agent.mission_control.frank_usd_worker import FrankUSDWorker, NewPayments
from mission_agent.signals.classifier import USDT
from mission_agent.signals.historical_usd_tick import capture_url
from mission_agent.signals.store import Ledger
from test_frank_late_category import _capture_late
from test_frank_multiple_buys import _both_assets
from test_frank_rebuild_buys import AS_OF, MINT, UNKNOWN, config, put, second_capture
from test_frank_scanner_continuity import SAME, Source, start
from test_frank_usd_automatic import drain
from test_frank_usd_source import Response, capture


def state(root):
    return SimpleNamespace(frank=SimpleNamespace(database=root / "ledger.sqlite"), control_root=root,
                           evidence_manifests=SimpleNamespace(archive_root=root / "raw", legacy_archive_root=None))


def raw(asset, sec, price):
    return base64.b64decode(second_capture(asset, sec, price)["raw_base64"])


def assert_no_delivery(ledger):
    assert not ledger.db.execute("SELECT 1 FROM sqlite_master WHERE name='email_content'").fetchone()
    for table in ("signals", "outbox"):
        assert not ledger.db.execute(f"SELECT 1 FROM {table}").fetchone()


def test_incremental_no_page_promotion_and_restart(tmp_path):
    db, cfg = tmp_path / "ledger.sqlite", tmp_path / "cfg"
    ledger = Ledger(db)
    config(cfg)
    put(ledger, 1, mint=UNKNOWN, at=AS_OF-100)
    now, calls, public = AS_OF, [], []
    key = ("USDC", AS_OF)

    def fetch(request, *, timeout):
        calls.append(request.full_url)
        return Response(raw(*key, "0.9998"))

    def restart():
        source = frank_usd_source.FrankUSDSource(tmp_path, opener=fetch, clock=lambda: now, enable_supplements=True)
        reader = partial(read_buys, db, cfg, as_of=now, usd_source=source)
        payments = NewPayments(state(tmp_path), source, SimpleNamespace(preserve=public.append), clock=lambda: now)
        return FrankUSDWorker(reader, clock=lambda: now, payments=payments), source

    worker, source = restart()
    worker.run_once()
    assert not calls and not public
    signatures = {put(ledger, i, at=now, mint=UNKNOWN, token_raw="2000000") for i in (2, 3)}
    now += 2
    worker.run_once()
    assert not calls and not public and set(worker._payments.pending) == {key}
    now += 13
    worker, source = restart()  # Interrupted before the existing 15-second publication delay ended.
    worker.run_once()
    drain(source)
    assert calls == [capture_url(*key)] and public == [AS_OF]
    assert source.cached_rates([key]) == {key: Decimal("0.9998")}
    assert not read_buys(db, cfg, as_of=now)["rows"]
    pending = read_buys(db, cfg, as_of=now, scope="pending")["rows"]
    ids = {row["list_row_key"] for row in pending if row["signature"] in signatures}
    assert len(ids) == 2
    # Older pending row stays out of the new-payment path, including on restart.
    now += 5
    worker, source = restart()
    worker.run_once()
    drain(source)
    assert calls == [capture_url(*key)] and public == [AS_OF]
    _both_assets(cfg)
    verified = read_buys(db, cfg, as_of=now, usd_source=source)["rows"]
    assert {row["list_row_key"] for row in verified[:2]} == ids
    assert all(row["estimated_entry_price_usd"] == "0.24995" for row in verified[:2])
    assert "estimated_spent_usd" not in verified[-1]
    assert not read_buys(db, cfg, as_of=now, scope="pending")["rows"]
    assert_no_delivery(ledger)


def test_late_signature_and_delayed_original_retry(tmp_path):
    rpc, now = Source(), AS_OF + 60
    ledger, scanner = start(tmp_path, rpc)
    lookups, public = [], []

    def lookup(keys, *, priority):
        assert priority
        lookups.extend(keys)
        return dict.fromkeys(keys, {"status": "PENDING"})

    payments = NewPayments(state(tmp_path), SimpleNamespace(lookup_or_queue=lookup),
                           SimpleNamespace(preserve=public.append), clock=lambda: now)
    payments.poll()
    _capture_late(scanner, rpc, (MINT, UNKNOWN))
    path = tmp_path / "raw" / (SAME["signature"] + ".json.gz")
    saved = path.read_bytes()
    path.unlink()
    payments.poll()
    assert not lookups and payments.retry_ids
    path.write_bytes(saved)
    now += 15
    payments.poll()
    assert lookups == [("USDC", AS_OF-1)] and public == [AS_OF-1]
    assert not ledger.db.execute("SELECT 1 FROM trades").fetchone()
    assert_no_delivery(ledger)


@pytest.mark.parametrize("failure", ["limit", "timeout"])
def test_retries_respect_saved_deadline_and_block_disagreement(tmp_path, failure):
    db, cfg = tmp_path / "ledger.sqlite", tmp_path / "cfg"
    ledger = Ledger(db)
    calls, now, sec = [], AS_OF, AS_OF-85
    key = ("SOL", sec)

    def fetch(request, *, timeout):
        calls.append(request.full_url)
        if len(calls) == 1:
            if failure == "limit":
                raise HTTPError(request.full_url, 429, "", {"Retry-After": "55"}, None)
            raise TimeoutError
        stamp = datetime.fromtimestamp(sec, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return Response(capture("SOL", ("101", "103"), stamp=stamp))

    def restart():
        source = frank_usd_source.FrankUSDSource(tmp_path, clock=lambda: now, opener=fetch, enable_supplements=True)
        return NewPayments(state(tmp_path), source, None, clock=lambda: now)

    payments = restart()
    payments.poll()
    put(ledger, 1, mint=UNKNOWN, at=sec, quote=WSOL)
    payments.poll()
    drain(payments.source)
    now += (55 if failure == "limit" else 15) - 1
    payments = restart()
    payments.poll()
    drain(payments.source)
    assert calls == [capture_url(*key)]
    now += 1
    payments.poll()
    drain(payments.source)
    assert calls == [capture_url(*key)] * 2
    _both_assets(cfg)
    row, = read_buys(db, cfg, as_of=now, usd_source=payments.source)["rows"]
    assert row["usd_evidence_gap"] == "IN_SECOND_PRICES_DISAGREE"
    assert row["spent_usd"] is None and "estimated_spent_usd" not in row
    payments = restart()
    payments.poll()
    assert not payments.pending
    assert_no_delivery(ledger)


def test_rejects_unbound_and_bad_scale_but_retains_distinct_assets(tmp_path):
    db = tmp_path / "ledger.sqlite"
    ledger = Ledger(db)
    keys = []

    def lookup(due, *, priority):
        keys.extend(due)
        return dict.fromkeys(due, {"status": "UNAVAILABLE"})

    payments = NewPayments(state(tmp_path), SimpleNamespace(lookup_or_queue=lookup),
                           SimpleNamespace(preserve=lambda sec: None), clock=lambda: AS_OF)
    put(ledger, 1, at=AS_OF-101)
    payments.poll()
    for i, kind in enumerate(("failed", "sell", "mismatched", "passive"), 2):
        put(ledger, i, kind=kind, at=AS_OF-100-i)
    put(ledger, 6, person="elsewhere", at=AS_OF-110)
    sig = put(ledger, 7, at=AS_OF-111)
    with ledger.db:
        ledger.db.execute("UPDATE signatures SET body=json_set(body,'$.trade.quote_decimals',3) WHERE signature=?", (sig,))
    put(ledger, 8, quote=USDT, mint=UNKNOWN, at=AS_OF-62)
    put(ledger, 9, mint=UNKNOWN, at=AS_OF-62)
    payments.poll()
    payments.poll()
    assert keys == [("USDC", AS_OF-62), ("USDT", AS_OF-62)]
    assert_no_delivery(ledger)


def test_new_arrival_precedes_full_verified_backlog_without_duplicate_io(tmp_path, monkeypatch):
    monkeypatch.setattr(frank_usd_source, "_MAX_PENDING", 3)
    entered, release = Event(), Event()
    calls = []
    active, old, displaced, fresh = [("SOL", AS_OF-i) for i in range(1, 5)]

    def fetch(request, *, timeout):
        calls.append(request.full_url)
        entered.set()
        assert release.wait(3)
        sec = next(k[1] for k in (active, old, displaced, fresh) if capture_url(*k) == request.full_url)
        return Response(raw("SOL", sec, "98.31"))

    source = frank_usd_source.FrankUSDSource(tmp_path, opener=fetch)
    source.lookup_or_queue([active, old, displaced])
    try:
        assert entered.wait(2)
        source.lookup_or_queue([fresh, fresh, old], priority=True)
        assert len(source._pending) == 3
    finally:
        release.set()
        drain(source)
    assert calls == [capture_url(*k) for k in (active, fresh, old)]
    source.lookup_or_queue([old, displaced])
    drain(source)
    assert calls[-1] == capture_url(*displaced) and len(calls) == 4


def test_public_pending_retry_reuses_receipts_after_restart(tmp_path, monkeypatch):
    from test_frank_public_markets import SEC, FIRST, LAST
    now, calls = AS_OF, []
    first, last = [markets.market_url(v, SEC) for v in ("Binance", "Coinbase")]

    def fetch(url):
        calls.append(url)
        if len(calls) == 1:
            raise HTTPError(url, 429, "", {"Retry-After": "90"}, None)
        return json.dumps({first: FIRST, last: LAST}[url]).encode()

    monkeypatch.setattr(markets, "fetch_url", fetch)
    monkeypatch.setattr(markets.time, "time", lambda: now)
    for now in (AS_OF, AS_OF+89, AS_OF+90, AS_OF+100):
        source = frank_usd_source.FrankUSDSource(tmp_path, enable_supplements=True)
        public = markets.PublicCoverage(None, tmp_path, source=source)
        public.preserve(SEC)
        public.preserve(SEC)
        public._preserve()
        if now < AS_OF+90:
            assert calls == [first] and SEC in public.pending
        else:
            assert calls == [first, first, last] and not public.pending
            assert markets.read_market(public.root, SEC)[2] == ["Binance", "Coinbase"]


def test_automatic_host_registers_start_fence_before_accepting_requests(tmp_path, monkeypatch):
    ledger = Ledger(tmp_path / "ledger.sqlite")
    sec = AS_OF - 30
    put(ledger, 1, mint=UNKNOWN, at=sec-1)
    seen, calls = Event(), []

    def fetch(request, *, timeout):
        calls.append(request.full_url)
        seen.set()
        return Response(raw("SOL", sec, "102.30"))

    def serve():
        put(ledger, 2, mint=UNKNOWN, quote=WSOL, at=sec)
        assert seen.wait(4)
        drain(source)
        assert source.cached_rates([("SOL", sec)]) == {("SOL", sec): Decimal("102.30")}

    @contextmanager
    def host(*_):
        yield SimpleNamespace(serve_forever=serve)

    source = frank_usd_source.FrankUSDSource(tmp_path, opener=fetch, enable_supplements=True)
    dashboard = state(tmp_path)
    dashboard.frank_buys = partial(read_buys, dashboard.frank.database, None, as_of=AS_OF, usd_source=source)
    monkeypatch.setattr(server, "DashboardHTTPServer", host)
    monkeypatch.setattr(server, "_host_is_loopback", lambda *_: True)
    monkeypatch.setattr(server.Handler, "state", None)
    monkeypatch.setattr(server, "DashboardState", lambda *a, **kw: dashboard)
    monkeypatch.setattr(frank_usd_source, "FrankUSDSource", lambda *a, **kw: source)
    monkeypatch.setattr(markets, "fetch_url", lambda url: calls.append(url))
    server.serve(tmp_path, tmp_path, usd_mode="automatic")
    assert calls == [capture_url("SOL", sec)]
    assert_no_delivery(ledger)
