#!/usr/bin/env python3
"""Read-only Frank signature delta from two saved finalized RPC captures.

The denominator is (previous frozen slot, current frozen slot]. Crossing the
entire prior head slot is mandatory. Never infer page completeness from local
rows, fetch new data, or promote a matched signature to a buy. Retain the
capture digest separately to detect later alteration of either batch.
"""
import argparse
from collections import Counter
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3

from mission_agent.frank.rpc import WALLET
from mission_agent.signals.reconciliation import _base58_size, _object
from scripts.audit_frank_signature_pages import (
    Incomplete, _ledger_ok, _require, _rpc, _uint, _valid_error,
)


def _capture(root, *, minimum_time=1, limit=None):
    hashes = {}
    ceiling, at = _rpc(root / "slot.json", hashes, "getSlot", [{"commitment": "finalized"}], minimum_time)
    _require(_uint(ceiling) and ceiling < 2**63, "UPPER_SLOT_INVALID")
    pages = set(root.glob("p*.json"))
    _require(pages, "NO_PAGES")
    records = {}
    last = None
    opts = {"commitment": "finalized"}
    for n in range(len(pages)):
        path = root / f"p{n:04d}.json"
        _require(path in pages and path.is_file() and not path.is_symlink(), "MISSING_PAGE")
        # A previous capture may use a different page size. Bind every request
        # to its batch's initial integer size as well as the exact prior tail.
        payload = path.read_bytes()
        request = _object((_object(payload) or {}).get("request")) or {}
        params = request.get("params")
        _require(isinstance(params, list) and len(params) == 2 and isinstance(params[1], dict),
                 "REQUEST_OR_CURSOR_INVALID")
        size = params[1].get("limit")
        _require(_uint(size) and 0 < size <= 1000 and (limit is None or size == limit), "PAGE_LIMIT_INVALID")
        opts["limit"] = limit = size
        batch, at = _rpc(path, hashes, "getSignaturesForAddress", [WALLET, opts], at)
        _require(hashlib.sha256(payload).hexdigest() == hashes[path.name], "CAPTURE_CHANGED")
        _require(isinstance(batch, list) and 0 < len(batch) <= limit, "PAGE_LENGTH_INVALID")
        for item in batch:
            _require(isinstance(item, dict) and item.get("confirmationStatus") == "finalized"
                     and _base58_size(item.get("signature"), 64)
                     and all(_uint(item.get(k)) for k in ("slot", "blockTime", "transactionIndex"))
                     and _valid_error(item, "err"), "SIGNATURE_ROW_INVALID")
            sig = item["signature"]
            slot, index, when = item["slot"], item["transactionIndex"], item["blockTime"]
            _require(sig not in records, "DUPLICATE_SIGNATURE")
            _require(last is None or ((slot, index) < last[:2] and (slot != last[0] or when == last[2])),
                     "NON_DESCENDING_OR_INCONSISTENT_SLOT")
            last = slot, index, when
            records[sig] = (slot, when, item["err"], index)
        opts["before"] = batch[-1]["signature"]
    return ceiling, at, records, hashes


def _reference(previous_chain, chain, limit):
    floor, at, previous, old_hashes = _capture(previous_chain)
    ceiling, _, current, hashes = _capture(chain, minimum_time=at, limit=limit)
    _require(ceiling > floor, "NO_NEW_FINALIZED_WINDOW")
    # A transaction may finalize between getSlot and reading the first page.
    # Validate and retain those rows, but do not move the frozen denominator.
    prior = [(sig, row) for sig, row in previous.items() if row[0] <= floor]
    overlap = [(sig, row) for sig, row in current.items() if row[0] <= floor]
    _require(prior and prior[-1][1][0] < prior[0][1][0], "PREVIOUS_HEAD_INCOMPLETE")
    _require(overlap and overlap[-1][1][0] < prior[0][1][0], "BOUNDARY_SLOT_NOT_CROSSED")
    common = min(len(prior), len(overlap))
    _require(prior[:common] == overlap[:common], "OVERLAP_MISMATCH")
    expected = {sig: row for sig, row in current.items() if floor < row[0] <= ceiling}
    binding = json.dumps([old_hashes, hashes], sort_keys=True, separators=(",", ":")).encode()
    return expected, {
        "start_exclusive": floor, "end_inclusive": ceiling, "pages": len(hashes) - 1,
        "capture_sha256": hashlib.sha256(binding).hexdigest(),
        "rpc_rows": len(current), "overlap_verified": common, "at_or_before_start": len(overlap),
        "above_ceiling": sum(row[0] > ceiling for row in current.values()),
        "reference": len(expected), "failed_transactions": sum(r[2] is not None for r in expected.values()),
    }


def audit(previous_chain, chain, database, limit=None, capture_sha256=None):
    expected, summary = _reference(previous_chain, chain, limit)
    _require(capture_sha256 is None or summary["capture_sha256"] == capture_sha256, "CAPTURE_HASH_MISMATCH")
    differences = []

    def add(issue, sig):
        differences.append({"issue": issue, "signature_sha256": hashlib.sha256(sig.encode()).hexdigest()})

    missing_both = set(expected)
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        for table, label in (("signatures", "ledger"), ("signature_detections", "detections")):
            seen = set()
            rows = db.execute(f"SELECT * FROM {table} WHERE wallet=? AND slot>? AND slot<=?",
                              (WALLET, summary["start_exclusive"], summary["end_inclusive"]))
            for row in rows:
                sig = row["signature"]
                _require(_base58_size(sig, 64), "LOCAL_SIGNATURE_INVALID")
                _require(sig not in seen, "LOCAL_DUPLICATE_SIGNATURE")
                seen.add(sig)
                ref = expected.get(sig)
                if ref is None:
                    add(label + "_extra", sig)
                elif row["person_id"] != "frank" or (row["slot"], row["block_time"]) != ref[:2]:
                    add(label + "_metadata", sig)
                elif label == "ledger":
                    if not _ledger_ok(row, (*ref[:2], ref[2] is not None)) or (
                            _object(row["body"])["evidence"]["tx_err"] != ref[2]):
                        add("ledger_evidence", sig)
                elif row["state"] != "CLASSIFIED_DURABLE":
                    add("detection_not_durable", sig)
            for sig in expected.keys() - seen:
                add(label + "_missing", sig)
            summary[label] = len(seen)
            missing_both.difference_update(seen)
    return {**summary, "status": "DIFFERENCES" if differences else "PASS",
            "missing_both": len(missing_both),
            "distinct_differences": len({d["signature_sha256"] for d in differences}),
            "counts": dict(Counter(d["issue"] for d in differences)),
            "differences": sorted(differences, key=lambda d: (d["issue"], d["signature_sha256"]))}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("previous-chain", "chain", "database"):
        parser.add_argument("--" + arg, type=Path, required=True)
    parser.add_argument("--limit", type=int, help="Require this page size for the current batch")
    parser.add_argument("--capture-sha256", help="Pin both complete captured batches for replay")
    args = parser.parse_args(argv)
    try:
        summary = audit(**vars(args))
    except Incomplete as exc:
        summary = {"status": "INCOMPLETE", "reason": str(exc)}
    except (OSError, ValueError, sqlite3.Error, RecursionError):
        summary = {"status": "INCOMPLETE", "reason": "AUDIT_INPUT_UNREADABLE"}
    print(json.dumps(summary, sort_keys=True))
    return {"PASS": 0, "DIFFERENCES": 1, "INCOMPLETE": 2}[summary["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
