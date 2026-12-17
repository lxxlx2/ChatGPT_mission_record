"""P0-4. Exercise the disk-backed quote queue and buy projection at the HTTP boundary."""
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from urllib.error import HTTPError

import pytest

from mission_agent.mission_control.frank_buys import _add_usd_supplements, _buy_usd
from mission_agent.mission_control.frank_usd_worker import FrankUSDWorker
from mission_agent.signals.historical_usd_tick import BRIDGES, bridge_url, capture_url, slice_url, usdc_window_urls
from tests.test_frank_usd_recovery import EMPTY, Market, drain, kraken, seed


def binance(sec, n=1):
    return [{"a": i + 1, "p": "0.9999", "q": "5", "T": sec * 1000 + i} for i in range(n)]


def projection(source, sec, refresh):
    identity = dict(signature="a", mint="b", slot=6, block_time=sec, raw_hash="h", wallet="w")
    item = dict(paid="120", currency="USDC", quantity="24")
    captures = {}
    status = _add_usd_supplements(source, [(item, identity)], {}, captures, refresh=refresh)
    return status, _buy_usd(item, identity, {}, captures)


def assert_independent(data):
    assert data["spent_usd"] is data["entry_price_usd"] is None
    assert Decimal(data["estimated_spent_usd"]) == Decimal("119.988")
    assert Decimal(data["estimated_entry_price_usd"]) == Decimal("4.9995")
    assert data["usd_estimate_basis"] == "PAYMENT_ASSET_MARKET_TRADE_SAME_SECOND"


def timeout():
    raise TimeoutError


def recover_round(root, sec, offset, final):
    """A fresh process has no in-memory knowledge of past failures or requests."""
    market = Market(root, sec)
    market.now += offset
    source = market.source()
    market.responses[usdc_window_urls(sec)["bitfinex"]] = [
        timeout if not offset else [[9, sec * 1000, 2, final]]]
    status, visible = projection(source, sec, True)
    drain(source)
    print(json.dumps([status, visible, projection(source, sec, False)[1], market.calls]))


@pytest.mark.parametrize("damage,final", [("truncated", 0.9999), ("sha", 1.002)])
def test_restart_salvages_independent_quote_and_rechecks_repaired_bytes(tmp_path, damage, final):
    sec = 1798331850 + (damage == "sha")
    key = ("USDC", sec)
    source = Market(tmp_path, sec).source()
    primary = seed(source, key, EMPTY)
    healthy = seed(source, key, binance(sec), "binance_us")
    unchanged = {p: (p.stat().st_ino, p.read_bytes()) for p in (primary, healthy)}
    path = seed(source, key, [[1, sec * 1000, 2, 1.234]], "bitfinex")
    bad = b"bad\n\xfe" if damage == "truncated" else path.read_bytes().replace(b"1.234", b"1.222")
    assert path.read_bytes() != bad
    path.write_bytes(bad)
    runs = []
    for offset in (0, 7, 15, 90):
        result = subprocess.run(
            [sys.executable, "-B", "-m", "tests.test_frank_usd_fault_matrix",
             str(tmp_path), str(sec), str(offset), str(final)],
            cwd=Path(__file__).resolve().parents[1], text=True, capture_output=True, timeout=15, check=True)
        assert not result.stderr
        runs.append(json.loads(result.stdout))
        if offset < 15:
            assert path.read_bytes() == bad
    url = usdc_window_urls(sec)["bitfinex"]
    assert [r[3] for r in runs] == [[url], [], [url], []]
    backup, = path.parent.glob("*.corrupt-*")
    assert hashlib.sha256(bad).hexdigest() in backup.name and backup.read_bytes() == bad
    assert all((p.stat().st_ino, p.read_bytes()) == before for p, before in unchanged.items())
    for _, visible, cached, _ in runs[:2]:
        assert_independent(visible)
        assert_independent(cached)
    if damage == "sha":
        assert "estimated_spent_usd" not in runs[2][2] and "estimated_entry_price_usd" not in runs[3][1]
        assert source.cached_observations([key])[key]["reason"] == "IN_SECOND_PRICES_DISAGREE"
    else:
        assert_independent(runs[3][2])


