"""Offline Kamino lending markets. Only derived PDAs can identify vaults.

For a reviewed update, project sorted unique lendingMarket keys from the
archived response, record its byte digest and UTC file timestamp, then pin
the complete JSON below. The timestamp is local, not a provider update time.
"""

import hashlib
import logging
import re
from datetime import datetime
from pathlib import Path

from ..signals.runtime_io import parse_unique_json, read_regular_file_bytes
from .holder_ranks import valid_pubkey

SNAPSHOT = Path(__file__).with_suffix(".json")
SNAPSHOT_SHA256 = "e7e1c91468a7f163411fcd12a98de458172f6704bef557b9ab299cb392041343"


def _read_markets(path, expected_sha256):
    raw = read_regular_file_bytes(path, max_bytes=64 * 1024)
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError("KAMINO_SNAPSHOT_DIGEST")
    data = parse_unique_json(raw, reject_nonfinite=True)
    markets = data.get("markets")
    if (data.get("schema") != "kamino-lending-markets-v1"
            or data.get("network") != "mainnet-beta"
            or data.get("source") != "https://api.kamino.finance/v2/kamino-market"
            or not isinstance(data.get("response_sha256"), str)
            or not re.fullmatch("[0-9a-f]{64}", data["response_sha256"])
            or not isinstance(data.get("archived_at_utc"), str)
            or not isinstance(markets, list) or not markets
            or type(data.get("market_count")) is not int or data["market_count"] != len(markets)
            or not all(valid_pubkey(key) and key != "1" * 32 for key in markets)
            or markets != sorted(set(markets))):
        raise ValueError("KAMINO_SNAPSHOT_INVALID")
    datetime.strptime(data["archived_at_utc"], "%Y-%m-%dT%H:%M:%SZ")
    return tuple(markets)


def load_markets():
    try:
        return _read_markets(SNAPSHOT, SNAPSHOT_SHA256)
    except (OSError, ValueError) as exc:
        # One unavailable optional source must not hide unrelated balances.
        logging.getLogger(__name__).warning("Kamino snapshot unavailable (%s)", type(exc).__name__)
        return ()


LENDING_MARKETS = load_markets()
