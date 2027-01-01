"""Offline exact-second interpretation of spot market trade captures.

The caller owns authenticated collection and the separate signed-buy binding.
A market print is a payment-asset conversion, never that buy's fiat fill.
"""
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import re
from urllib.parse import urlencode

from .reconciliation import _object
from .runtime_io import parse_unique_json

_BASE = "https://api.kraken.com/0/public/PostTrade"
_ASSETS = frozenset({"SOL", "USDC", "USDT"})
_COUNT = 1000
_MAX_CAPTURE = 2 * 1024 * 1024
_DECIMAL = re.compile(r"[0-9]{1,20}(?:\.[0-9]{1,30})?\Z")
_TIMESTAMP = re.compile(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(\.[0-9]{1,9})?Z\Z", re.ASCII)
_ID = re.compile(r"[A-Z0-9-]{1,19}\Z", re.ASCII)

def _second(value):
    if type(value) is not int or not 0 <= value <= 4_000_000_000:
        raise ValueError("INVALID_TRADE_SECOND")
    return datetime.fromtimestamp(value, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")

def capture_url(asset, block_time):
    if not isinstance(asset, str) or asset not in _ASSETS:
        raise ValueError("INVALID_PAYMENT_ASSET")
    target = _second(block_time)
    if block_time == 0:
        raise ValueError("INVALID_TRADE_SECOND")
    return _window(asset + "/USD", block_time, target)

def _window(symbol, block_time, target, bounds=None):
    lo, hi = bounds or (0, 999999999)
    # Kraken begins strictly after from_ts and includes to_ts.
    return _BASE + "?" + urlencode({
        "symbol": symbol,
        "from_ts": (target + f".{lo-1:09d}Z" if lo else _second(block_time-1) + ".999999999Z"),
        "to_ts": target + f".{hi:09d}Z", "count": _COUNT,
    })


# Each bridge needs two actual executions in the same UTC second.
# The USDC/USDT quote is inverted relative to BTC/USDC and needs USDT/USD.
BRIDGES = (("BTC/USDC", "BTC/USD"), ("ETH/USDC", "ETH/USD"),
           ("SOL/USDC", "SOL/USD"), ("USDC/USDT", "USDT/USD"))


# The public-market worker only needs USD legs for these assets. Keep the
# single-venue worker's legacy collection plan unchanged.
ADDITIONAL_USD_ASSETS = ('XRP', 'ADA', 'LTC', 'DOGE')
RESERVE_USD_ASSETS = ('ALGO', 'HBAR', 'OP', 'ARB', 'BCH', 'SHIB', 'PENGU', 'INJ')
EXTENDED_USD_ASSETS = ('SYRUP', 'BIO', 'RED', 'MINA', 'XPL', 'TON', 'TIA', 'ETHFI', 'PROVE',
                       'RENDER', 'FLOKI', 'ICP', 'PNUT', 'PAXG', 'VET', 'TRUMP', 'ASTER', 'TURBO')
SPOT_USD_ASSETS = ('ZEC', 'SUI', 'NEAR', 'PEPE', 'LINK', 'BNB', 'HYPE', 'AVAX',
                   'WLD', 'ENA', 'STRK', 'AAVE', 'PUMP', 'UNI', 'TAO')

def bridge_url(symbol, second):
    if symbol not in ({pair for route in BRIDGES for pair in route}
                      | {asset+'/USD' for asset in ADDITIONAL_USD_ASSETS + SPOT_USD_ASSETS + RESERVE_USD_ASSETS + EXTENDED_USD_ASSETS + ('EUR',)}):
        raise ValueError("INVALID_BRIDGE_PAIR")
    return _window(symbol, second, _second(second))

def usdc_window_urls(second, *, bounds=None):
    return spot_dollar_urls("USDC", second, bounds=bounds)

def spot_dollar_urls(asset, second, *, bounds=None):
    """The pair and both bounds must be present on the actual request."""
    _second(second)
    if asset not in ("USDC", "USDT", "BTC", "ETH", "SOL", *ADDITIONAL_USD_ASSETS):
        raise ValueError("INVALID_DOLLAR_PAIR")
    code = {"USDC": "UDC", "USDT": "UST", "DOGE": "DOGE:"}.get(asset, asset)
    bitfinex_symbol = f"t{code}USD"
    lo, hi = bounds or (0, 999)
    start, end = second * 1000 + lo, second * 1000 + hi
    return {
        "binance_us": "https://api.binance.us/api/v3/aggTrades?" + urlencode({
            "symbol": asset+"USD", "startTime": start, "endTime": end, "limit": _COUNT,
        }),
        "bitfinex": f"https://api-pub.bitfinex.com/v2/trades/{bitfinex_symbol}/hist?" + urlencode({
            "start": start, "end": end, "limit": _COUNT, "sort": 1,
        }),
    }

def observe_usdc_window(second, *, url, raw, bounds=None):
    return observe_spot_dollar("USDC", second, url=url, raw=raw, bounds=bounds)

def observe_spot_dollar(asset, second, *, url, raw, bounds=None):
    """Read a bounded Binance.US or Bitfinex response without trusting a derived rate."""
    urls = spot_dollar_urls(asset, second, bounds=bounds)
    venue = next((name for name, target in urls.items() if target == url), None)
    if venue is None or not isinstance(raw, bytes) or len(raw) > _MAX_CAPTURE:
        return {"status": "UNAVAILABLE", "reason": "CAPTURE_INVALID"}
    try:
        rows = parse_unique_json(raw, parse_float=Decimal, require_dict=False,
                             duplicate_error=(ValueError, "duplicate JSON key"))
        if not isinstance(rows, list):
            raise ValueError
        if len(rows) >= _COUNT and bounds is None:
            return {"status": "UNAVAILABLE", "reason": "SOURCE_WINDOW_SATURATED"}
        ids, prices = {}, set()
        for row in rows:
            if venue == "binance_us":
                ident, ms, price, size = (row[k] for k in ("a", "T", "p", "q"))
                if (not isinstance(row, dict) or row.get('s', asset+'USD') != asset+'USD'
                        or not _DECIMAL.fullmatch(price)
                        or not _DECIMAL.fullmatch(size) or Decimal(size) <= 0):
                    raise ValueError
            else:
                if not isinstance(row, list) or len(row) != 4:
                    raise ValueError
                ident, ms, size, price = row
                # Bitfinex uses signed size to distinguish buyer and seller.
                if (type(size) not in (int, Decimal) or not size or type(price) not in (int, Decimal)
                        or not _DECIMAL.fullmatch(str(price))):
                    raise ValueError
            if (type(ms) is not int or ms // 1000 != second or type(ident) is not int
                    or ident < 0 or ident in ids or Decimal(price) <= 0):
                raise ValueError
            if bounds is not None and not bounds[0] <= ms % 1000 <= bounds[1]:
                raise ValueError
            ids[ident] = (ms, price, size)
            prices.add(Decimal(price))
    except (LookupError, ValueError, TypeError, ArithmeticError, RecursionError):
        return {"status": "UNAVAILABLE", "reason": "SOURCE_TRADE_INVALID"}
    if bounds is not None and len(rows) >= _COUNT:
        return {"status": "UNAVAILABLE", "reason": "SOURCE_WINDOW_SATURATED", "_rows": ids}
    if not prices:
        return {"status": "UNAVAILABLE", "reason": "NO_TRADE_IN_SECOND"}
    if len(prices) != 1:
        return {"status": "UNAVAILABLE", "reason": "IN_SECOND_PRICES_DISAGREE"}
    return {"status": "OBSERVED_SECOND_CONVERSION", "source": venue, "source_at": second,
            **({"_rows": ids} if bounds is not None else {}),
            "source_sha256": hashlib.sha256(raw).hexdigest(), "matched_trade_count": len(ids),
            "usd_per_quote_unit": format(prices.pop(), "f")}

def observe_usd_tick(asset, block_time, *, url, raw):
    """Accept only an unambiguous bounded market observation in that second."""
    expected = capture_url(asset, block_time)
    result = _observe_pair(asset, "USD", block_time, expected, url, raw, bridge=False)
    if "quote_per_base" in result:
        result["usd_per_quote_unit"] = result.pop("quote_per_base")
        result["scope"] = "PAYMENT_ASSET_MARKET_TRADE_NOT_FIAT_FILL"
    return result

def observe_bridge_tick(symbol, second, *, url, raw):
    expected = bridge_url(symbol, second)
    return _observe_pair(*symbol.split("/"), second, expected, url, raw, bridge=True)

def _observe_pair(asset, quote, block_time, expected, url, raw, *, bridge, bounds=None):
    if url != expected or not isinstance(raw, bytes) or len(raw) > _MAX_CAPTURE:
        return {"status": "UNAVAILABLE", "reason": "CAPTURE_INVALID"}
    payload = _object(raw)
    result = payload.get("result") if isinstance(payload, dict) and not payload.get("error") else None
    if not isinstance(result, dict):
        return {"status": "UNAVAILABLE", "reason": "SOURCE_RESULT_INVALID"}
    rows, count = result.get("trades"), result.get("count")
    if not isinstance(rows, list) or type(count) is not int or count != len(rows):
        return {"status": "UNAVAILABLE", "reason": "SOURCE_COUNT_INVALID"}
    if count >= _COUNT and bounds is None:
        return {"status": "UNAVAILABLE", "reason": "SOURCE_WINDOW_SATURATED"}
    if not rows:
        return {"status": "UNAVAILABLE", "reason": "NO_TRADE_IN_SECOND"}
    seen, prints, prices, venues = {}, {}, set(), set()
    second = _second(block_time)
    for row in rows:
        if not isinstance(row, dict):
            return {"status": "UNAVAILABLE", "reason": "SOURCE_TRADE_INVALID"}
        stamp, ident, price = (row.get(key) for key in ("trade_ts", "trade_id", "price"))
        match = _TIMESTAMP.fullmatch(stamp) if isinstance(stamp, str) else None
        # Kraken spot trade symbols and ledger asset codes can differ.
        base_matches = row.get("base_asset") == asset or (
            bridge and (asset, row.get("base_asset")) in (("BTC", "XBT"), ("DOGE", "XDG")))
        if (row.get("symbol") != asset + "/" + quote or not base_matches
                or row.get("quote_asset") != quote or match is None or match.group(1) != second
                or not isinstance(ident, str) or not _ID.fullmatch(ident) or ident in seen
                or not isinstance(price, str) or not _DECIMAL.fullmatch(price)):
            return {"status": "UNAVAILABLE", "reason": "SOURCE_TRADE_INVALID"}
        if bridge:
            venue = row.get("trade_venue")
            if not isinstance(venue, str) or not _ID.fullmatch(venue):
                return {"status": "UNAVAILABLE", "reason": "SOURCE_TRADE_INVALID"}
            venues.add(venue)
        size = row.get("quantity")
        if (bridge or size is not None) and (
                not isinstance(size, str) or not _DECIMAL.fullmatch(size) or Decimal(size) <= 0):
            return {"status": "UNAVAILABLE", "reason": "SOURCE_TRADE_INVALID"}
        if bounds is not None:
            ns = int((match.group(2) or ".")[1:].ljust(9, "0"))
            if not bounds[0] <= ns <= bounds[1]:
                return {"status": "UNAVAILABLE", "reason": "SOURCE_TRADE_INVALID"}
            prints[ident] = (stamp, price, size, row.get("trade_venue"))
        price = Decimal(price)
        if price <= 0:
            return {"status": "UNAVAILABLE", "reason": "SOURCE_TRADE_INVALID"}
        seen[ident] = stamp
        prices.add(price)
    if bounds is not None and count >= _COUNT:
        return {"status": "UNAVAILABLE", "reason": "SOURCE_WINDOW_SATURATED", "_rows": prints}
    if len(prices) != 1 or len(venues) > 1:
        return {"status": "UNAVAILABLE", "reason": "IN_SECOND_PRICES_DISAGREE"}

    rate = format(prices.pop(), "f")
    if "." in rate:
        rate = rate.rstrip("0").rstrip(".")
    return {"status": "OBSERVED_SECOND_CONVERSION",
            "source": "KRAKEN_SPOT_POST_TRADE", "source_url": url,
            "source_at": block_time, "source_sha256": hashlib.sha256(raw).hexdigest(),
            **({"_rows": prints} if bounds is not None else {}),
            "matched_trade_count": len(seen), "quote_per_base": rate,
            **({"trade_venue": venues.pop()} if bridge else {}),
            "matched_trades": [{"id": ident, "trade_ts": stamp} for ident, stamp in sorted(seen.items())]}

def window_bounds(venue):
    """Inclusive offsets at the venue's native timestamp precision."""
    return (0, 999 if venue in ("bitfinex", "binance_us") else 999999999)

def slice_url(key, venue, bounds):
    asset, second = key
    if venue in ("bitfinex", "binance_us"):
        return usdc_window_urls(second, bounds=bounds)[venue]
    return _window(venue or asset + "/USD", second, _second(second), bounds)

def observe_slice(key, venue, bounds, *, url, raw):
    """Validate every ID and timestamp, including the parent before splitting."""
    if url != slice_url(key, venue, bounds):
        return {"status": "UNAVAILABLE", "reason": "CAPTURE_INVALID"}
    if venue in ("bitfinex", "binance_us"):
        return observe_usdc_window(key[1], url=url, raw=raw, bounds=bounds)
    base, quote = venue.split("/") if venue else (key[0], "USD")
    row = _observe_pair(base, quote, key[1], url, url, raw, bridge=bool(venue), bounds=bounds)
    if not venue and "quote_per_base" in row:
        row["usd_per_quote_unit"] = row.pop("quote_per_base")
    return row

def merge_slices(parent, children):
    """Accept only disjoint children covering all prints seen in the parent."""
    ids = {}
    chosen = None
    digests = []
    for child in children:
        if child.get("reason") == "NO_TRADE_IN_SECOND":
            digests.append(child["source_sha256"])
            continue
        if child.get("status") != "OBSERVED_SECOND_CONVERSION":
            return child
        if ids.keys() & child["_rows"].keys():
            return {"status": "UNAVAILABLE", "reason": "WINDOW_COVERAGE_CONFLICT", "terminal": True}
        ids.update(child["_rows"])
        digests.append(child["source_sha256"])
        if chosen:
            if (chosen.get("trade_venue") != child.get("trade_venue")
                    or Decimal(chosen.get("usd_per_quote_unit", chosen.get("quote_per_base")))
                    != Decimal(child.get("usd_per_quote_unit", child.get("quote_per_base")))):
                return {"status": "UNAVAILABLE", "reason": "IN_SECOND_PRICES_DISAGREE", "terminal": True}
        else:
            chosen = child
    if not chosen or any(ids.get(k) != v for k, v in parent["_rows"].items()):
        return {"status": "UNAVAILABLE", "reason": "WINDOW_COVERAGE_CONFLICT", "terminal": True}
    merged = dict(chosen, _rows=ids, matched_trade_count=len(ids),
                  source_sha256=hashlib.sha256("".join(digests).encode("ascii")).hexdigest())
    if "matched_trades" in chosen:
        merged["matched_trades"] = [trade for part in children for trade in part.get("matched_trades", [])]
    return merged
