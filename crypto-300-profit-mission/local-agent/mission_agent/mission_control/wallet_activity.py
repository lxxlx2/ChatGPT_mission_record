"""Frank D1 exact-wallet indexed activity projection, extracted from PR #111.

Read-only local SQLite only; one evidence projection, not a source of trade
decisions, current holdings, PnL, portfolio completeness or live signal.
Legacy full responses are retained; paging reuses this same projection.
"""
from __future__ import annotations
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import quote
import json
import re
import sqlite3

from ..hashing import digest

CLASSES = {"ACTIVE_TRADE", "PASSIVE_TRANSFER", "FAILED_TX", "ATA_CREATE",
           "UNKNOWN_NEEDS_REVIEW"}
SIDES = {"BUY", "ADD", "REENTRY", "SELL", "EXIT", "SELL_POSITION_UNRESOLVED"}
B58 = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,100}$")
MINT = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")

def safe_id(v, pattern=B58):
    return v if isinstance(v, str) and pattern.fullmatch(v) else None

def fixed_class(v):
    return v if isinstance(v, str) and v in CLASSES else "OTHER_OR_UNKNOWN"

def bound_evidence(row, evidence, wallet, signature, slot, raw_hash, version):
    if not evidence:
        return {}, "MISSING", None
    if not isinstance(evidence, dict):
        return {}, "INVALID", None
    identity = {
        "wallet": wallet, "signature": signature, "slot": slot,
        "raw_transaction_sha256": raw_hash,
    }
    if (version is None or any(value is None or evidence.get(key) != value for key, value in identity.items())
            or type(evidence.get("slot")) is not int
            or parser_version(evidence.get("parser_version")) != version):
        return {}, "BINDING_MISMATCH", None
    if row.get("at") is not None and evidence.get("block_time") != row["at"]:
        return {}, "BINDING_MISMATCH", None
    evidence_hash = safe_id(evidence.get("evidence_sha256"), re.compile(r"[0-9a-f]{64}"))
    try:
        matches = evidence_hash is not None and digest({
            key: value for key, value in evidence.items() if key != "evidence_sha256"
        }) == evidence_hash
    except (ValueError, TypeError, UnicodeError, RecursionError):
        matches = False
    return (evidence, "BOUND", evidence_hash) if matches else ({}, "INVALID", None)


def parser_version(value):
    return safe_id(str(value), re.compile(r"[A-Za-z0-9_.:-]{1,128}")) if type(value) in (int, str) else None


def _transfer_direction(row, evidence):
    """Only display a direction supported by the original indexed evidence."""
    bound, _, _ = bound_evidence(row, evidence, row["wallet"], row["sig"], row["slot"],
                                 row["raw_sha256"], row["parser_version"])
    if "tx_err" not in bound or bound["tx_err"] is not None:
        return None
    kind = bound.get("mechanical_classification")
    if kind not in ("TRANSFER_OUT_LIKE", "TRANSFER_IN_LIKE", "PASSIVE_RECEIPT_LIKE"):
        return None
    # Legacy parsers can label self transfers as OUT when all mint nets
    # are zero. v7 lacks gross instructions, so use its signed wallet deltas.
    balances = bound.get("token_balance_deltas")
    if not isinstance(balances, list):
        return None
    net = Counter()
    for item in balances:
        if not isinstance(item, dict):
            return None
        if item.get("wallet_owned") is False and item.get("owner") != row["wallet"]:
            continue
        mint, delta = safe_id(item.get("mint"), MINT), item.get("delta")
        if (item.get("wallet_owned") is not True or item.get("owner") != row["wallet"]
                or not mint or not isinstance(delta, str) or not re.fullmatch(r"-?[0-9]{1,20}", delta)):
            return None
        net[mint] += int(delta)
    directions = {"OUT" if n < 0 else "IN" for n in net.values() if n}
    if bound.get("native_incoming_transfer_evidence"):
        directions.add("IN")
    replay = bound.get("outflow_replay")
    if isinstance(replay, dict) and replay.get("basis") == "SOL":
        directions.add("OUT")
    expected = "OUT" if kind == "TRANSFER_OUT_LIKE" else "IN"
    return expected if directions == {expected} else None


