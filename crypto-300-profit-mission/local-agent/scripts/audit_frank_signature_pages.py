#!/usr/bin/env python3
"""Offline audit of Frank's root-wallet index against separately captured RPC pages.

The covered interval is (initial signature, finalized slot]. No live calls or
writes. An independent fetch is not proof of an independent provider. A receipt
SHA binds the response bytes, not the identity of its publisher. Preserve the
capture digest separately to pin all requests, pagination and boundary inputs.
"""
import argparse
from collections import Counter
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import urlsplit

from mission_agent.frank.rpc import RPC, WALLET
from mission_agent.signals.reconciliation import _base58_size, _object


class Incomplete(ValueError):
    """A stable error code, free of user paths, addresses and signatures."""


def _require(ok, reason):
    if not ok:
        raise Incomplete(reason)


def _uint(value):
    return type(value) is int and value >= 0


def _valid_error(obj, key):
    if key not in obj:
        return False
    value = obj[key]
    return value is None or (isinstance(value, (str, dict)) and bool(value))


def _read(path, hashes, label):
    _require(path.is_file() and not path.is_symlink(), "CAPTURE_FILE_MISSING")
    raw = path.read_bytes()
    hashes[label] = hashlib.sha256(raw).hexdigest()
    obj = _object(raw)
    _require(obj is not None, "CAPTURE_JSON_INVALID")
    return obj


def _rpc(path, hashes, method, params, last_at):
    item = _read(path, hashes, path.name)
    _require(item.get("provider") == urlsplit(RPC).hostname, "UNEXPECTED_PROVIDER")
    at = item.get("at")
    _require(_uint(at) and at >= last_at, "CAPTURE_TIME_INVALID")
    request = _object(item.get("request"))
    expected = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    _require(request == expected and type(request["id"]) is int, "REQUEST_OR_CURSOR_INVALID")
    body = item.get("response")
    _require(isinstance(body, str) and hashlib.sha256(body.encode()).hexdigest() == item.get("sha256"),
             "RESPONSE_SHA256_MISMATCH")
    obj = _object(body)
    _require(obj and obj.get("jsonrpc") == "2.0" and type(obj.get("id")) is int and obj["id"] == 1
             and "result" in obj and "error" not in obj, "RPC_RESPONSE_INVALID")
    return obj["result"], at


def _cursor(doc):
    row = doc.get("cursor")
    _require(isinstance(row, dict) and _base58_size(row.get("signature"), 64)
             and _uint(row.get("slot")) and _uint(row.get("block_time")), "CURSOR_INVALID")
    return row["signature"], row["slot"], row["block_time"]


