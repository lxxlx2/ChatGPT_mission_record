"""Bound intermediate balances from previously captured owner responses."""
from hashlib import sha256

from ..meme.holder_ranks import valid_pubkey
from ..signals.runtime_io import parse_unique_json
from .ata_backfill import PROGRAMS
from .wallet_facts import _integer, _raw


def owner_points(raw, *, wallet, program_id, slot, sha256_hex):
    """Return account-specific observations. An omitted address supplies no balance."""
    if (not isinstance(raw, bytes) or sha256(raw).hexdigest() != sha256_hex
            or program_id not in PROGRAMS or not valid_pubkey(wallet)
            or _integer(slot, low=1) is None):
        raise ValueError("OWNER_RECEIPT_IDENTITY_MISMATCH")
    payload = parse_unique_json(raw, reject_nonfinite=True)
    points = {}
    try:
        result = payload["result"]
        if ("error" in payload or payload["jsonrpc"] != "2.0"
                or result.get("pageKey") or _integer(result["context"]["slot"]) != slot or not isinstance(result["value"], list)):
            raise ValueError("OWNER_RECEIPT_CONTEXT_MISMATCH")
        seen = set()
        for item in result["value"]:
            address = item["pubkey"]
            account = item["account"]
            parsed = account["data"]["parsed"]
            info = parsed["info"]
            mint, units = info["mint"], info["tokenAmount"]
            if (not valid_pubkey(address) or address in seen or not valid_pubkey(mint)
                    or account["owner"] != program_id or account["executable"] is not False
                    or parsed["type"] != "account" or info["owner"] != wallet
                    or _integer(units["decimals"], high=255) is None
                    or not isinstance(units["amount"], str) or _raw(units["amount"]) is None):
                raise ValueError("INVALID_OWNER_ACCOUNT_BALANCE")
            seen.add(address)
            points[wallet, address, mint, program_id] = {
                "slot": slot, "decimals": units["decimals"], "raw": units["amount"], "sha256": sha256_hex}
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("INVALID_OWNER_RECEIPT") from exc
    return points


def gap_details(left, right, points, *, include_flat=False):
    if (left is None or right is None or left["post"] is None or right["pre"] is None
            or left["decimals"] != right["decimals"]
            or left["closes"] and not left["closes"][-1]["reinitialized_after_close"]):
        return None
    interior = [p.copy() for slot, p in sorted(points.items())
                if left["slot"] < slot < right["slot"] and p["decimals"] == left["decimals"]]
    path = [{"slot": left["slot"], "raw": left["post"]}, *interior,
            {"slot": right["slot"], "raw": right["pre"]}]
    spans = [{"from_slot": a["slot"], "to_slot": b["slot"], "from_raw": a["raw"], "to_raw": b["raw"],
              "change_raw": str(int(b["raw"]) - int(a["raw"]))}
             for a, b in zip(path, path[1:]) if a["raw"] != b["raw"]]
    if not spans and not include_flat:
        return None
    # A change between two observations is neither a transfer instruction
    # nor a priced lot. Rebuild from the original sequence on every replay.
    order = {}
    if left["slot"] == right["slot"]:
        order = {"left_index": left["transaction_index"], "right_index": right["transaction_index"]}
    return {**order, "left": left["signature"], "right": right["signature"], "left_slot": left["slot"],
            "right_slot": right["slot"], "post_raw": left["post"], "next_pre_raw": right["pre"],
            "left_sha256": left["sha256"], "right_sha256": right["sha256"],
            "unobserved_change_raw": str(int(right["pre"]) - int(left["post"])),
            "decimals": left["decimals"], "checkpoints": interior, "intervals": spans,
            "status": "UNATTRIBUTED_BALANCE_CHANGE" if spans else "CHECK_SIGNATURES", "transaction_signature": None,
            "classification": None, "cost_raw": None}