@pytest.mark.parametrize("failure", ["timeout", "rate_limit", "saturated", "invalid"])
def test_one_bad_direct_venue_preserves_valid_exact_second(tmp_path, failure):
    sec = 1798331900 + ["timeout", "rate_limit", "saturated", "invalid"].index(failure)
    market = Market(tmp_path, sec)
    key = ("USDC", sec)
    source = market.source()
    seed(source, key, EMPTY)
    seed(source, key, binance(sec), "binance_us")
    url = usdc_window_urls(sec)["bitfinex"]
    if failure == "saturated":
        seed(source, key, [[i, sec*1000+i, 2, 0.9999] for i in range(1000)], "bitfinex")
        url = slice_url(key, "bitfinex", (0, 499))
    market.responses[url] = [{"rate_limit": 429, "invalid": [[1, sec*1000+1000, 2, 1.1]]}.get(failure, timeout)]
    projection(source, sec, True)
    drain(source)
    assert market.calls == [url]
    assert_independent(projection(source, sec, False)[1])
    assert_independent(projection(source, sec, True)[1])
    assert market.calls == [url]


def test_kraken_outage_does_not_block_another_second_or_same_second(tmp_path):
    sec = 1798331920
    market = Market(tmp_path, sec)
    source = market.source()
    seed(source, ("USDC", sec + 1), EMPTY)
    primary = capture_url("USDC", sec)

    def limit():
        raise HTTPError(primary, 429, "wait", {"Retry-After": "60"}, None)

    market.responses[primary] = [limit]
    for second in (sec, sec + 1):
        b, f = usdc_window_urls(second).values()
        market.responses[b] = [binance(second)]
        market.responses[f] = [[]]
    for offset, second in ((0, sec), (6, sec + 1), (12, sec)):
        market.now = sec + 300 + offset
        source = market.source()
        projection(source, second, True)
        drain(source)
        if offset:
            assert_independent(projection(source, second, False)[1])
    assert market.calls.count(primary) == 1
    assert sorted(market.calls[1:]) == sorted(u for s in (sec, sec+1) for u in usdc_window_urls(s).values())


@pytest.mark.parametrize("case", ["empty", "saturated", "conflicting"])
def test_cross_budget_and_conflict_with_real_worker_schedule(tmp_path, case):
    sec = 1798331940 + ["empty", "saturated", "conflicting"].index(case)
    market = Market(tmp_path, sec)
    key = ("USDC", sec)
    source = market.source()
    seed(source, key, EMPTY)
    seed(source, key, [], "bitfinex")
    seed(source, key, binance(sec, 1000) if case == "saturated" else [], "binance_us")
    split = slice_url(key, "binance_us", (0, 499))
    if case == "saturated":
        market.responses[split] = [429]
    expected = []
    for index, (first, second) in enumerate(BRIDGES):
        quote = bridge_url(first, sec)
        expected.append(quote)
        market.responses[quote] = [EMPTY]
        if case == "conflicting" and index in (1, 2):
            expected.append(bridge_url(second, sec))
            market.responses[quote] = [kraken(sec, first, ["100"])]
            market.responses[expected[-1]] = [kraken(sec, second, ["99" if index == 1 else "101"])]

    def page(**kwargs):
        status, visible = projection(source, sec, kwargs["refresh_usd"])
        assert "estimated_spent_usd" not in visible
        return dict(status="LOCAL_EVIDENCE_ONLY", usd_refresh_cursor="a", next_cursor=None, **status)

    worker = FrankUSDWorker(page, clock=lambda: market.now)
    start = market.now
    for _ in range(len(expected)):
        delay = worker.run_once()
        drain(source)
        if len([u for u in market.calls if u != split]) == len(expected):
            break
        market.now += delay
    assert [u for u in market.calls if u != split] == expected
    assert market.calls.count(split) == int(case == "saturated")
    assert not source.cached_rates([key])
    if case == "conflicting":
        assert source.cached_observations([key])[key]["reason"] == "IN_SECOND_PRICES_DISAGREE"
    # 1.2 s Kraken pacing rounded up to whole seconds, never a fixed 5 s per leg.
    assert market.now - start <= 2 * (len(expected) - 1)


