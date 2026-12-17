"""Derive a same-second USD/USDC estimate only from two unambiguous Kraken legs."""
from decimal import Decimal, localcontext
from fractions import Fraction

from ..signals.historical_usd_tick import BRIDGES


def cross_observation(second, read, *, independent=False):
    # Never substitute another time, another venue or a stablecoin peg.
    selected = {}
    blocked = None
    missing = None
    for first, second_pair in BRIDGES:
        legs = []
        for symbol in (first, second_pair):
            row = read(symbol)
            if row is None:
                missing = missing or {"status": "INCOMPLETE", "next_pair": symbol}
                if not independent:
                    return missing
                break
            if row.get("reason") == "NO_TRADE_IN_SECOND":
                break
            if row.get("status") != "OBSERVED_SECOND_CONVERSION":
                if not independent or row.get("reason") == "IN_SECOND_PRICES_DISAGREE":
                    return row
                blocked = row
                break
            legs.append(row)
        if len(legs) != 2:
            continue
        left, right = legs
        if (left["trade_venue"] != right["trade_venue"]
                or {r["id"] for r in left["matched_trades"]} & {r["id"] for r in right["matched_trades"]}):
            blocked = {"status": "UNAVAILABLE", "terminal": True, "reason": "UNBOUND_BRIDGE_LEGS"}
            if not independent:
                return blocked
            continue
        quote, dollar = [Fraction(r["quote_per_base"]) for r in legs]
        rate = dollar * quote if first == "USDC/USDT" else dollar / quote
        selected.setdefault(rate, second_pair.split("/")[0])
    if len(selected) > 1:
        return {"status": "UNAVAILABLE", "terminal": True, "reason": "IN_SECOND_PRICES_DISAGREE"}
    if missing:
        return missing
    if not selected:
        return blocked or {"status": "UNAVAILABLE", "terminal": True, "reason": "NO_TRADE_IN_SECOND"}
    rate, bridge = next(iter(selected.items()))
    with localcontext() as context:
        context.prec = 50
        estimate = format(Decimal(rate.numerator) / rate.denominator, "f")
    return {"status": "OBSERVED_SECOND_CONVERSION", "source": "KRAKEN_SPOT_CROSS",
            "source_at": second, "bridge": bridge, "fraction": rate, "usd_per_quote_unit": estimate}
