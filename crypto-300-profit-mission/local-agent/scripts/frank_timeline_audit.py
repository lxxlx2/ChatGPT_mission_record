"""Offline comparison of a *pre-frozen*, independently annotated window and HTTP rows.

The caller is responsible for binding the window to the original archives and
including every page of both scopes. Never infer the denominator from trades,
the dashboard, or a signature-level net. This gate only compares the supplied
legs. It cannot certify upstream capture, category eligibility or delivery.
"""
from collections import Counter, defaultdict
from decimal import Decimal, localcontext
from fractions import Fraction
import hashlib
import re

from mission_agent.hashing import digest
from mission_agent.signals.route_buy import QUOTE_UNITS
from mission_agent.signals.runtime_io import parse_unique_json, read_regular_file_bytes


def _number(text):
    if not isinstance(text, str) or len(text) > 300 or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", text):
        raise ValueError("MISSING_OR_INVALID_AMOUNT")
    return Decimal(text)


def _identity(row, instruction):
    key = row["signature"], row["mint"], row["slot"], row["at"], row["direction"], instruction
    if not (all(isinstance(s, str) and s for s in key[:2]) and key[4] in ("BUY", "SELL")
            and all(type(v) is int and v >= 0 for v in (key[2], key[3], instruction)) and instruction < 256):
        raise ValueError("INVALID_LEG_IDENTITY")
    return key


def _usd(row, *, reference, dex, qty):
    """Pinned base/quote trades are in price-per-base units. Never assume a stablecoin peg."""
    if not reference:
        direct = (row.get("spent_usd"), row.get("entry_price_usd"))
        estimate = (row.get("estimated_spent_usd"), row.get("estimated_entry_price_usd"))
        basis, bridge = row.get("usd_estimate_basis"), row.get("usd_estimate_bridge")
        venues = [row[k] for k in ("usd_estimate_venues", "usd_receipt_venues") if row.get(k) is not None]
        if direct == estimate == (None, None) and basis is bridge is None and not venues:
            return None
        if estimate == (None, None) and basis is bridge is None and not venues:
            return "receipt", *map(_number, direct)
        if direct != (None, None) or len(venues) != 1 or not isinstance(venues[0], list):
            raise ValueError("CONFLICTING_USD_SOURCES")
        return basis, bridge, tuple(venues[0]), *map(_number, estimate)
    path, receipt = row.get("usd_path"), row.get("usd_receipt")
    if path is receipt is None:
        return None
    if row["split"] or row["direction"] != "BUY" or (path is not None and receipt is not None):
        raise ValueError("INVALID_USD_SCOPE")
    venues, units, total = [], [row["currency"]], Fraction(dex)
    if receipt is not None:
        path = [receipt]
    if not isinstance(path, list) or not 1 <= len(path) <= 3:
        raise ValueError("INVALID_USD_PATH")
    for trade in path:
        base, quote, price = trade["base"], trade["quote"], Fraction(_number(trade["price"]))
        if (type(trade["at"]) is not int or trade["at"] != row["at"] or not price
                or not re.fullmatch("[a-f0-9]{64}", trade["source_sha256"])
                or not isinstance(trade["venue"], str) or not trade["venue"].strip()
                or units[-1] not in (base, quote)):
            raise ValueError("UNBOUND_USD_TRADE")
        venues.append(trade["venue"])
        forward = units[-1] == base
        units.append(quote if forward else base)
        total *= price if forward else 1 / price
    if (units[-1] != "USD" or len(set(units)) != len(units)
            or any(not re.fullmatch("[A-Z0-9]+", asset) for asset in units)):
        raise ValueError("INVALID_USD_UNITS")
    bridge = " → ".join(units[1:-1]) or None
    basis = "PAYMENT_ASSET_CROSS_SAME_SECOND" if bridge else "PAYMENT_ASSET_MARKET_TRADE_SAME_SECOND"
    with localcontext() as ctx:
        ctx.prec = 50
        numbers = tuple(Decimal(x.numerator) / x.denominator for x in (total, total / Fraction(qty)))
    return ("receipt", *numbers) if receipt is not None else (basis, bridge, tuple(venues), *numbers)