if __name__ == "__main__":
    recover_round(Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), float(sys.argv[4]))


def test_primary_recovery_rechecks_opposing_direct_receipt(tmp_path):
    sec = 1798332051
    key = ("USDC", sec)
    market = Market(tmp_path, sec)
    market.responses[capture_url(*key)] = [429, kraken(sec, "USDC/USD", ["1.01"])]
    b, f = usdc_window_urls(sec).values()
    market.responses[b], market.responses[f] = [binance(sec)], [[]]
    source = market.source()
    projection(source, sec, True)
    drain(source)
    status, visible = projection(source, sec, True)
    assert_independent(visible)
    assert status == {"usd_pending": True, "usd_retry_after_seconds": 77}
    market.now += 77
    source = market.source()
    projection(source, sec, True)
    drain(source)
    assert market.calls == [capture_url(*key), b, f, capture_url(*key)]
    assert source.cached_observations([key])[key]["reason"] == "IN_SECOND_PRICES_DISAGREE"
    assert "estimated_spent_usd" not in projection(source, sec, False)[1]


def test_broken_first_bridge_cannot_hide_complete_later_route(tmp_path):
    sec = 1798332060
    key = ("USDC", sec)
    market = Market(tmp_path, sec)
    source = market.source()
    seed(source, key, EMPTY)
    for venue in usdc_window_urls(sec):
        seed(source, key, [], venue)
    damaged = seed(source, key, EMPTY, "BTC/USDC")
    damaged.write_bytes(b"damaged")
    seed(source, key, kraken(sec, "ETH/USDC", ["100"]), "ETH/USDC")
    seed(source, key, kraken(sec, "ETH/USD", ["99"]), "ETH/USD")
    for pair in ("SOL/USDC", "USDC/USDT"):
        seed(source, key, EMPTY, pair)
    url = bridge_url("BTC/USDC", sec)
    market.responses[url] = [timeout, EMPTY]
    for offset in (0, 8, 15, 22):
        market.now = sec + 300 + offset
        source = market.source()
        _, before = projection(source, sec, True)
        drain(source)
        _, after = projection(source, sec, False)
        for row in (before, after):
            assert row["usd_estimate_bridge"] == "ETH"
            assert Decimal(row["estimated_spent_usd"]) == Decimal("118.8")
    assert market.calls == [url, url]
    backup, = damaged.parent.glob("*.corrupt-*")
    assert backup.read_bytes() == b"damaged"


def test_malformed_window_retry_does_not_starve_other_kraken_pairs(tmp_path):
    sec = 1798332075
    key = ("USDC", sec)
    market = Market(tmp_path, sec)
    source = market.source()
    seed(source, key, EMPTY)
    for venue in usdc_window_urls(sec):
        seed(source, key, [], venue)
    first = bridge_url("BTC/USDC", sec)
    market.responses[first] = [{"error": ["unavailable pair"]}, EMPTY]
    for pair, price in (("ETH/USDC", "200"), ("ETH/USD", "198")):
        market.responses[bridge_url(pair, sec)] = [kraken(sec, pair, [price])]
    for pair in ("SOL/USDC", "USDC/USDT"):
        market.responses[bridge_url(pair, sec)] = [EMPTY]
    expected = list(market.responses)
    for offset in (0, 2, 4, 6, 8, 10):
        market.now = sec + 300 + offset
        source = market.source()
        projection(source, sec, True)
        drain(source)
    assert market.calls == expected
    assert source.cached_rates([key]) == {key: Decimal("0.99")}
    market.now = sec + 315
    source = market.source()
    projection(source, sec, True)
    drain(source)
    assert market.calls == expected + [first]
    assert source.cached_rates([key]) == {key: Decimal("0.99")}
