from decimal import Decimal
import hashlib
import json

import pytest

from mission_agent.mission_control.frank_usd_source import FrankUSDSource
from mission_agent.mission_control.frank_buys import _add_usd_supplements, _buy_usd
from mission_agent.signals.historical_usd_tick import (
    capture_url, observe_usdc_window, usdc_window_urls,
)

AT = 1720254159
KEY = ("USDC", AT)
URLS = usdc_window_urls(AT)
B = [{"a": 13, "T": AT*1000, "p": "0.99965", "q": "325.125"}]
F = [[14, AT*1000+999, -20.1, 0.99965]]


def receipt(url, obj):
    raw = json.dumps(obj).encode()
    return dict(url=url, raw=raw, sha256=hashlib.sha256(raw).hexdigest())


def make(tmp_path, *, empty=True):
    source = FrankUSDSource(tmp_path, opener=lambda *a, **kw: pytest.fail("network"))
    if empty:
        source.import_capture(*KEY, **receipt(capture_url(*KEY), {"result":{"count":0,"trades":[]}}))
    return source


@pytest.mark.parametrize("first,second", [(B, []), ([], F), (B, F)])
@pytest.mark.parametrize("refresh", [True, False])
def test_same_second_receipts_are_estimates_and_use_only_the_swap(tmp_path, first, second, refresh):
    source = make(tmp_path)
    for venue, trades in [("binance_us", first), ("bitfinex", second)]:
        proof = receipt(URLS[venue], trades)
        source.import_usdc_supplement(AT, **proof)
        assert source.import_usdc_supplement(AT, **proof) == "ALREADY_PRESENT"
    source = make(tmp_path, empty=False)
    assert source.cached_rates([KEY]) == {KEY: Decimal("0.99965")}
    item = dict(currency="USDC", paid="100", quantity="10", swap_amounts=dict(other_outflow="2"))
    identity = dict(signature="s", mint="x", slot=502, wallet="w", raw_hash="h", block_time=AT)
    captures = {}
    assert _add_usd_supplements(source, [(item, identity)], {}, captures, refresh=refresh) == {}
    result = _buy_usd(item, identity, {}, captures)
    assert result["estimated_spent_usd"] == "99.965" and result["estimated_entry_price_usd"] == "9.9965"
    assert result["spent_usd"] is result["entry_price_usd"] is None
    assert source._thread is None


@pytest.mark.parametrize("fault", ["hash", "wrong_symbol", "before", "after", "other_second", "bool",
                                    "zero", "duplicate_id", "missing", "nan", "infinite", "bad_size",
                                    "extra_field", "wrapper"])
def test_wrong_response_is_rejected(tmp_path, fault):
    source = make(tmp_path)
    bad = dict(before=[[3, AT*1000-1, 1, 1]], after=[[3, AT*1000+1000, 1, 1]],
               bool=[[True, AT*1000, 1, 1]], zero=[[3, AT*1000, 2, 0]], duplicate_id=F+F,
               missing=[{}], nan=[[3, AT*1000, 2, float("nan")]], infinite=[[3, AT*1000, float("inf"), 1]],
               bad_size=[[3, AT*1000, 0, 1]], extra_field=[F[0]+[2]], wrapper={"error": "denied"})
    proof = receipt(URLS["bitfinex"], bad.get(fault, F))
    if fault == "hash":
        proof["sha256"] = "0"*64
    if fault == "wrong_symbol":
        proof["url"] = proof["url"].replace("UDCUSD", "UDCUST")
    if fault == "other_second":
        proof["url"] = usdc_window_urls(AT+1)["bitfinex"]
    with pytest.raises(ValueError):
        source.import_usdc_supplement(AT, **proof)
    assert not source.cached_rates([KEY])


@pytest.mark.parametrize("fault", ["cross", "within", "corrupt", "saturated", "empty"])
def test_no_price_on_disagreement_or_bad_evidence(tmp_path, fault):
    source = make(tmp_path)
    source.import_usdc_supplement(AT, **receipt(URLS["binance_us"], B if fault != "empty" else []))
    rows = {"cross":[[1, AT*1000, 2, 1]], "within":F+[[1, AT*1000, 2, 1]],
            "saturated":F*1000, "corrupt":F, "empty":[]}[fault]
    source.import_usdc_supplement(AT, **receipt(URLS["bitfinex"], rows))
    if fault == "corrupt":
        source._path(KEY).with_suffix(".bitfinex.capture").write_bytes(b"damaged")
    assert not source.cached_rates([KEY])
    assert source.lookup_or_queue([KEY])[KEY]["status"] == "UNAVAILABLE"


def test_missing_or_conflicting_capture_not_overwritten(tmp_path):
    source = make(tmp_path, empty=False)
    with pytest.raises(ValueError, match="VERIFIED_EMPTY"):
        source.import_usdc_supplement(AT, **receipt(URLS["binance_us"], B))
    source = make(tmp_path)
    source.import_usdc_supplement(AT, **receipt(URLS["binance_us"], B))
    with pytest.raises(ValueError, match="CONFLICT"):
        source.import_usdc_supplement(AT, **receipt(URLS["binance_us"], []))
    assert not source.cached_rates([("USDT", AT), ("SOL", AT), ("USDC", AT+1)])
    assert source.cached_rates([KEY])[KEY] == Decimal("0.99965")
    assert observe_usdc_window(AT, url=URLS["binance_us"], raw=b'[{"a":1,"a":2}]')["status"] == "UNAVAILABLE"
