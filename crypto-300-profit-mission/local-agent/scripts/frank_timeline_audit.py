"""Offline comparison of a *pre-frozen*, independently annotated window and HTTP rows.

The caller is responsible for binding the window to the original archives and
including every page of both scopes. Never infer the denominator from trades,
the dashboard, or a signature-level net. This gate only compares the supplied
legs. It cannot certify upstream capture, category eligibility or delivery.
"""
from collections import Counter
from decimal import Decimal
from fractions import Fraction
import hashlib
import re

from mission_agent.signals.runtime_io import parse_unique_json


def _number(text):
    if not isinstance(text, str) or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", text):
        raise ValueError("MISSING_OR_INVALID_AMOUNT")
    return Decimal(text)


def _identity(row, instruction):
    key = row["signature"], row["mint"], row["slot"], row["at"], row["direction"], instruction
    if not (all(isinstance(s, str) and s for s in key[:2]) and key[4] in ("BUY", "SELL")
            and all(type(v) is int and v >= 0 for v in (key[2], key[3], instruction))):
        raise ValueError("INVALID_LEG_IDENTITY")
    return key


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
    return key, qty, currency, dex, other, wallet, split, incoming, outgoing


def compare_timeline(reference, rows):
    """Reject an empty window, repeated reference identities and any unmatched leg."""
    expected = Counter(_record(r, reference=True) for r in reference)
    unique = {item[0] for item in expected}
    if not unique or len(unique) != sum(expected.values()):
        raise ValueError("EMPTY_OR_REPEATED_REFERENCE")
    actual = Counter(_record(r, reference=False) for r in rows)
    return dict(status="PASS" if actual == expected else "FAIL",
                expected=sum(expected.values()), observed=sum(actual.values()),
                missing=sum((expected - actual).values()), unexpected=sum((actual - expected).values()))


def verify_window(reference_path, reference_sha256, expected_count, actual_path):
    """Bind the complete export to a separately frozen, independently annotated set."""
    try:
        raw = reference_path.read_bytes()
        if not reference_sha256 or hashlib.sha256(raw).hexdigest() != reference_sha256:
            raise ValueError("REFERENCE_HASH_MISMATCH")
        expected = parse_unique_json(raw, require_dict=False, reject_nonfinite=True)
        actual = parse_unique_json(actual_path.read_bytes(), require_dict=False, reject_nonfinite=True)
        if (not isinstance(expected, list) or not isinstance(actual, list)
                or type(expected_count) is not int or not expected_count or len(expected) != expected_count
                or any("gross_in" not in r or "internal_out" not in r for r in expected)):
            raise ValueError("INCOMPLETE_TIMELINE_WINDOW")
        return {**compare_timeline(expected, actual), "reference_sha256": reference_sha256}
    except (KeyError, TypeError, ValueError, OverflowError, OSError, RecursionError):
        return {"status": "FAIL", "reason": "INVALID_TIMELINE_WINDOW"}
