"""Exercise the real USD queue, interpreter and on-disk cache without external traffic."""
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
from io import BytesIO
import json
import os
from threading import Barrier, Event
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import pytest

from mission_agent.mission_control.frank_usd_source import FrankUSDSource
from mission_agent.signals.historical_usd_tick import (
    BRIDGES, bridge_url, capture_url, slice_url, usdc_window_urls,
)


EMPTY = {"result": {"trades": [], "count": 0}}


def kraken(second, symbol, prices):
    base, quote = symbol.split("/")
    iso = datetime.fromtimestamp(second, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    prints = [{"base_asset": base, "quote_asset": quote, "symbol": symbol,
               "price": value, "quantity": "3", "trade_venue": "X1",
               "trade_id": f"{quote}-{index}", "trade_ts": f"{iso}.{index:03d}Z"}
              for index, value in enumerate(prices)]
    return {"result": {"trades": prints, "count": len(prints)}}


def pack(value):
    return json.dumps(value).encode()


class Response(BytesIO):
    status = 200
    headers = {}


class Market:
    def __init__(self, root, second):
        self.root = root
        self.now = second + 300
        self.calls = []
        self.responses = {}

    def source(self):
        return FrankUSDSource(self.root, clock=lambda: self.now, opener=self.get, enable_supplements=True)

    def get(self, request, *, timeout):
        url = request.full_url
        self.calls.append(url)
        result = self.responses[url].pop(0)
        if result == 429:
            raise HTTPError(url, 429, "wait", {"Retry-After": "77"}, None)
        if callable(result):
            result = result()
        return Response(pack(result))


def drain(source):
    with source._lock:
        thread = source._thread
    if thread:
        thread.join(5)
        assert not thread.is_alive()
    assert not source._queue and not source._pending


def seed(source, key, body, venue=None):
    if venue is None:
        url = capture_url(*key)
    elif "/" in venue:
        url = bridge_url(venue, key[1])
    else:
        url = usdc_window_urls(key[1])[venue]
    source._persist(key, url, pack(body), venue=venue)
    return source._capture_path(key, venue, None)


def test_queued_and_restarted_empty_primary_can_finish_despite_other_kraken_limit(tmp_path):
    sec = 1781201001
    market = Market(tmp_path, sec)
    source = market.source()
    waiting = ("SOL", sec)
    first = ("USDC", sec + 1)
    later = ("USDC", sec + 2)
    cross = ("USDC", sec + 3)
    for key in first, later, cross:
        seed(source, key, EMPTY)
    for venue in usdc_window_urls(cross[1]):
        seed(source, cross, [], venue)
    market.responses[capture_url(*waiting)] = [429]
    for key in first, later:
        b, f = usdc_window_urls(key[1]).values()
        market.responses[b] = [[]]
        market.responses[f] = [[[8, key[1] * 1000, 5, 1.0001]]]
    source.lookup_or_queue([waiting, first, cross])
    drain(source)
    assert market.calls == [capture_url(*waiting), *usdc_window_urls(first[1]).values()]
    assert source.cached_rates([first, waiting, cross]) == {first: Decimal("1.0001")}
    market.now += 7
    source = market.source()
    states = source.lookup_or_queue([later, waiting, cross])
    drain(source)
    assert states[later]["status"] == "PENDING"
    assert states[cross]["retry_after_seconds"] == states[waiting]["retry_after_seconds"] == 70
    assert market.calls[3:] == list(usdc_window_urls(later[1]).values())
    assert source.cached_rates([later]) == {later: Decimal("1.0001")}


@pytest.mark.parametrize("case,sec", [("primary", 1781201021), ("direct", 1781201022),
                                      ("cross", 1781201023)])
def test_recover_only_the_broken_window_after_failed_replacement_and_restart(tmp_path, case, sec):
    market = Market(tmp_path, sec)
    key = ("USDC", sec)
    source = market.source()
    primary = seed(source, key, EMPTY)
    if case == "primary":
        broken, url = primary, capture_url(*key)
        replacement = kraken(sec, "USDC/USD", ["0.9997"])
    else:
        seed(source, key, [], "binance_us")
        direct = seed(source, key, [], "bitfinex")
        if case == "direct":
            broken, url = direct, usdc_window_urls(sec)["bitfinex"]
            replacement = [[8, sec * 1000 + 900, -2, 0.9997]]
        else:
            for first, _ in BRIDGES:
                seed(source, key, kraken(sec, first, ["100"]) if first == "SOL/USDC" else EMPTY, first)
            broken = seed(source, key, EMPTY, "SOL/USD")
            url = bridge_url("SOL/USD", sec)
            replacement = kraken(sec, "SOL/USD", ["99.97"])
    # Seed every unrelated window, including the independently available
    # fallbacks. Recovery must leave all those inodes untouched.
    if case == "primary":
        for venue in usdc_window_urls(sec):
            seed(source, key, [], venue)
    if case in ("primary", "direct"):
        for pair, _ in BRIDGES:
            seed(source, key, EMPTY, pair)
    intact = {p: (p.stat().st_ino, p.read_bytes()) for p in primary.parent.glob("*.capture") if p != broken}
    damage = b"truncated\n" + case.encode()
    broken.write_bytes(damage)
    assert not source.cached_rates([key]) and not market.calls
    assert broken.read_bytes() == damage and not list(primary.parent.glob("*.corrupt-*"))
    market.responses[url] = [{"malformed": True}, replacement]
    source.lookup_or_queue([key])
    drain(source)
    assert broken.read_bytes() == damage and not list(primary.parent.glob("*.corrupt-*"))
    assert source.lookup_or_queue([key])[key]["retry_after_seconds"] == 15
    market.now += 15
    source = market.source()
    source.lookup_or_queue([key])
    drain(source)
    assert market.source().lookup_or_queue([key])[key]["status"] == "OBSERVED_SECOND_CONVERSION"
    assert source.cached_rates([key]) == {key: Decimal("0.9997")}
    assert market.calls == [url, url]
    backup, = primary.parent.glob("*.corrupt-*")
    assert hashlib.sha256(damage).hexdigest() in backup.name and backup.read_bytes() == damage
    assert all((p.stat().st_ino, p.read_bytes()) == before for p, before in intact.items())


@pytest.mark.parametrize("existing", [True, False])
def test_concurrent_winner_is_not_overwritten(tmp_path, existing):
    sec = 1781201031 + existing
    market = Market(tmp_path, sec)
    key = ("SOL", sec)
    slow, fast = market.source(), market.source()
    path = slow._path(key)
    if existing:
        path.parent.mkdir()
        path.write_bytes(b"original damage")
    ready = Barrier(2)
    release = Event()

    def pause():
        ready.wait(timeout=3)
        assert release.wait(3)
        return kraken(sec, "SOL/USD", ["120"])

    market.responses[capture_url(*key)] = [pause, kraken(sec, "SOL/USD", ["110"])]
    slow.lookup_or_queue([key])
    ready.wait(timeout=3)
    try:
        fast.lookup_or_queue([key])
        drain(fast)
        winner = path.stat().st_ino, path.read_bytes()
    finally:
        release.set()
        drain(slow)
    assert (path.stat().st_ino, path.read_bytes()) == winner
    assert slow.cached_rates([key]) == {key: Decimal("110")}
    assert len(list(path.parent.glob("*.corrupt-*"))) == int(existing)
    assert len(market.calls) == 2


@pytest.mark.parametrize("failure", ["symlink", "fifo", "denied"])
def test_never_repair_unreadable_or_nonregular_file(tmp_path, failure, monkeypatch):
    sec = 1781201041 + ("symlink", "fifo", "denied").index(failure)
    market = Market(tmp_path, sec)
    key = ("SOL", sec)
    source = market.source()
    path = seed(source, key, kraken(sec, "SOL/USD", ["119"]))
    saved = path.with_suffix(".saved")
    if failure != "denied":
        path.rename(saved)
        if failure == "symlink":
            path.symlink_to(saved)
        else:
            os.mkfifo(path)
    inode = path.lstat().st_ino
    real = os.open

    def deny(target, *args, **kwargs):
        if target == path:
            raise PermissionError
        return real(target, *args, **kwargs)

    with monkeypatch.context() as patch:
        if failure == "denied":
            patch.setattr(os, "open", deny)
        assert source.lookup_or_queue([key])[key]["reason"] == "CACHE_READ_FAILED"
        assert not market.calls and path.lstat().st_ino == inode
    if failure != "denied":
        path.unlink()
        saved.rename(path)
    assert source.cached_rates([key]) == {key: Decimal("119")}
    assert not list(path.parent.glob("*.corrupt-*"))


@pytest.mark.parametrize("case", ["covered", "gap", "disagree", "cross_id", "wrong_range"])
def test_bitfinex_split_keeps_other_venue_and_checks_parent_and_ranges(tmp_path, case):
    sec = 1781201051 + ("covered", "gap", "disagree", "cross_id", "wrong_range").index(case)
    key = ("USDC", sec)
    market = Market(tmp_path, sec)
    source = market.source()
    seed(source, key, EMPTY)
    b, f = usdc_window_urls(sec).values()
    ticks = [[i, sec * 1000 + i, -2, 0.9998] for i in range(1000)]
    parent = seed(source, key, ticks, "bitfinex")
    before = parent.read_bytes()
    left, right = [slice_url(key, "bitfinex", bounds) for bounds in ((0, 499), (500, 999))]
    assert parse_qs(urlsplit(left).query)["end"] == [str(sec * 1000 + 499)]
    assert parse_qs(urlsplit(right).query)["start"] == [str(sec * 1000 + 500)]
    market.responses[b] = [[{"a": 9, "T": sec * 1000 + 27, "p": "0.9998", "q": "2"}]]
    market.responses[left] = [ticks[:500]]
    rest = ticks[500:]
    if case == "gap":
        rest = rest[1:]
    else:
        rest.append([0 if case == "cross_id" else 1001, sec * 1000 + (1 if case == "wrong_range" else 900),
                     3, 1.001 if case == "disagree" else 0.9998])
    market.responses[right] = [rest]
    source.lookup_or_queue([key])
    drain(source)
    strict = FrankUSDSource(tmp_path, verify_supplements=True)
    assert market.calls == [b, left] and not strict.cached_rates([key])
    assert source.cached_rates([key]) == {key: Decimal("0.9998")}
    market.now += 5
    reopened = market.source()
    reopened.lookup_or_queue([key])
    drain(reopened)
    assert market.calls == [b, left, right]
    assert parent.read_bytes() == before
    assert reopened._read_capture(key, b, venue="binance_us")["status"] == "OBSERVED_SECOND_CONVERSION"
    if case == "covered":
        assert reopened.cached_rates([key]) == {key: Decimal("0.9998")}
    else:
        assert strict.cached_rates([key]) == {}
        expected = {} if case == "disagree" else {key: Decimal("0.9998")}
        assert reopened.cached_rates([key]) == expected
        state = reopened.lookup_or_queue([key])[key]
        assert state["reason"] == {"wrong_range": "SOURCE_COOLDOWN",
                                   "disagree": "IN_SECOND_PRICES_DISAGREE"}.get(case, "WINDOW_COVERAGE_CONFLICT")


def test_kraken_saturated_resumes_with_nanosecond_exclusive_start(tmp_path):
    sec = 1781201061
    market = Market(tmp_path, sec)
    key = ("SOL", sec)
    source = market.source()
    payload = kraken(sec, "SOL/USD", ["90"] * 1000)
    seed(source, key, payload)
    stamps = payload["result"]["trades"]
    for n, span in enumerate(((0, 499999999), (500000000, 999999999))):
        url = slice_url(key, None, span)
        qs = parse_qs(urlsplit(url).query)
        assert qs["from_ts"][0].endswith(".499999999Z" if n else ".999999999Z")
        assert qs["to_ts"][0].endswith(".999999999Z" if n else ".499999999Z")
        market.responses[url] = [{"result": {"count": 500, "trades": stamps[n*500:(n+1)*500]}}]
        source.lookup_or_queue([key])
        drain(source)
        assert market.calls[-1] == url
        market.now += 2
    assert len(market.calls) == 2
    assert market.source().cached_rates([key]) == {key: Decimal("90")}


@pytest.mark.parametrize("case", ["missing", "disagree", "corrupt", "agree"])
def test_strict_read_and_on_demand_never_accept_one_sided_or_conflicting_evidence(tmp_path, case):
    sec = 1781201100 + ("missing", "disagree", "corrupt", "agree").index(case)
    key = ("USDC", sec)
    market = Market(tmp_path, sec)
    source = FrankUSDSource(tmp_path, opener=market.get, clock=lambda: market.now,
                            verify_supplements=True)
    seed(source, key, EMPTY)
    seed(source, key, [{"a": 7, "T": sec * 1000, "p": "0.9987", "q": "6"}], "binance_us")
    if case != "missing":
        path = seed(source, key, [[8, sec * 1000, 5, 1 if case == "disagree" else 0.9987]], "bitfinex")
        if case == "corrupt":
            path.write_bytes(b"broken")
    expected = {key: Decimal("0.9987")} if case == "agree" else {}
    assert source.cached_rates([key]) == expected
    status = source.lookup_or_queue([key])[key]["status"]
    assert status == ("OBSERVED_SECOND_CONVERSION" if expected else "UNAVAILABLE")
    assert not market.calls and source._thread is None


def test_strict_demand_only_requests_primary_and_shares_kraken_cooldown(tmp_path):
    sec = 1781201111
    key = ("USDC", sec)
    market = Market(tmp_path, sec)
    market.responses[capture_url(*key)] = [429, EMPTY]
    source = FrankUSDSource(tmp_path, opener=market.get, clock=lambda: market.now,
                            verify_supplements=True)
    assert source.cached_rates([key]) == {} and not market.calls
    source.lookup_or_queue([key])
    drain(source)
    market.now += 10
    strict = FrankUSDSource(tmp_path, opener=market.get, clock=lambda: market.now,
                            verify_supplements=True)
    assert strict.lookup_or_queue([key])[key]["retry_after_seconds"] == 67
    market.now += 67
    source.lookup_or_queue([key])
    drain(source)
    assert market.calls == [capture_url(*key)] * 2
    assert source.lookup_or_queue([key])[key]["reason"] == "SUPPLEMENT_INCOMPLETE"
    assert source._thread is None and source.cached_rates([key]) == {}
