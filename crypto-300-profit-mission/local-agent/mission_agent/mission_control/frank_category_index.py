"""Offline, display-only CoinGecko evidence for previously uncategorized buys.

This file is not an input to scanner qualification or notification eligibility.
Lookup never sends a Mint or triggers network traffic from a Dashboard read.
"""
from collections import defaultdict
from contextlib import closing
from pathlib import Path
import re
import sqlite3

from ..signals.buy_admission import exact_mint
from ..signals.category_evidence import (
    _MAX_MANIFEST_BYTES, _regular_file, merge_category_assets, parse_exact_category,
)
from ..signals.reconciliation import _object

HISTORY_NAME = "frank-category-history.sqlite"
DIRECTORY = "https://api.coingecko.com/api/v3/coins/list?include_platform=true"
BASE = "https://api.coingecko.com/api/v3/coins/"
DETAIL = "?localization=false&tickers=false&market_data=false&community_data=false&developer_data=false&sparkline=false"


def detail_url(coin_id):
    if not isinstance(coin_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,159}", coin_id):
        return None
    return BASE + coin_id + DETAIL


def match_directory(entries, mints):
    """No ticker/name fallback. Ambiguity in either direction disqualifies a join."""
    if not isinstance(entries, list) or not entries:
        raise ValueError("INVALID_COIN_DIRECTORY")
    by_id, by_mint = defaultdict(set), defaultdict(set)
    for row in entries:
        if not isinstance(row, dict) or not isinstance(row.get("platforms"), dict):
            raise ValueError("INVALID_COIN_DIRECTORY_ROW")
        mint, key = row["platforms"].get("solana"), row.get("id")
        if not isinstance(key, str):
            raise ValueError("INVALID_COIN_DIRECTORY_ID")
        if mint:
            if not isinstance(mint, str):
                raise ValueError("INVALID_COIN_DIRECTORY_MINT")
            by_id[key].add(mint)
            by_mint[mint].add(key)
    result = {}
    for mint in mints:
        if exact_mint(mint) and len(by_mint[mint]) == 1:
            key, = by_mint[mint]
            if len(by_id[key]) == 1 and detail_url(key):
                result[mint] = key
    return result


def parse_detail(row, as_of):
    if not isinstance(row, dict) or not (url := detail_url(row.get("id"))):
        return None
    return parse_exact_category(row, as_of, url=url, coin_id=row["id"])


def _read_manifest(path, as_of):
    if path is None:
        return {}
    try:
        with open(path, "rb", opener=_regular_file) as handle:
            raw = handle.read(_MAX_MANIFEST_BYTES + 1)
    except OSError:
        return {}
    doc = _object(raw) if len(raw) <= _MAX_MANIFEST_BYTES else None
    if (not doc or type(doc.get("version")) is not int or doc["version"] != 1
            or doc.get("directory") != DIRECTORY or not isinstance(doc.get("records"), list)):
        return {}
    receipts = {}
    for row in doc["records"]:
        pair = parse_detail(row, as_of)
        if pair:
            mint, asset = pair
            merge_category_assets(receipts, {mint: asset})
    return receipts


def read_index(path, as_of):
    """Overlay only validated history receipts. Never initialize a DB on read."""
    receipts = _read_manifest(path, as_of)
    if path is None or Path(path).name != "frank-buy-category-index.json":
        return receipts
    history = Path(path).with_name(HISTORY_NAME)
    if history.is_symlink() or not history.is_file():
        return receipts
    extra = {}
    try:
        with closing(sqlite3.connect(history.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
            db.execute("PRAGMA query_only=ON")
            for mint, raw in db.execute("SELECT mint,record FROM history_receipts WHERE observed_at<=?", (as_of,)):
                pair = parse_detail(_object(raw), as_of)
                if pair and pair[0] == mint:
                    merge_category_assets(extra, {mint: pair[1]})
    except sqlite3.Error:
        # An absent or uninitialized worker cannot invalidate the original index.
        return receipts
    return merge_category_assets(receipts, extra)