def connect(path):
    p = Path(path)
    if p.is_symlink() or not p.is_file():
        raise ValueError("EXISTING_SOURCE_REQUIRED")
    db = sqlite3.connect("file:" + quote(str(p.resolve()), safe="/") + "?mode=ro",
                         uri=True, timeout=2, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA query_only=ON")
    return db

def activity(path, as_of, days=1, max_rows=None, *, _row_ids=None, _connection=None):
    if type(as_of) is not int or not 1_600_000_000 < as_of < 4_000_000_000:
        raise ValueError("INVALID_TIMESTAMP")
    if days != "all" and (type(days) is not int or days not in (1, 7, 30)):
        raise ValueError("INVALID_ACTIVITY_RANGE")
    if max_rows is not None and (type(max_rows) is not int or max_rows < 1):
        raise ValueError("INVALID_ACTIVITY_ROW_GUARD")
    after = None if days == "all" else as_of - 86400 * days
    db = _connection if _connection is not None else connect(path)
    try:
        if not db.in_transaction:
            db.execute("BEGIN")
        names = {x[0] for x in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"signatures", "trades"}.issubset(names):
            raise ValueError("SOURCE_TABLES_MISSING")
        window = "(s.block_time<=? OR s.block_time IS NULL)" if after is None else "s.block_time BETWEEN ? AND ?"
        params = ["frank", as_of] if after is None else ["frank", after, as_of]
        where = "s.person_id=? AND " + window
        if _row_ids is not None:
            if not isinstance(_row_ids, list) or any(type(x) is not int or x < 1 for x in _row_ids):
                raise ValueError("INVALID_ACTIVITY_ROW_IDS")
            # IDs originate from the read-only page query. Validated integers
            # avoid depending on a platform-specific SQLite variable limit.
            where += " AND s.rowid IN (" + ",".join(map(str, _row_ids)) + ")"
        query = "SELECT s.rowid AS index_rowid,s.* FROM signatures s WHERE " + where + " ORDER BY s.block_time DESC,s.signature"
        if max_rows is not None:
            query += " LIMIT ?"
            params.append(max_rows+1)
        sigs = db.execute(query, params).fetchall()
        if max_rows is not None and len(sigs) > max_rows:
            raise ValueError("INDEX_WINDOW_TOO_LARGE_NOT_TRUNCATED")
        have_trade_body = any(row[1] == "body" for row in db.execute("PRAGMA table_info(trades)"))
        leg = "CASE WHEN json_valid(t.body) THEN json_extract(t.body,'$.leg_index') END" if have_trade_body else "NULL"
        trades = db.execute(
            f"SELECT t.wallet,t.signature,t.mint,t.side,{leg} AS leg_index FROM trades t "
            "JOIN signatures s ON t.wallet=s.wallet AND t.signature=s.signature "
            "WHERE " + where + " ORDER BY t.rowid",
            params[:-1] if max_rows is not None else params).fetchall()
        tmap, seen_trades = defaultdict(list), set()
        for t in trades:
            ordinal = t["leg_index"]
            ordinal = ordinal if type(ordinal) is int and ordinal >= 0 else None
            key = (t["wallet"], t["signature"], t["mint"], t["side"], ordinal)
            if key in seen_trades:
                continue
            seen_trades.add(key)
            trade = {"side": t["side"] if t["side"] in SIDES else "OTHER_SIDE",
                     "mint": safe_id(t["mint"], MINT)}
            if ordinal is not None:
                trade["leg_index"] = ordinal
            tmap[(t["wallet"], t["signature"])].append(trade)
        seen, rows = set(), []
        for s in sigs:
            key = (s["wallet"], s["signature"])
            if key in seen:
                raise ValueError("DUPLICATED_SIGNATURE")
            seen.add(key)
            try:
                body = json.loads(s["body"] or "{}")
                if not isinstance(body, dict):
                    body = {}
            except (TypeError, ValueError):
                body = {}
            cls = fixed_class(body.get("classification"))
            matched = tmap.get(key, [])
            status = ("CLASS_TRADE_MISMATCH" if matched and cls != "ACTIVE_TRADE"
                      else "ACTIVE_WITHOUT_TRADE_LEG" if not matched and cls == "ACTIVE_TRADE"
                      else "UNRESOLVED" if cls == "UNKNOWN_NEEDS_REVIEW"
                      else "MATCHED_OR_NOT_APPLICABLE")
            evidence = body.get("evidence") if isinstance(body.get("evidence"), dict) else {}
            deltas = evidence.get("token_balance_deltas")
            deltas = deltas if isinstance(deltas, list) else []
            mints = {x["mint"] for x in matched if x.get("mint")}
            mints.update(x["mint"] for x in deltas if isinstance(x, dict)
                         and x.get("wallet_owned") is True and x.get("owner") == s["wallet"]
                         and safe_id(x.get("mint"), MINT))
            raw_hash = s["raw_hash"] if "raw_hash" in s.keys() else None
            slot = s["slot"] if "slot" in s.keys() else body.get("slot")
            version = parser_version(evidence.get("parser_version"))
            indexed = s["seen_at"] if "seen_at" in s.keys() else None
            if not isinstance(indexed, str) or not re.fullmatch(r"[0-9TZ:+. -]{1,64}", indexed):
                indexed = None
            rows.append({"sig": safe_id(s["signature"]), "at": s["block_time"],
                         "class": cls, "trades": matched, "status": status,
                         "trade_match_status": ("MATCHED" if matched and cls == "ACTIVE_TRADE"
                                                else "NOT_APPLICABLE" if status == "MATCHED_OR_NOT_APPLICABLE" else status),
                         "wallet": safe_id(s["wallet"], MINT), "index_rowid": s["index_rowid"],
                         "slot": slot if type(slot) is int and slot >= 0 else None,
                         "first_indexed_at": indexed, "parser_version": version,
                         "raw_sha256": raw_hash if isinstance(raw_hash, str) and re.fullmatch(r"[0-9a-f]{64}", raw_hash) else None,
                         "wallet_mints": sorted(mints)})
            if cls == "PASSIVE_TRANSFER":
                rows[-1]["transfer_direction"] = _transfer_direction(rows[-1], evidence) if not matched else None
        return {"as_of": as_of, "days": days, "rows": rows,
                "signatures": len(rows), "trade_legs": sum(len(x["trades"]) for x in rows),
                "categories": dict(sorted(Counter(x["class"] for x in rows).items())),
                "flags": dict(sorted(Counter(x["status"] for x in rows).items())),
                "full_chain_verified": False, "current_balance_verified": False}
    finally:
        if _connection is None:
            db.close()

