"""The background path must wait for bound, complete exact-second evidence."""
from decimal import Decimal
from io import BytesIO
import json
from urllib.error import HTTPError

import pytest

from mission_agent.mission_control.frank_usd_source import FrankUSDSource
from mission_agent.signals.historical_usd_tick import BRIDGES, _MAX_CAPTURE, bridge_url, capture_url, usdc_window_urls

SECOND = 1777777777
KEY = ("USDC", SECOND)
PRIMARY = capture_url(*KEY)
BINANCE, BITFINEX = usdc_window_urls(SECOND).values()
EMPTY = {"error": [], "result": {"count": 0, "trades": []}}
FIRST = [{"a": 9, "p": "0.99987", "T": SECOND*1000, "q": "504"}]
LAST = [[37, SECOND*1000+999, -10, 0.99987]]


class Reply(BytesIO):
    status = 200
    headers = {}


def drain(source):
    with source._lock:
        thread = source._thread
    if thread:
        thread.join(3)
        assert not thread.is_alive()
    assert not source._pending and not source._queue


def make(tmp_path, clock, calls, responses):
    def get(request, *, timeout):
        url = request.full_url
        calls.append(url)
        assert request.get_method() == "GET" and request.data is None
        value = responses[url].pop(0)
        if value == 429:
            raise HTTPError(url, 429, "not saved", {"Retry-After": "93"}, None)
        if value == "timeout":
            raise TimeoutError
        return Reply(json.dumps(value).encode())

    return FrankUSDSource(tmp_path, clock=lambda: clock[0], opener=get, enable_supplements=True)


def test_restart_ignores_ambiguous_or_truncated_retry_cache(tmp_path):
    root = tmp_path / "frank-buy-usd-cache-v1"
    root.mkdir()
    path = root / ".market-retry.json"
    for raw in (b'{"kraken":1,"kraken":2000000000}',
                b'{"kraken":2000000000}'.ljust(_MAX_CAPTURE) + b"!"):
        path.write_bytes(raw)
        assert not make(tmp_path, [SECOND], [], {})._venue_ready


@pytest.mark.parametrize("first,last,expected", [
    (FIRST, LAST, Decimal("0.99987")), (FIRST, [], Decimal("0.99987")),
    ([], LAST, Decimal("0.99987")), ([], [], None),
    (FIRST, [[18, SECOND*1000+827, 40, 1.001]], None),
])
def test_only_completed_direct_windows_reused_after_restart(tmp_path, first, last, expected):
    clock, calls = [SECOND], []
    responses = {PRIMARY: [EMPTY], BINANCE: [first], BITFINEX: [last]}
    source = make(tmp_path, clock, calls, responses)
    assert source.lookup_or_queue([KEY])[KEY]["reason"] == "MARKET_WINDOW_OPEN"
    assert not calls
    clock[0] += 20
    assert source.lookup_or_queue([KEY, KEY])[KEY]["status"] == "PENDING"
    drain(source)
    assert calls == [PRIMARY, BINANCE, BITFINEX]
    if not first and not last:
        assert not source.cached_rates([KEY])
        for pair, _ in BRIDGES:
            responses[bridge_url(pair, SECOND)] = [EMPTY]
            clock[0] += 10
            source.lookup_or_queue([KEY])
            drain(source)
        assert calls[3:] == [bridge_url(pair, SECOND) for pair, _ in BRIDGES]
    source = make(tmp_path, clock, calls, {})
    assert source.cached_rates([KEY]) == ({KEY: expected} if expected else {})
    result = source.lookup_or_queue([KEY])[KEY]
    if expected:
        assert result["source_at"] == SECOND and result["status"] == "OBSERVED_SECOND_CONVERSION"
    else:
        assert result["reason"] == ("IN_SECOND_PRICES_DISAGREE" if first else "NO_TRADE_IN_SECOND")
    assert source._thread is None