def _reference(chain, boundary, bootstrap):
    hashes = {}
    initial = _cursor(_read(boundary, hashes, "initial-boundary"))
    boot = _read(bootstrap, hashes, "bootstrap")
    imported = boot.get("imported")
    _require(_uint(imported) and boot.get("integrity") == "ok" and boot.get("mode") == "SHADOW_DELIVERY_DISABLED",
             "BOOTSTRAP_INVALID")
    ceiling, at = _rpc(chain / "slot.json", hashes, "getSlot", [{"commitment": "finalized"}], 1)
    _require(_uint(ceiling) and ceiling >= initial[1], "UPPER_SLOT_INVALID")
    files = set(chain.glob("p*.json"))
    _require(files, "NO_PAGES")
    opts = {"commitment": "finalized", "limit": 1000}
    before_boundary = set()
    expected = {}
    seen = set()
    last = last_time = None
    reached = False
    for n in range(len(files)):
        path = chain / f"p{n:04d}.json"
        _require(path in files, "MISSING_PAGE")
        batch, at = _rpc(path, hashes, "getSignaturesForAddress", [WALLET, opts], at)
        _require(isinstance(batch, list) and 0 < len(batch) <= opts["limit"], "PAGE_LENGTH_INVALID")
        for row in batch:
            _require(isinstance(row, dict) and row.get("confirmationStatus") == "finalized"
                     and _base58_size(row.get("signature"), 64) and _uint(row.get("slot"))
                     and _uint(row.get("transactionIndex")) and _uint(row.get("blockTime"))
                     and _valid_error(row, "err"),
                     "SIGNATURE_ROW_INVALID")
            sig, slot, when = row["signature"], row["slot"], row["blockTime"]
            order = (slot, row["transactionIndex"])
            _require(slot <= ceiling, "ABOVE_FINALIZED_SLOT")
            _require(sig not in seen, "DUPLICATE_SIGNATURE")
            _require(last is None or (last > order and (last[0] != slot or last_time == when)),
                     "NON_DESCENDING_OR_INCONSISTENT_SLOT")
            seen.add(sig)
            last, last_time = order, when
            if sig == initial[0]:
                _require((sig, slot, when) == initial, "INITIAL_BOUNDARY_MISMATCH")
                reached = True
            if reached:
                if slot == initial[1]:
                    before_boundary.add(sig)
            else:
                _require(slot >= initial[1], "INITIAL_SIGNATURE_NOT_FOUND")
                expected[sig] = (slot, when, row["err"] is not None)
        # Neither a short page nor the initial signature alone closes the slot.
        opts["before"] = batch[-1]["signature"]
    _require(reached and last[0] < initial[1], "BOUNDARY_SLOT_NOT_CROSSED")
    _require(imported <= len(expected), "BOOTSTRAP_COUNT_INVALID")
    early = list(reversed(expected))[:imported]
    if imported:
        end = early[-1]
        _require(_cursor(boot) == (end, *expected[end][:2]), "BOOTSTRAP_CURSOR_MISMATCH")
    capture = hashlib.sha256(json.dumps(hashes, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return expected, set(early), before_boundary, {
        "capture_sha256": capture, "pages": len(files), "rpc_rows": len(seen),
        "initial_slot": initial[1], "finalized_slot": ceiling, "reference": len(expected),
        "failed_transactions": sum(r[2] for r in expected.values()), "bootstrap": imported,
    }


def _ledger_ok(row, ref):
    obj = _object(row["body"])
    ev = obj.get("evidence") if obj else None
    return (isinstance(ev, dict) and obj.get("person_id") == "frank"
            and all(data.get(k) == row[k] for data in (obj, ev)
                    for k in ("signature", "wallet", "slot", "block_time"))
            and isinstance(row["raw_hash"], str) and re.fullmatch("[0-9a-f]{64}", row["raw_hash"])
            and row["raw_hash"] == ev.get("raw_transaction_sha256")
            and _valid_error(ev, "tx_err") and (ev["tx_err"] is not None) == ref[2])


def audit(chain, initial_boundary, database, bootstrap, capture_sha256=None):
    expected, early, excluded, summary = _reference(chain, initial_boundary, bootstrap)
    _require(capture_sha256 is None or capture_sha256 == summary["capture_sha256"], "CAPTURE_HASH_MISMATCH")
    differences = []

    def add(kind, sig):
        differences.append({"issue": kind, "signature_sha256": hashlib.sha256(sig.encode()).hexdigest()})

    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        for table, label, required in (("signatures", "ledger", set(expected)),
                                       ("signature_detections", "detections", set(expected) - early)):
            seen = set()
            rows = db.execute(f"SELECT * FROM {table} WHERE wallet=? AND slot BETWEEN ? AND ?",
                              (WALLET, summary["initial_slot"], summary["finalized_slot"]))
            for row in rows:
                sig = row["signature"]
                _require(_base58_size(sig, 64), "LOCAL_SIGNATURE_INVALID")
                if sig in excluded and row["slot"] == summary["initial_slot"]:
                    continue
                _require(sig not in seen, "LOCAL_DUPLICATE_SIGNATURE")
                seen.add(sig)
                if sig not in expected:
                    add(label + "_extra", sig)
                elif row["person_id"] != "frank" or (row["slot"], row["block_time"]) != expected[sig][:2]:
                    add(label + "_metadata", sig)
                elif label == "ledger" and not _ledger_ok(row, expected[sig]):
                    add("ledger_evidence", sig)
                elif label == "detections" and row["state"] != "CLASSIFIED_DURABLE":
                    add("detection_not_durable", sig)
            for sig in sorted(required - seen):
                add(label + "_missing", sig)
            summary[label] = len(seen)
    return {**summary, "status": "DIFFERENCES" if differences else "PASS",
            "counts": dict(Counter(item["issue"] for item in differences)), "differences": differences}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    for flag in ("chain", "initial-boundary", "database", "bootstrap"):
        p.add_argument("--" + flag, required=True, type=Path)
    p.add_argument("--capture-sha256", help="Optional independently retained digest of every input except the ledger")
    args = p.parse_args(argv)
    try:
        result = audit(**vars(args))
    except Incomplete as exc:
        result = {"status": "INCOMPLETE", "reason": str(exc)}
    except (OSError, ValueError, sqlite3.Error, RecursionError):
        result = {"status": "INCOMPLETE", "reason": "AUDIT_INPUT_UNREADABLE"}
    print(json.dumps(result, sort_keys=True))
    return {"PASS": 0, "DIFFERENCES": 1, "INCOMPLETE": 2}[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
