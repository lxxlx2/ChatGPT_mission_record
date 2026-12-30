"""De-identified WSOL close excerpts from archived route transactions.

The public program IDs, quote mints, raw amounts and instruction positions
survive. Wallets, signatures, private addresses, slots and times are replaced.
ATA, Pump and PumpSwap bindings use the replacement addresses. Logs, unrelated opaque
payloads and UI amounts were removed. @N indexes a per-case address table.
"""
import json
from pathlib import Path


def _expand(value, keys):
    if isinstance(value, dict):
        return {key: _expand(item, keys) for key, item in value.items()}
    if isinstance(value, list):
        return [_expand(item, keys) for item in value]
    if isinstance(value, str) and value.startswith("@"):
        return keys[int(value[1:])]
    return value


def _load(filename):
    path = Path(__file__).with_name("fixtures") / filename
    cases = json.loads(path.read_text(encoding="utf-8"))
    return {
        name: (_expand(row["wallet"], row["keys"]), _expand(row["tx"], row["keys"]))
        for name, row in cases.items()
    }


def load_native_clips():
    return _load("frank_close_native.json")


def load_amm_clips():
    return _load("frank_close_amm.json")


def load_lifetime_clips():
    return _load("frank_close_lifetimes.json")