def _split_detail(amounts, dex, qty):
    fields = ("matched_legs", "residual_legs", "residuals", "unassigned_route_outflow", "dflow_fee_amount")
    detail = {k: amounts[k] for k in fields if k in amounts}
    if not detail:
        return None
    matched, remaining = detail.get("matched_legs", []), detail["residual_legs"]
    def positive(leg, field):
        value = Fraction(_number(leg[field]))
        if not value:
            raise ValueError("EMPTY_SPLIT_LEG")
        return value
    paid = sum(positive(x, "paid") for x in matched) + sum(positive(x, "input_amount") for x in remaining)
    residual = {x["mint"]: positive(x, "quantity") for x in detail["residuals"]}
    unassigned = Fraction(_number(detail["unassigned_route_outflow"]))
    if (paid + unassigned != dex or sum(positive(x, "quantity") for x in matched + remaining) != qty
            or len(residual) != len(detail["residuals"]) or not remaining
            or ("dflow_fee_amount" in detail and positive(detail, "dflow_fee_amount") != unassigned)):
        raise ValueError("SPLIT_SETTLEMENT_CONFLICT")
    for x in remaining:
        retained = positive(x, "via_retained")
        if (residual.pop(x["via_mint"], None) != retained
                or positive(x, "via_received") != positive(x, "via_spent") + retained):
            raise ValueError("SPLIT_INTERMEDIATE_CONFLICT")
    if residual:
        raise ValueError("MISSING_SPLIT_LEG")
    return digest(detail)


def _record(row, *, reference):
    if reference:
        if not re.fullmatch("[a-f0-9]{64}", row["raw_sha256"]) or type(row["split"]) is not bool:
            raise ValueError("UNBOUND_REFERENCE")
        amounts, split = row, row["split"]
    else:
        split = row.get("route_payment") is not None
        if split and row.get("swap_amounts") is not None:
            raise ValueError("DUPLICATE_PAYMENT")
        amounts = row["route_payment" if split else "swap_amounts"]
    key = _identity(row, amounts["instruction_index"])
    qty = _number(row["quantity"])
    dex = _number(amounts["route_amount" if split and not reference else "dex_amount"])
    other, wallet = _number(amounts["other_outflow"]), _number(amounts["wallet_amount"])
    currency = amounts["currency"]
    buy = row["direction"] == "BUY"
    if not (qty > 0 and dex > 0 and wallet > 0 and (buy or not split)
            and currency in ("SOL", "USDC", "USDT")):
        raise ValueError("INVALID_SETTLEMENT")
    if not reference:
        if split:
            # Retained intermediary. Total route cost is not a single-token cost.
            if any(row.get(k) is not None for k in ("paid", "received", "spent_usd", "entry_price_usd",
                                                    "estimated_spent_usd", "estimated_entry_price_usd")):
                raise ValueError("UNPROVEN_COST")
        elif (row.get("currency") != currency or row.get("received" if buy else "paid") is not None
              or _number(row["paid" if buy else "received"]) != dex):
            raise ValueError("ROW_SETTLEMENT_CONFLICT")
    # A normal one-way route needs no extra display fields. Two-way
    # flows must be present on both sides even if the net is unchanged.
    credit, debit = ("gross_in", "internal_out") if reference else ("route_inflow", "route_outflow")
    if (credit in amounts) != (debit in amounts):
        raise ValueError("INCOMPLETE_ROUTE_AMOUNTS")
    if credit in amounts:
        incoming, outgoing = _number(amounts[credit]), _number(amounts[debit])
    else:
        incoming, outgoing = (0, dex) if buy else (dex, 0)
    if reference:
        signed = Fraction(incoming) - Fraction(outgoing)
        side = -1 if buy else 1
        if signed != side * Fraction(dex) or signed - Fraction(other) != side * Fraction(wallet):
            raise ValueError("REFERENCE_SETTLEMENT_CONFLICT")
    asset, scale = next((mint, dp) for mint, (symbol, dp) in QUOTE_UNITS.items() if symbol == currency)
    if (row.get("quote_mint", asset) != asset or row.get("quote_decimals", scale) != scale
            or any((Fraction(x) * 10**scale).denominator != 1 for x in (dex, other, wallet, incoming, outgoing))):
        raise ValueError("INVALID_QUOTE_UNITS")
    detail = _split_detail(amounts, dex, qty) if split else None
    usd = _usd(row, reference=reference, dex=dex, qty=qty)
    return key, qty, currency, dex, other, wallet, split, incoming, outgoing, detail, usd


