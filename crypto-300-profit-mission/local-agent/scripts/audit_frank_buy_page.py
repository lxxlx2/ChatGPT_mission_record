"""Offline, two-way check of a saved Frank wallet window against rendered buy rows.

The caller freezes independent per-signature evidence *before* collecting the
unfiltered browser pages. This checks display and payment attribution, not the
completeness of the chain archive, historical delivery or event latency.
"""
import argparse
from collections import Counter
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path
import re

from mission_agent.signals.runtime_io import loads_unique_json, open_regular_file


def _require(condition, reason):
    if not condition:
        raise ValueError(reason)


def _amount(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value):
        raise ValueError("INVALID_AMOUNT")
    return Decimal(value)


def compare(expected, browser, *, start, end, count):
    """Require a complete saved reference and a real eligible USDC buy in this window."""
    rows = expected["rows"]
    _require(start < end and len(rows) == count > 0, "INCOMPLETE_REFERENCE")
    reference = {}
    eligible = {}
    pending = 0
    for row in rows:
        sig = row["signature"]
        _require(sig and sig not in reference and start <= row["block_time"] < end
                 and re.fullmatch("[0-9a-f]{64}", row["raw_hash"]), "INVALID_REFERENCE_IDENTITY")
        reference[sig] = row
        verdict = row["verdict"]
        if row["action"] != "BUY":
            _require(verdict == "NOT_A_BUY" and row["action"] in {
                "SELL", "FAILED", "TOKEN_IN", "EMPTY_ATA", "USDC_IN", "USDC_OUT", "SOL_IN", "NO_CHANGE",
            }, "INVALID_NONBUY")
            continue
        _require(row["signer"] is True and row["mint"] and row["role"] == "USDC_payment"
                 and _amount(row["quantity"]) > 0 and _amount(row["paid"]) > 0
                 and _amount(row["paid"]) + _amount(row["other_outflow"]) == _amount(row["wallet_amount"]),
                 "INVALID_BUY_EVIDENCE")
        if verdict == "VERIFIED_MEME":
            _require(type(row["observed_at"]) is int and row["observed_at"] > 0, "CATEGORY_TIME_MISSING")
            eligible[sig] = row
        elif verdict == "PENDING":
            pending += 1
        else:
            _require(verdict == "EXCLUDED", "UNRESOLVED_VERDICT")
    _require(eligible, "POSITIVE_BUY_REQUIRED")

    actual = Counter()
    different = set()
    _require(browser["pages"] > 0 and browser["last_cursor"] is None, "BROWSER_PAGINATION_INCOMPLETE")
    for api, dom in zip(browser["api"], browser["dom"], strict=True):
        _require(dom["shown"] is True and all(dom[k] == api[k] for k in ("signature", "at", "mint", "name")),
                 "API_DOM_MISMATCH")
        sig = dom["signature"]
        if sig not in reference and not start <= dom["at"] < end:
            continue
        actual[sig] += 1
        row = eligible.get(sig)
        if row is None:
            continue
        swap = api["swap_amounts"]
        if (dom["mint"] != row["mint"] or dom["at"] != row["block_time"] or api["slot"] != row["slot"]
                or api["currency"] != "USDC" or swap["currency"] != "USDC"
                or _amount(api["quantity"]) != _amount(row["quantity"])
                or _amount(api["paid"]) != _amount(row["paid"])
                or _amount(swap["dex_amount"]) != _amount(row["paid"])
                or any(_amount(swap[k]) != _amount(row[k]) for k in ("other_outflow", "wallet_amount"))):
            different.add(sig)
    missed = len(eligible.keys() - actual.keys())
    extra = len(actual.keys() - eligible.keys())
    duplicate = sum(n - 1 for n in actual.values())
    return {
        "status": "MISMATCH" if missed or extra or duplicate or different else "MATCHED_SAVED_WINDOW",
        "signatures": count, "buys": sum(x["action"] == "BUY" for x in rows),
        "eligible": len(eligible), "category_pending": pending, "page_rows": sum(actual.values()),
        "missing": missed, "unexpected": extra, "duplicate": duplicate, "different": len(different),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--reference-sha256", required=True)
    parser.add_argument("--browser", type=Path, required=True)
    for key in ("start", "end", "count"):
        parser.add_argument("--" + key, type=int, required=True)
    args = parser.parse_args()
    try:
        with open(args.reference, "rb", opener=open_regular_file) as source:
            raw = source.read()
        _require(hashlib.sha256(raw).hexdigest() == args.reference_sha256, "REFERENCE_CHANGED")
        expected = loads_unique_json(raw)
        with open(args.browser, "rb", opener=open_regular_file) as source:
            result = compare(expected, loads_unique_json(source.read()),
                             start=args.start, end=args.end, count=args.count)
    except (KeyError, TypeError, OSError, ValueError, InvalidOperation, RecursionError):
        parser.exit(2, "Saved window or browser evidence rejected\n")
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "MATCHED_SAVED_WINDOW" else 1


if __name__ == "__main__":
    raise SystemExit(main())
