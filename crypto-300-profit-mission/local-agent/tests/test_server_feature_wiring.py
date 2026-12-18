"""P1-1: the installed service entry point with both sockets on random loopback ports."""
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from queue import Queue
from threading import Event, Thread
import time
from types import SimpleNamespace
from urllib.parse import quote, unquote
from urllib.request import ProxyHandler, Request, build_opener

import pytest

from mission_agent.mission_control import frank_public_markets, frank_usd_source, server
from mission_agent.signals.historical_usd_tick import BRIDGES, bridge_url, capture_url, usdc_window_urls
from mission_agent.signals.store import Ledger
from test_frank_rebuild_buys import config, put
from test_frank_usd_recovery import EMPTY, kraken, seed


@contextmanager
def dashboard(monkeypatch, prod, control, options, upstream):
    ready = Queue()
    serve = server.DashboardHTTPServer.serve_forever
    http = build_opener(ProxyHandler({}))

    def run(instance):
        ready.put(instance)
        serve(instance, poll_interval=0.02)

    def relay(url, timeout):
        return http.open(f"http://127.0.0.1:{upstream.server_port}/" + quote(url, safe=""), timeout=timeout)

    def fetch(request, *, timeout):
        assert request.get_method() == "GET" and request.data is None
        return relay(request.full_url, timeout)

    def extra(url):
        with relay(url, 3) as response:
            return response.read()

    with monkeypatch.context() as patch:
        patch.delenv("FRANK_BUY_QUALIFICATIONS_PATH", raising=False)
        patch.delenv("FRANK_DASHBOARD_LEGACY_ARCHIVE_DIR", raising=False)
        patch.setattr(server.Handler, "state", None)
        patch.setattr(server.DashboardHTTPServer, "serve_forever", run)
        patch.setattr(frank_usd_source, "build_opener", lambda *_: SimpleNamespace(open=fetch))
        patch.setattr(frank_public_markets, "fetch_url", extra)
        service = Thread(target=server.serve, args=(prod, control), kwargs=dict(port=0, **options), daemon=True)
        service.start()
        instance = ready.get(timeout=4)
        try:
            assert instance.server_port not in {0, 8765, 8766, upstream.server_port}
            endpoint = f"http://127.0.0.1:{instance.server_port}/api/frank-buys?days=all"

            def read(refresh=False):
                headers = {"X-Frank-Research-Read": "1"}
                if refresh:
                    headers["X-Frank-USD-Refresh"] = "1"
                with http.open(Request(endpoint, headers=headers), timeout=3) as response:
                    page = json.load(response)
                    assert page["status"] == "LOCAL_EVIDENCE_ONLY"
                    row, = page["rows"]
                    return row

            yield read
        finally:
            instance.shutdown()
            service.join(4)
            assert not service.is_alive()


@pytest.mark.parametrize("mode", ["cache", "on-demand", "automatic"])
def test_random_loopback_port_uses_explicit_capabilities(tmp_path, monkeypatch, mode):
    prod, control = tmp_path / "prod", tmp_path / "control"
    prod.mkdir()
    control.mkdir()
    now = int(time.time())
    sec = now - 47
    key = ("USDC", sec)
    db = prod / "forward.sqlite"
    cfg = control / "frank-buy-qualifications.json"
    config(cfg, as_of=now)
    ledger = Ledger(db)
    signature = put(ledger, 599, at=sec, token_raw="2000000")
    ledger.db.close()
    before = hashlib.sha256(db.read_bytes()).digest()
    source = frank_usd_source.FrankUSDSource(control)
    # Only two missing bridge legs. The real worker must wake again after
    # its first pass, independently of any HTTP page refresh.
    for pair, _ in BRIDGES:
        if pair != "ETH/USDC":
            seed(source, key, EMPTY, pair)
    primary = capture_url(*key)
    b, f = usdc_window_urls(sec).values()
    leg1, leg2 = [bridge_url(symbol, sec) for symbol in ("ETH/USDC", "ETH/USD")]
    replies = {primary: EMPTY, b: [], f: [], leg1: kraken(sec, "ETH/USDC", ["2000"]),
               leg2: kraken(sec, "ETH/USD", ["1999"])}
    requests = []
    public_done = Event()
    public = [frank_public_markets.market_url(venue, sec) for venue in
              ("Binance", "Binance_BTC", "Binance_ETH", "Binance_SOL")]

    class Upstream(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            url = unquote(self.path[1:])
            requests.append(url)
            # The public worker sees four empty markets before the other
            # worker acquires an independent Kraken ETH/USDC receipt.
            if url == primary and mode == "automatic":
                assert public_done.wait(2)
            if url == public[-1]:
                public_done.set()
            raw = json.dumps(replies.get(url, [])).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    with ThreadingHTTPServer(("127.0.0.1", 0), Upstream) as upstream:
        thread = Thread(target=upstream.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            options = {} if mode == "cache" else {"usd_mode": mode}
            with dashboard(monkeypatch, prod, control, options, upstream) as read:
                initial = read()
                assert initial["signature"] == signature and "estimated_spent_usd" not in initial
                if mode == "automatic":
                    # No client refresh flag, no GET loop driving discovery.
                    end = time.monotonic() + 12
                    while not source.cached_rates([key]) and time.monotonic() < end:
                        time.sleep(0.05)
                    row = read()
                    assert [url for url in requests if url not in public] == [primary, b, f, leg1, leg2]
                    assert [url for url in requests if url in public] == public
                    assert len(set(requests)) == len(requests) == 9
                    assert row["signature"] == signature
                    assert row["usd_estimate_basis"] == "PAYMENT_ASSET_CROSS_SAME_SECOND"
                    assert row["usd_estimate_bridge"] == "ETH"
                    assert row["estimated_spent_usd"] == "0.49975"
                    assert row["estimated_entry_price_usd"] == "0.249875"
                    assert row["spent_usd"] is row["entry_price_usd"] is None
                else:
                    assert not requests
                    assert "estimated_spent_usd" not in read(refresh=True)
                    if mode == "on-demand":
                        end = time.monotonic() + 3
                        while not source._path(key).exists() and time.monotonic() < end:
                            time.sleep(0.02)
                    assert "estimated_spent_usd" not in read()
            if mode != "automatic":
                assert requests == ([primary] if mode == "on-demand" else [])
                assert source._path(key).exists() == (mode == "on-demand")
            else:
                # Reopening the same ledger/cache in default mode is read-only.
                count = len(requests)
                with dashboard(monkeypatch, prod, control, {}, upstream) as read:
                    assert read(refresh=True) == row
                assert len(requests) == count
        finally:
            upstream.shutdown()
            thread.join(3)
    assert before == hashlib.sha256(db.read_bytes()).digest()
