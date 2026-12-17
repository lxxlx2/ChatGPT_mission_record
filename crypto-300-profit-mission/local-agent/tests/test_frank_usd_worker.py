"""Offline coverage of the automatic USD path, with no browser or scanner."""
import base64
from contextlib import contextmanager
from functools import partial
import hashlib
import json
import socket
from threading import Event, current_thread
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest

from mission_agent.mission_control import frank_usd_source, server
from mission_agent.mission_control.frank_buys import read_buys
from mission_agent.mission_control.frank_usd_worker import FrankUSDWorker
from mission_agent.signals.historical_usd_tick import capture_url
from mission_agent.signals.store import Ledger
from test_frank_rebuild_buys import AS_OF, BP, UNKNOWN, MINT, config, put, second_capture
from test_frank_usd_source import Response, drain


def test_sweeps_all_verified_pages_retries_only_due_rows_and_discovers_new_buys(tmp_path):
    db, cfg = tmp_path / "db", tmp_path / "qualifications"
    config(cfg)
    ledger = Ledger(db)
    for i in range(1, 63):
        put(ledger, i, at=AS_OF-i)
    # Older than any preset time range and outside two ordinary pages.
    old = AS_OF - 100 * 86400
    put(ledger, 63, at=old)
    put(ledger, 64, at=AS_OF-64, mint=BP)
    put(ledger, 65, at=AS_OF-65, mint=UNKNOWN)
    put(ledger, 66, at=AS_OF-66, kind="sell")
    put(ledger, 67, at=AS_OF-67, person="other")
    unpriced = put(ledger, 68, at=AS_OF-68)
    event = json.loads(ledger.db.execute("SELECT body FROM signatures WHERE signature=?", (unpriced,)).fetchone()[0])
    event["trade"].update(route_intermediate_evidence_status="UNVERIFIED",
                          route_amount_semantics="GROSS_QUOTE_OUT_NOT_EXACT_FINAL_TARGET_COST",
                          route_intermediate_assets=[{"mint": UNKNOWN}])
    with ledger.db:
        ledger.db.execute("UPDATE signatures SET body=? WHERE signature=?", (json.dumps(event), unpriced))
    calls = []

    def lookup(keys):
        calls.append(keys)
        result = dict.fromkeys(keys, {"status": "UNAVAILABLE"})
        if len(calls) == 2:
            result[keys[0]] = {"status": "DEFERRED"}
        if len(calls) == 3:
            result[keys[-1]] = {"status": "RETRYABLE", "retry_after_seconds": 23}
        return result

    read = partial(read_buys, db, cfg, as_of=AS_OF, usd_source=SimpleNamespace(lookup_or_queue=lookup))
    time = 0
    worker = FrankUSDWorker(read, clock=lambda: time)
    before = hashlib.sha256(db.read_bytes()).digest()
    assert worker.run_once() == 5
    assert [len(page) for page in calls] == [30, 30, 3]
    assert [k for page in calls for k in page] == [
        ("USDC", t) for t in [*(AS_OF-i for i in range(1, 63)), old]]
    assert hashlib.sha256(db.read_bytes()).digest() == before
    put(ledger, 69, at=AS_OF)
    time = 5
    assert worker.run_once() == 18
    assert len(calls) == 4 and calls[3] == calls[1]
    time = 23
    assert worker.run_once() == 37
    assert len(calls) == 5 and calls[4] == calls[2]
    data = json.loads(cfg.read_text())
    data["records"][1]["status"] = "VERIFIED_MEME"
    cfg.write_text(json.dumps(data))
    time = 60
    assert worker.run_once() == 60
    assert len(calls) == 8 and calls[5][0] == ("USDC", AS_OF)
    assert calls[-1][-2:] == (("USDC", AS_OF-64), ("USDC", old))
    assert not ledger.db.execute("SELECT 1 FROM outbox").fetchone()


