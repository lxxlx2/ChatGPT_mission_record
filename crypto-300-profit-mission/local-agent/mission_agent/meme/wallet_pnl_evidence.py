"""Extract accounting inputs from the existing focused Solana wallet query."""
from .historical_accounts import observe_token_accounts
from .holder_ranks import valid_pubkey
from .pump_direct_history import DIRECT_BUY, DIRECT_SELL
from .pump_mayhem import MAYHEM_BUY, MAYHEM_SELL
from ..market.sol_usd import WSOL
from .wallet_route_history import BOUND_ROUTE


def _raw(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 20 or not value.isascii() or not value.isdecimal():
        return None
    number = int(value)
    return number if number < 2**64 else None


def owned_accounts(result, owner, mint, program, decimals):
    """Validate the whole mint-filtered snapshot before any balance is admitted."""
    context = result.get("context") if isinstance(result, dict) else None
    slot = context.get("slot") if isinstance(context, dict) else None
    rows = result.get("value") if isinstance(result, dict) else None
    if type(slot) is not int or slot <= 0 or not isinstance(rows, list):
        return None
    values = {}
    for row in rows:
        if not isinstance(row, dict):
            return None
        address, account = row.get("pubkey"), row.get("account")
        if not valid_pubkey(address) or address in values or not isinstance(account, dict):
            return None
        data = account.get("data")
        parsed = data.get("parsed") if isinstance(data, dict) else None
        info = parsed.get("info") if isinstance(parsed, dict) else None
        amount = info.get("tokenAmount") if isinstance(info, dict) else None
        if (account.get("owner") != program or account.get("executable") is not False
                or not isinstance(info, dict) or parsed.get("type") != "account"
                or info.get("owner") != owner or info.get("mint") != mint or not isinstance(amount, dict)
                or type(amount.get("decimals")) is not int or amount["decimals"] != decimals):
            return None
        quantity = _raw(amount.get("amount"))
        if quantity is None:
            return None
        values[address] = quantity
    return {"slot": slot, "accounts": values, "raw": sum(values.values())}


def _single_quote(event, trade, mint, side):
    if (trade.get("route_intermediate_evidence_status") != "NO_INTERMEDIATE_TRANSFER_OBSERVED"
            and event.get("history_resolution") not in {"PUMP_V3_BOUND_NATIVE_BUY", "PUMP_V3_BOUND_NATIVE_SELL",
                                                         "METEORA_DBC_BOUND_BUY", DIRECT_BUY, DIRECT_SELL, MAYHEM_BUY, MAYHEM_SELL, BOUND_ROUTE}):
        return None
    legs = trade.get("quote_legs")
    raw, decimals = _raw(trade.get("quote_amount_raw")), trade.get("quote_decimals")
    asset = trade.get("quote_asset")
    quote_mint = WSOL if asset == "SOL" else asset
    if (not valid_pubkey(quote_mint) or quote_mint == mint or not raw
            or type(decimals) is not int or not 0 <= decimals <= 255
            or (quote_mint == WSOL and decimals != 9)
            or legs != [{"asset": asset, "decimals": decimals, "raw_delta": str(-raw if side == "BUY" else raw)}]):
        return None
    return quote_mint, decimals, raw


def _ambiguous_passive_exchange(event, mint, direction):
    evidence = event.get("evidence") or {}
    flags = evidence.get("classification_evidence") or {}
    if not (flags.get("dex_program_interaction") and flags.get("swap_instruction_evidence")):
        return False
    target, quote = ("IN", "OUT") if direction == "BUY" else ("OUT", "IN")
    flows = evidence.get("wallet_token_transfer_flows") or []
    target_groups = {row["outer_index"] for row in flows
                     if row["mint"] == mint and row["direction"] == target and row["scope"] == "inner"}
    if not target_groups:
        return False
    if any(row["mint"] != mint and row["direction"] == quote and row["outer_index"] in target_groups
           for row in flows):
        return True
    native = int(evidence.get("fee_adjusted_SOL_delta_lamports") or 0)
    return native < 0 if direction == "BUY" else native > 0


def wallet_movement(tx, signature, slot, owner, mint, decimals, event, trade, *, flag_ambiguous_passive=True):
    """Track observed movements while keeping exchange and payment evidence separate."""
    observations = observe_token_accounts(tx, signature, mint, owner, decimals, expected_slot=slot)
    balances = {}
    for row in observations:
        account = row["account"]
        pair = balances.setdefault(account, {"account": account, "pre_raw": 0, "post_raw": 0})
        pair[row["balance_phase"] + "_raw"] = int(row["raw"])
    if not balances:
        return None
    delta = sum(row["post_raw"] - row["pre_raw"] for row in balances.values())
    debit = trade.get("post_trade_outflow_raw", 0) if event.get("history_resolution") == BOUND_ROUTE else 0
    direction = "BUY" if delta > 0 else "SELL" if delta < 0 else None
    side = direction if (direction and event.get("classification") == "ACTIVE_TRADE"
                         and trade.get("mint") == mint and trade.get("direction") == direction
                         and trade.get("token_decimals") == decimals
                         and _raw(trade.get("token_amount_raw")) == abs(delta + debit)) else None
    unresolved = (direction and not side and
                  (event.get("classification") != "PASSIVE_TRANSFER" or
                   (flag_ambiguous_passive and _ambiguous_passive_exchange(event, mint, direction))))
    when = tx.get("blockTime")
    return {
        "signature": signature, "slot": tx["slot"], "block_time": when if type(when) is int and when > 0 else None,
        "balances": list(balances.values()), "side": side,
        **({"post_trade_outflow_raw": debit} if debit and side else {}),
        "quote": _single_quote(event, trade, mint, side) if side else None,
        "unresolved": bool(unresolved),
    }