@pytest.mark.parametrize("venue", [PRIMARY, BINANCE, BITFINEX])
def test_restart_honors_throttled_source_and_reuses_independent_complete_window(tmp_path, venue):
    clock, calls = [SECOND+33], []
    responses = {PRIMARY: [EMPTY], BINANCE: [FIRST], BITFINEX: [LAST]}
    responses[venue].insert(0, 429)
    source = make(tmp_path, clock, calls, responses)
    source.lookup_or_queue([KEY])
    drain(source)
    # Strict verification still rejects the incomplete evidence set. The
    # automatic projection can independently prove the unaffected window.
    strict = FrankUSDSource(tmp_path, clock=lambda: clock[0], verify_supplements=True)
    assert strict.cached_rates([KEY]) == {}
    assert source.cached_rates([KEY]) == {KEY: Decimal("0.99987")}
    before = calls.copy()
    clock[0] += 30
    source = make(tmp_path, clock, calls, responses)
    source.lookup_or_queue([KEY])
    drain(source)
    assert calls == before and not strict.cached_rates([KEY])
    assert source.cached_rates([KEY]) == {KEY: Decimal("0.99987")}
    state = source.lookup_or_queue([KEY])[KEY]
    assert state["repair_pending"] and state["retry_after_seconds"] == 63
    clock[0] += 63
    source.lookup_or_queue([KEY])
    drain(source)
    assert source.cached_rates([KEY]) == {KEY: Decimal("0.99987")}
    assert calls.count(venue) == 2 and len(calls) == 4


@pytest.mark.parametrize("invalid", ["timeout", [[41, SECOND*1000+1000, 1, 1]], {"error": "wait"}])
def test_retry_single_failed_venue_without_using_neighbor_second(tmp_path, invalid):
    clock, calls = [SECOND+40], []
    responses = {PRIMARY: [EMPTY], BINANCE: [FIRST], BITFINEX: [invalid, LAST]}
    source = make(tmp_path, clock, calls, responses)
    source.lookup_or_queue([KEY])
    drain(source)
    assert not FrankUSDSource(tmp_path, verify_supplements=True).cached_rates([KEY])
    assert source.cached_rates([KEY]) == {KEY: Decimal("0.99987")}
    state = source.lookup_or_queue([KEY])[KEY]
    assert state["source"] == "binance_us" and state["retry_after_seconds"] == 15
    clock[0] += 15
    source.lookup_or_queue([KEY])
    drain(source)
    assert calls == [PRIMARY, BINANCE, BITFINEX, BITFINEX]
    assert source.cached_rates([KEY]) == {KEY: Decimal("0.99987")}


def test_primary_only_when_already_conclusive_or_not_usdc(tmp_path):
    from datetime import datetime, timezone
    stamp = datetime.fromtimestamp(SECOND, timezone.utc).isoformat().replace("+00:00", "Z")
    trade = {"symbol": "USDC/USD", "base_asset": "USDC", "quote_asset": "USD",
             "trade_ts": stamp, "trade_id": "Q7", "price": "1.0004"}
    for i, (asset, rows) in enumerate([("USDC", [trade]), ("SOL", []), ("USDT", []),
                                       ("USDC", [trade, dict(trade, trade_id="Q8", price="1.0006")])]):
        key = (asset, SECOND)
        url = capture_url(*key)
        calls = []
        (tmp_path / str(i)).mkdir()
        source = make(tmp_path / str(i), [SECOND+200], calls,
                      {url: [{"result": {"count": len(rows), "trades": rows}}]})
        source.lookup_or_queue([key])
        drain(source)
        assert calls == [url]
        assert source.cached_rates([key]) == ({key: Decimal("1.0004")} if i == 0 else {})

