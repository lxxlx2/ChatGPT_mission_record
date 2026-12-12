from decimal import Decimal
from email.message import Message
import hashlib
from io import BytesIO
import json
from threading import Event
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import HTTPSHandler, build_opener
from urllib.response import addinfourl

import pytest

from mission_agent.mission_control.frank_usd_source import FrankUSDSource, _NoRedirects
from mission_agent.signals.historical_usd_tick import _MAX_CAPTURE, capture_url


SECOND = 1700000000
KEY = ("SOL", SECOND)
OTHER = ("USDC", SECOND)
STAMP = "2023-11-14T22:13:20.472Z"


class Response(BytesIO):
    status = 200
    headers = {}


def capture(asset="SOL", prices=("53.2400",), *, stamp=STAMP):
    trades = [
        {"symbol": asset + "/USD", "base_asset": asset, "quote_asset": "USD",
         "trade_ts": stamp, "trade_id": str(index), "price": price}
        for index, price in enumerate(prices)
    ]
    return json.dumps({"error": [], "result": {"count": len(trades), "trades": trades}}).encode()


def drain(source):
    with source._lock:
        thread = source._thread
    if thread is not None:
        thread.join(timeout=2)
        assert not thread.is_alive()


def test_backfill_beyond_a_page_keeps_empty_seconds_empty_and_never_queues(tmp_path):
    from datetime import datetime, timezone
    source = FrankUSDSource(tmp_path, opener=lambda *_a, **_k: pytest.fail("unexpected network"))
    keys = [("USDC", SECOND+i) for i in range(33)]
    for i, key in enumerate(keys):
        stamp = datetime.fromtimestamp(key[1], timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.999999999Z")
        prices = ("0.9999",) if i in (0, 32) else ()
        raw = capture("USDC", prices, stamp=stamp)
        kwargs = dict(url=capture_url(*key), raw=raw, sha256=hashlib.sha256(raw).hexdigest())
        assert source.import_capture(*key, **kwargs) == (
            "OBSERVED_SECOND_CONVERSION" if prices else "NO_TRADE_IN_SECOND")
        assert source.import_capture(*key, **kwargs) == "ALREADY_PRESENT"
    assert source.cached_rates(keys) == {keys[i]: Decimal("0.9999") for i in (0, 32)}
    states = source.lookup_or_queue(keys)
    assert len(states) == 33 and sum(r.get("reason") == "NO_TRADE_IN_SECOND" for r in states.values()) == 31
    assert source._thread is None


@pytest.mark.parametrize("fault", ["second", "currency", "hash", "conflict", "disagreement", "old_tick"])
def test_pinned_backfill_refuses_wrong_second_currency_and_overwrite(tmp_path, fault):
    source = FrankUSDSource(tmp_path)
    url = capture_url(*OTHER)
    raw = capture("USDC", ("0.9998",))
    if fault == "conflict":
        source.import_capture(*OTHER, url=url, raw=raw, sha256=hashlib.sha256(raw).hexdigest())
        raw = capture("USDC", ())
    elif fault == "second":
        url = capture_url("USDC", SECOND-1)
    elif fault == "currency":
        raw = capture("SOL")
    elif fault == "disagreement":
        raw = capture("USDC", ("0.99", "1.00"))
    elif fault == "old_tick":
        raw = capture("USDC", stamp="2023-11-14T22:13:19.999999999Z")
    with pytest.raises(ValueError):
        source.import_capture(*OTHER, url=url, raw=raw,
                              sha256="0"*64 if fault == "hash" else hashlib.sha256(raw).hexdigest())
    assert source.cached_rates([OTHER]) == ({OTHER: Decimal("0.9998")} if fault == "conflict" else {})


def test_only_an_explicit_refresh_sends_one_private_bounded_request_per_key(tmp_path):
    received, release = Event(), Event()
    requests = []
    raw = capture()

    def open_capture(request, *, timeout):
        requests.append((request, timeout))
        received.set()
        assert release.wait(2)
        return Response(raw)

    source = FrankUSDSource(tmp_path, opener=open_capture)
    assert source.cached_rates([KEY]) == {}
    assert requests == []
    assert list(tmp_path.iterdir()) == []
    try:
        assert source.lookup_or_queue([KEY, KEY, ("SEED", SECOND), ("SOL", True), ("SOL",), "bad"]) == {
            KEY: {"status": "PENDING"},
        }
        assert received.wait(2)
        assert source.lookup_or_queue([KEY]) == {KEY: {"status": "PENDING"}}
        assert source.cached_rates([KEY]) == {}
    finally:
        release.set()
        drain(source)
    assert len(requests) == 1
    request, timeout = requests[0]
    url = urlsplit(request.full_url)
    assert (url.scheme, url.netloc, url.path, url.fragment) == (
        "https", "api.kraken.com", "/0/public/PostTrade", "",
    )
    assert parse_qs(url.query) == {
        "symbol": ["SOL/USD"], "from_ts": ["2023-11-14T22:13:19.999999999Z"],
        "to_ts": ["2023-11-14T22:13:20.999999999Z"], "count": ["1000"],
    }
    assert request.get_method() == "GET" and request.data is None and 0 < timeout < 30
    assert request.header_items() == [("Accept", "application/json")]
    reopened = FrankUSDSource(tmp_path, opener=open_capture)
    assert reopened.cached_rates([KEY]) == {KEY: Decimal("53.24")}
    evidence = reopened.lookup_or_queue([KEY])[KEY]
    assert evidence == {"status": "OBSERVED_SECOND_CONVERSION", "usd_per_quote_unit": "53.24",
                        "source": "KRAKEN_SPOT_POST_TRADE", "source_at": SECOND,
                        "source_sha256": hashlib.sha256(raw).hexdigest()}
    path, = (tmp_path / "frank-buy-usd-cache-v1").iterdir()
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.read_bytes() == request.full_url.encode() + b"\n" + hashlib.sha256(raw).hexdigest().encode() + b"\n" + raw
    assert len(requests) == 1


@pytest.mark.parametrize(("prices", "reason"), [
    ((), "NO_TRADE_IN_SECOND"),
    (("1", "1.01"), "IN_SECOND_PRICES_DISAGREE"),
    (("1",) * 1000, "SOURCE_WINDOW_SATURATED"),
])
def test_well_formed_but_unavailable_capture_remains_private_and_terminal(tmp_path, prices, reason):
    requests = []

    def open_capture(request, *, timeout):
        requests.append(request.full_url)
        return Response(capture("USDC", prices))

    source = FrankUSDSource(tmp_path, opener=open_capture)
    source.lookup_or_queue([OTHER])
    drain(source)
    reopened = FrankUSDSource(tmp_path, opener=open_capture)
    assert reopened.lookup_or_queue([OTHER]) == {
        OTHER: {"status": "UNAVAILABLE", "reason": reason, "terminal": True},
    }
    assert reopened.cached_rates([OTHER]) == {}
    assert len(requests) == 1


@pytest.mark.parametrize("raw", [
    b"bad response", b" " * (_MAX_CAPTURE + 1),
    capture("USDC"), capture(stamp="2023-11-14T22:13:21.001Z"),
])
def test_invalid_or_unbound_captures_do_not_become_permanent_and_retry_safely(tmp_path, raw):
    now = [SECOND + 20]
    responses = [raw, capture()]

    def open_capture(request, *, timeout):
        return Response(responses.pop(0))

    source = FrankUSDSource(tmp_path, opener=open_capture, clock=lambda: now[0])
    source.lookup_or_queue([KEY])
    drain(source)
    assert source.lookup_or_queue([KEY])[KEY]["status"] == "RETRYABLE"
    assert list(tmp_path.iterdir()) == []
    assert len(responses) == 1
    now[0] += 15
    assert source.lookup_or_queue([KEY])[KEY]["status"] == "PENDING"
    drain(source)
    assert source.cached_rates([KEY]) == {KEY: Decimal("53.24")}


@pytest.mark.parametrize("retry_after", [1, 120])
def test_http_429_suppresses_already_queued_peers_and_honors_retry_after(tmp_path, retry_after):
    now = [SECOND + 20]
    requests = []

    def open_capture(request, *, timeout):
        requests.append(request.full_url)
        if len(requests) == 1:
            headers = {"Retry-After": str(retry_after)}
            raise HTTPError(request.full_url, 429, "sensitive body", headers, BytesIO(b"private"))
        return Response(capture())

    source = FrankUSDSource(tmp_path, opener=open_capture, clock=lambda: now[0])
    first = source.lookup_or_queue([KEY, OTHER])
    assert all(row["status"] == "PENDING" for row in first.values())
    drain(source)
    assert len(requests) == 1
    assert list(tmp_path.iterdir()) == []
    now[0] += retry_after - 1
    assert source.lookup_or_queue([OTHER]) == {OTHER: {"status": "RETRYABLE", "reason": "SOURCE_COOLDOWN", "retry_after_seconds": 1}}
    assert len(requests) == 1
    now[0] += 1
    assert source.lookup_or_queue([KEY])[KEY]["status"] == "PENDING"
    drain(source)
    assert len(requests) == 2
    assert source.cached_rates([KEY]) == {KEY: Decimal("53.24")}


def test_transport_timeout_is_retryable_and_does_not_block_other_keys(tmp_path):
    requests = []

    def open_capture(request, *, timeout):
        requests.append(request.full_url)
        if len(requests) == 1:
            raise TimeoutError("sensitive transport detail")
        return Response(capture("USDC"))

    source = FrankUSDSource(tmp_path, opener=open_capture)
    source.lookup_or_queue([KEY, OTHER])
    drain(source)
    assert source.lookup_or_queue([KEY]) == {KEY: {"status": "RETRYABLE", "reason": "SOURCE_READ_INCOMPLETE", "retry_after_seconds": 15}}
    assert source.cached_rates([KEY, OTHER]) == {OTHER: Decimal("53.24")}
    assert len(requests) == 2


def test_truncated_http_body_never_becomes_a_terminal_miss(tmp_path):
    raw = capture(prices=())

    def open_capture(request, *, timeout):
        response = Response(raw)
        response.headers = {"Content-Length": str(len(raw) + 1)}
        return response

    source = FrankUSDSource(tmp_path, opener=open_capture)
    source.lookup_or_queue([KEY])
    drain(source)
    assert source.lookup_or_queue([KEY])[KEY]["status"] == "RETRYABLE"
    assert list(tmp_path.iterdir()) == []


def test_redirect_does_not_release_source_inputs_to_a_second_host(tmp_path):
    requests = []

    class Redirect(HTTPSHandler):
        def https_open(self, request):
            requests.append(request.full_url)
            headers = Message()
            headers["Location"] = "https://example.invalid/unexpected"
            response = addinfourl(BytesIO(b""), headers, request.full_url, 302)
            response.msg = "Move"
            return response

    source = FrankUSDSource(tmp_path, opener=build_opener(Redirect(), _NoRedirects()).open)
    source.lookup_or_queue([KEY])
    drain(source)
    assert len(requests) == 1 and urlsplit(requests[0]).hostname == "api.kraken.com"
    assert source.lookup_or_queue([KEY])[KEY]["reason"] == "SOURCE_HTTP_UNAVAILABLE"


def test_corrupt_capture_is_hidden_on_cache_only_reads_and_refetched_on_demand(tmp_path):
    requests = []

    def open_capture(request, *, timeout):
        requests.append(request.full_url)
        return Response(capture())

    source = FrankUSDSource(tmp_path, opener=open_capture)
    source.lookup_or_queue([KEY])
    drain(source)
    path, = (tmp_path / "frank-buy-usd-cache-v1").iterdir()
    path.write_bytes(path.read_bytes().replace(b"53.2400", b"60.2400"))
    assert source.cached_rates([KEY]) == {}
    assert len(requests) == 1
    source.lookup_or_queue([KEY])
    drain(source)
    assert len(requests) == 2
    assert source.cached_rates([KEY]) == {KEY: Decimal("53.24")}


def test_cached_empty_capture_cannot_be_reused_for_another_second(tmp_path):
    next_key = ("SOL", SECOND + 1)
    replies = [capture(prices=()), capture(stamp="2023-11-14T22:13:21.472Z")]
    source = FrankUSDSource(tmp_path, opener=lambda request, timeout: Response(replies.pop(0)))
    source.lookup_or_queue([KEY])
    drain(source)
    path, = (tmp_path / "frank-buy-usd-cache-v1").iterdir()
    path.rename(path.with_name(f"SOL-{SECOND + 1}.capture"))
    assert source.lookup_or_queue([next_key])[next_key]["status"] == "PENDING"
    drain(source)
    assert source.cached_rates([next_key]) == {next_key: Decimal("53.24")}


def test_overlapping_pages_bound_pending_work_and_can_resume_deferred_keys(tmp_path, monkeypatch):
    from mission_agent.mission_control import frank_usd_source

    monkeypatch.setattr(frank_usd_source, "_MAX_PENDING", 2)
    entered, release = Event(), Event()
    requests = []

    def open_capture(request, *, timeout):
        asset = parse_qs(urlsplit(request.full_url).query)["symbol"][0].split("/")[0]
        requests.append(asset)
        if len(requests) == 1:
            entered.set()
            assert release.wait(2)
        return Response(capture(asset))

    third = ("USDT", SECOND)
    source = FrankUSDSource(tmp_path, opener=open_capture)
    try:
        assert source.lookup_or_queue([KEY, OTHER]) == {
            KEY: {"status": "PENDING"}, OTHER: {"status": "PENDING"},
        }
        assert entered.wait(2)
        for _ in range(3):
            assert source.lookup_or_queue([third, KEY]) == {
                third: {"status": "DEFERRED"}, KEY: {"status": "PENDING"},
            }
        assert requests == ["SOL"]
    finally:
        release.set()
        drain(source)
    assert requests == ["SOL", "USDC"]
    assert source.cached_rates([third]) == {}
    assert source.lookup_or_queue([third]) == {third: {"status": "PENDING"}}
    drain(source)
    assert requests == ["SOL", "USDC", "USDT"]
    assert source.cached_rates([KEY, OTHER, third]).keys() == {KEY, OTHER, third}


def test_expired_retry_entries_are_removed_even_when_old_pages_are_not_reopened(tmp_path):
    now = [SECOND]
    source = FrankUSDSource(tmp_path, opener=lambda request, timeout: Response(b"invalid"),
                            clock=lambda: now[0])
    source.lookup_or_queue([KEY])
    drain(source)
    assert KEY in source._retry
    now[0] += 15
    source.lookup_or_queue([OTHER])
    drain(source)
    assert set(source._retry) == {OTHER}
