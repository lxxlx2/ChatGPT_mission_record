"""Project a finalized original at the token account, without synthesizing an owner key.

This is balance evidence only. A recovered SPL transfer does not establish a
trade, a purchase price, entitlement to a notification, or prior ownership.
"""
import json

from ..frank.parser import ParsedTransaction, spl_amount
from ..meme.historical_accounts import _bind_seeded
from ..meme.holder_ranks import PROGRAMS, TOKEN_2022_PROGRAM, valid_pubkey
from ..meme.token_closures import _token_actions
from .archived_wallet_facts import _signature
from .wallet_facts import _integer


def _require(test, reason):
    if not test:
        raise ValueError(reason)


def _amount(info, decimals):
    _require(_integer(info["decimals"], high=255) == decimals, "TRANSFER_PRECISION_MISMATCH")
    return spl_amount(info["amount"])


def _direction(original, target, decimals, delta):
    """Label only one-directional SPL legs that explain the entire observed change."""
    account, meta, names = target["account"], original.meta, original.names
    if not delta or not isinstance(meta.get("innerInstructions"), list):
        return None
    total = 0
    for _, program, parsed, _ in _token_actions(original):
        if program != target["program_id"]:
            continue
        if not isinstance(parsed, dict):
            return None
        kind, info = parsed.get("type"), parsed.get("info")
        if not isinstance(info, dict) or account == info.get("account"):
            return None
        if account not in (info.get("source"), info.get("destination")):
            continue
        src, dst = info["source"], info["destination"]
        if (src == dst or src not in names or dst not in names or program not in names
                or (dst == account) != (delta > 0)):
            return None
        if kind == "transfer":
            quantity = spl_amount(info["amount"])
        elif kind in ("transferChecked", "transferCheckedWithFee"):
            if info["mint"] != target["mint"] or info["mint"] not in names:
                return None
            quantity = _amount(info["tokenAmount"], decimals)
            if kind == "transferCheckedWithFee":
                fee = _amount(info["feeAmount"], decimals)
                if program != TOKEN_2022_PROGRAM or fee > quantity:
                    return None
                if dst == account:
                    quantity -= fee
        else:
            return None
        total += quantity
    if total == abs(delta):
        return "TRANSFER_IN" if delta > 0 else "TRANSFER_OUT"
    return None


def _observe(original, ref, target):
    tx = original.raw
    sig, slot, at = ref["signature"], ref["slot"], ref["blockTime"]
    owner, account, mint, program = (target[k] for k in ("wallet", "account", "mint", "program_id"))
    decimals = target.get("decimals")
    _require(all(map(valid_pubkey, (owner, account, mint))) and program in PROGRAMS
             and (decimals is None or _integer(decimals, high=255) is not None), "INVALID_RECOVERY_TARGET")
    body, meta = tx["transaction"], tx["meta"]
    _require(_signature(sig) and isinstance(body["signatures"], list) and body["signatures"][:1] == [sig],
             "RECOVERY_SIGNATURE_MISMATCH")
    _require(_integer(slot, low=1) is not None and _integer(tx["slot"]) == slot
             and (at is None or _integer(at, low=1) is not None)
             and (tx.get("blockTime") is None or _integer(tx["blockTime"], low=1) is not None)
             and tx.get("blockTime") == at, "RECOVERY_CONTEXT_MISMATCH")
    err = ref["err"]
    _require((err is None or (isinstance(err, (str, dict)) and err))
             and json.dumps(meta["err"], sort_keys=True, allow_nan=False)
             == json.dumps(err, sort_keys=True, allow_nan=False), "RECOVERY_STATUS_MISMATCH")

    keys = original.message["accountKeys"]
    _require(isinstance(keys, list) and 0 < len(keys) <= 256, "RECOVERY_KEYS_UNVERIFIED")
    _require(all(isinstance(item, dict) and "pubkey" in item for item in original.keys),
             "RECOVERY_KEYS_UNVERIFIED")
    names = original.names
    _require(all(map(valid_pubkey, names)) and len(names) == len(set(names)) and account in names,
             "RECOVERY_KEYS_UNVERIFIED")
    index = names.index(account)
    result = dict(signature=sig, slot=slot, account_index=index, status="PARTIAL", pre=None, post=None,
                  decimals=decimals, change_raw=None, classification=None, cost_raw=None, closed=None)
    # Failed signatures can have no token balance rows. The instruction list
    # contains attempted transfers, none of which change this SPL balance.
    for phase in ("pre", "post"):
        rows = meta.get(phase + "TokenBalances")
        if err is not None and rows is None:
            continue
        _require(isinstance(rows, list), "RECOVERY_BALANCES_UNAVAILABLE")
        for row in original.snapshots.get(index, {}).get(phase, ()):
            _require(result[phase] is None and (row["owner"], row["mint"], row["programId"]) == (owner, mint, program),
                     "RECOVERY_BALANCE_IDENTITY_MISMATCH")
            amount = row["uiTokenAmount"]
            if decimals is None:
                decimals = _integer(amount["decimals"], high=255)
                _require(decimals is not None, "INVALID_RECOVERY_DECIMALS")
            _amount(amount, decimals)
            result[phase] = amount["amount"]
    if err is not None:
        if result["pre"] is not None and result["post"] is not None:
            _require(result["pre"] == result["post"], "FAILED_BALANCE_CONFLICT")
        return {**result, "status":"FAILED", "closed":False, "decimals":decimals}
    if result["pre"] is result["post"] is None:
        return result
    # Bind only the requested index. Do not import the seed helper's possible
    # zero opening balance for a newly created account into an observed side.
    proof = _bind_seeded(original, sig, slot, owner, mint, program, account, decimals)
    result["decimals"] = decimals
    if proof["closed_at_transaction_end"]:
        result.update(status="VERIFIED", closed=True)
    if result["post"] is not None:
        result["closed"] = False
    if result["pre"] is None or result["post"] is None:
        return result
    delta = int(result["post"]) - int(result["pre"])
    _require(not delta or keys[index].get("writable") is not False, "READONLY_BALANCE_CHANGED")
    result.update(status="VERIFIED", change_raw=str(delta))
    try:
        result["classification"] = _direction(original, target, decimals, delta)
    except (KeyError, AttributeError, IndexError, TypeError, ValueError):
        # An unsupported instruction cannot revoke two independently bound balances.
        pass
    return result


def observe(tx, ref, target):
    """Match one getTransaction body to its finalized signature and exact account."""
    try:
        original = tx if isinstance(tx, ParsedTransaction) else ParsedTransaction(tx)
        return _observe(original, ref, target)
    except (KeyError, AttributeError, IndexError, TypeError, RecursionError) as exc:
        raise ValueError("INVALID_RECOVERED_TRANSACTION") from exc