def trades(pair, *prices):
    from datetime import datetime, timezone
    stamp = datetime.fromtimestamp(SECOND, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000000123Z")
    base, quote = pair.split("/")
    rows = [{"symbol": pair, "base_asset": "XBT" if base == "BTC" else base, "quote_asset": quote,
             "trade_ts": stamp, "trade_id": quote + str(i), "trade_venue": "PGSL", "quantity": "1.7", "price": p}
            for i, p in enumerate(prices)]
    return {"error": [], "result": {"trades": rows, "count": len(rows)}}


@pytest.mark.parametrize("pair,usd,expected", [
    ("ETH/USDC", "ETH/USD", "0.9995"), ("SOL/USDC", "SOL/USD", "0.9995"),
    ("BTC/USDC", "BTC/USD", "0.9995"), ("USDC/USDT", "USDT/USD", "0.9994995"),
])
def test_cross_requires_both_prints_and_survives_restart_without_ui(tmp_path, pair, usd, expected):
    from mission_agent.mission_control.frank_buys import _add_usd_supplements, _buy_usd
    clock, calls = [SECOND+20], []
    replies = {PRIMARY: [EMPTY], BINANCE: [[]], BITFINEX: [[]]}
    for symbol, _ in BRIDGES:
        replies[bridge_url(symbol, SECOND)] = [EMPTY]
    prices = ("1.0005", "0.999") if pair.startswith("USDC/") else ("2000", "1999")
    replies[bridge_url(pair, SECOND)] = [trades(pair, prices[0])]
    replies[bridge_url(usd, SECOND)] = [trades(usd, prices[1])]
    for i in range(6):
        source = make(tmp_path, clock, calls, replies)
        assert source.cached_rates([KEY]) == {}
        assert source.lookup_or_queue([KEY])[KEY]["status"] == "PENDING"
        drain(source)
        clock[0] += 6
    assert len(calls) == len(set(calls)) == 8
    assert source.cached_rates([KEY]) == {KEY: Decimal(expected)}
    identity = dict(signature="a", mint="b", slot=6, block_time=SECOND, raw_hash="h", wallet="w")
    item = dict(paid="300", currency="USDC", quantity="100")
    for refresh in (False, True):
        captures = {}
        assert not _add_usd_supplements(source, [(item, identity)], {}, captures, refresh=refresh)
        result = _buy_usd(item, identity, {}, captures)
        assert result["spent_usd"] is result["entry_price_usd"] is None
        assert result["usd_estimate_basis"] == "PAYMENT_ASSET_CROSS_SAME_SECOND"
        assert result["usd_estimate_bridge"] == usd.split("/")[0]
        assert Decimal(result["estimated_spent_usd"]) == Decimal(expected)*300
        assert Decimal(result["estimated_entry_price_usd"]) == Decimal(expected)*3
    assert len(calls) == 8


@pytest.mark.parametrize("case", ["disagree", "different_routes", "missing", "late", "wrong_pair", "size", "same_id", "venue"])
def test_cross_cannot_publish_unverified_rate(tmp_path, case):
    now, calls = [SECOND + 36], []
    source = make(tmp_path, now, calls, {})
    for venue, url, raw in [(None, PRIMARY, EMPTY), ("binance_us", BINANCE, []), ("bitfinex", BITFINEX, [])]:
        source._persist(KEY, url, json.dumps(raw).encode(), venue=venue)
    bodies = {first: EMPTY for first, _ in BRIDGES}
    bodies["ETH/USDC"] = trades("ETH/USDC", "2020")
    second = trades("ETH/USD", "2019")
    if case == "different_routes":
        bodies["SOL/USDC"] = trades("SOL/USDC", "16")
        bodies["SOL/USD"] = trades("SOL/USD", "17")
    if case == "disagree":
        second = trades("ETH/USD", "2019", "2021")
    if case == "wrong_pair":
        second = trades("SOL/USD", "2019")
    if case == "late":
        second["result"]["trades"][0]["trade_ts"] = "2026-01-01T02:03:04Z"
    if case == "same_id":
        second["result"]["trades"][0]["trade_id"] = "USDC0"
    if case == "venue":
        second["result"]["trades"][0]["trade_venue"] = "OTHER"
    if case == "size":
        second["result"]["trades"][0]["quantity"] = "0"
    if case != "missing":
        bodies["ETH/USD"] = second
    for pair, raw in bodies.items():
        source._persist(KEY, bridge_url(pair, SECOND), json.dumps(raw).encode(), venue=pair)
    assert source.cached_rates([KEY]) == {}
    assert not calls