def test_no_browser_retries_after_429_then_reuses_private_receipt_after_restart(tmp_path):
    db, cfg = tmp_path / "db", tmp_path / "qualifications"
    config(cfg)
    ledger = Ledger(db)
    at = AS_OF-25
    sig = put(ledger, 1, at=at, token_raw="2000000")
    calls = []
    time = AS_OF

    def opener(request, *, timeout):
        calls.append(request.full_url)
        if len(calls) == 1:
            raise HTTPError(request.full_url, 429, "test", {"Retry-After": "47"}, None)
        return Response(base64.b64decode(second_capture("USDC", at, "0.9998")["raw_base64"]))

    def restart():
        source = frank_usd_source.FrankUSDSource(tmp_path, clock=lambda: time, opener=opener)
        read = partial(read_buys, db, cfg, as_of=AS_OF, usd_source=source)
        return source, read, FrankUSDWorker(read, clock=lambda: time)

    before = hashlib.sha256(db.read_bytes()).digest()
    source, read, worker = restart()
    assert worker.run_once() == 5
    drain(source)
    time += 5
    assert worker.run_once() == 42
    time += 41
    assert worker.run_once() == 1 and calls == [capture_url("USDC", at)]
    time += 1
    assert worker.run_once() == 5
    drain(source)
    time += 5
    assert worker.run_once() == 8
    source, read, worker = restart()
    assert worker.run_once() == 60
    assert calls == [capture_url("USDC", at)] * 2
    for options in ({}, {"timeline": True, "mint": MINT}):
        row, = read(days="all", **options)["rows"]
        assert row["signature"] == sig
        assert (row["estimated_spent_usd"], row["estimated_entry_price_usd"]) == ("0.4999", "0.24995")
        assert row["spent_usd"] is row["entry_price_usd"] is None
    assert hashlib.sha256(db.read_bytes()).digest() == before
    assert not ledger.db.execute("SELECT 1 FROM outbox").fetchone()


def test_expired_cursor_rescans_without_exposing_records(caplog):
    calls = []
    time = 0

    def read(**kwargs):
        calls.append(kwargs["cursor"])
        if len(calls) == 2:
            raise ValueError("sensitive details")
        return {"next_cursor": "page-2" if len(calls) == 1 else None, "status": "LOCAL_EVIDENCE_ONLY"}

    worker = FrankUSDWorker(read, clock=lambda: time)
    assert worker.run_once() == 15
    assert calls == [None, "page-2"] and "sensitive details" not in caplog.text
    time += 15
    assert worker.run_once() == 60
    assert calls == [None, "page-2", None]


@pytest.mark.parametrize("port,fail_bind", [(0, False), (8765, False), (8766, False), (8766, True)])
@pytest.mark.parametrize("mode", ["cache", "on-demand", "automatic"])
def test_discovery_lifetime_bound_to_explicit_mode(tmp_path, monkeypatch, port, fail_bind, mode):
    seen = Event()
    readers = []
    enabled = []
    # The synthetic host never binds a socket. Keep resolution synthetic too:
    # the isolated runner forbids even getaddrinfo on installed service ports.
    def resolve(host, requested_port, *, type):
        assert (host, requested_port, type) == ("127.0.0.1", port, socket.SOCK_STREAM)
        return [(socket.AF_INET, type, socket.IPPROTO_TCP, "", (host, requested_port))]

    monkeypatch.setattr(server.socket, "getaddrinfo", resolve)
    monkeypatch.setattr(server.Handler, "state", None, raising=False)

    def read(**kwargs):
        readers.append((current_thread(), kwargs))
        seen.set()
        return {"status": "LOCAL_EVIDENCE_ONLY", "next_cursor": None}

    def serve_forever():
        if mode == "automatic":
            assert seen.wait(2)
        raise KeyboardInterrupt()

    @contextmanager
    def fake_host(address, handler):
        assert address == ("127.0.0.1", port) and handler is server.Handler
        if fail_bind:
            raise OSError("port in use")
        yield SimpleNamespace(serve_forever=serve_forever)

    monkeypatch.setattr(server, "DashboardHTTPServer", fake_host)
    monkeypatch.setattr(server, "DashboardState", lambda *a, **kw: SimpleNamespace(frank_buys=read))
    monkeypatch.setattr(frank_usd_source, "FrankUSDSource", lambda root, **kw: enabled.append(kw))
    with pytest.raises(OSError if fail_bind else KeyboardInterrupt):
        server.serve(tmp_path, tmp_path, port=port, usd_mode=mode)
    assert enabled == [{"enable_supplements": mode == "automatic", "verify_supplements": True}]
    if mode == "automatic" and not fail_bind:
        (thread, kwargs), = readers
        assert thread is not current_thread() and not thread.is_alive()
        assert kwargs == {"days": "all", "scope": "verified", "refresh_usd": True, "cursor": None}
    else:
        assert not readers