def compare_timeline(reference, rows):
    """Reject an empty window, repeated reference identities and any unmatched leg."""
    originals, expected = {}, Counter()
    for r in reference:
        record = _record(r, reference=True)
        stamp = r["raw_sha256"], r["slot"], r["at"]
        if originals.setdefault(r["signature"], stamp) != stamp:
            raise ValueError("CONFLICTING_ORIGINAL")
        expected[record] += 1
    unique = {item[0] for item in expected}
    if not unique or len(unique) != sum(expected.values()):
        raise ValueError("EMPTY_OR_REPEATED_REFERENCE")
    actual = Counter()
    for r in rows:
        if "raw_sha256" in r and r["raw_sha256"] != originals.get(r["signature"], (None,))[0]:
            raise ValueError("ROW_ORIGINAL_CONFLICT")
        actual[_record(r, reference=False)] += 1
    return dict(status="PASS" if actual == expected else "FAIL",
                expected=sum(expected.values()), observed=sum(actual.values()),
                missing=sum((expected - actual).values()), unexpected=sum((actual - expected).values()))


def verify_window(reference_path, reference_sha256, expected_count, actual_path):
    """Bind the complete export to a separately frozen, independently annotated set."""
    try:
        raw = read_regular_file_bytes(reference_path, max_bytes=64 << 20)
        if not reference_sha256 or hashlib.sha256(raw).hexdigest() != reference_sha256:
            raise ValueError("REFERENCE_HASH_MISMATCH")
        expected = parse_unique_json(raw, require_dict=False, reject_nonfinite=True)
        actual = parse_unique_json(read_regular_file_bytes(actual_path, max_bytes=64 << 20),
                                   require_dict=False, reject_nonfinite=True)
        if (not isinstance(expected, list) or not isinstance(actual, list)
                or type(expected_count) is not int or not expected_count or len(expected) != expected_count
                or any("gross_in" not in r or "internal_out" not in r for r in expected)):
            raise ValueError("INCOMPLETE_TIMELINE_WINDOW")
        result = compare_timeline(expected, actual)
        def sequences(items, reference):
            by_mint = defaultdict(list)
            for item in items:
                payment = item if reference else item.get("route_payment") or item["swap_amounts"]
                by_mint[item["mint"]].append(_identity(item, payment["instruction_index"]))
            return by_mint
        order = sequences(expected, True)
        # HTTP pages are newest first within one mint. Preserve the frozen
        # annotation's order for equal seconds, independently of set equality.
        for group in order.values():
            group.sort(key=lambda identity: -identity[3])
        ordered = order == sequences(actual, False)
        priced = sum(r.get("usd_path") is not None or r.get("usd_receipt") is not None for r in expected)
        return {**result, "reference_sha256": reference_sha256, "leg_set": result["status"],
                "display_order": "PASS" if ordered else "FAIL", "status": result["status"] if ordered else "FAIL",
                "usd_reference_legs": priced, "originals": "SUPPLIED_DIGEST_BINDING_ONLY",
                "usd_sources": "SUPPLIED_PATHS_ONLY" if priced else "NOT_VERIFIED"}
    except (KeyError, AttributeError, TypeError, ValueError, ArithmeticError, OSError, RecursionError):
        return {"status": "FAIL", "reason": "INVALID_TIMELINE_WINDOW"}
