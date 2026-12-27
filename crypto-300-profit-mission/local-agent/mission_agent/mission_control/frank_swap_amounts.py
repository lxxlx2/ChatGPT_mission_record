"""Separate one signed swap's quote leg from independent wallet transfers.

This projection is read-only. It never supplies a scanner admission, a fee
attribution or a conversion to USD. All arithmetic uses raw integer units.
"""
import hashlib
import json
import re
from collections import Counter

from ..frank.parser import DEX_PROGRAMS, WSOL
from ..meme.fomo_crosschain import SOL_ROUTERS
from ..meme.historical_accounts import ASSOCIATED_TOKEN_PROGRAM, canonical_token_account
from ..meme.holder_ranks import LEGACY_TOKEN_PROGRAM, PROGRAMS, TOKEN_2022_PROGRAM, valid_pubkey
from ..signals.buy_admission import EXCLUDED_MINTS, _units, signed_swap_evidence
from ..signals.policy import USDC
from ..signals.route_buy import QUOTE_UNITS, SYSTEM


def _flow_groups(event, mint):
    """Group parsed wallet movements by the instruction that owns each CPI."""
    evidence = event.get("evidence") if isinstance(event, dict) else None
    flows = evidence.get("wallet_token_transfer_flows") if isinstance(evidence, dict) else None
    groups = set()
    for flow in flows if isinstance(flows, list) else ():
        if not isinstance(flow, dict) or flow.get("mint") != mint:
            continue
        index = flow.get("outer_index")
        groups.add(index if flow.get("scope") == "inner" and type(index) is int and index >= 0 else None)
    return groups


def _external_quote(event, mint):
    """An inner transfer under a separate program is not part of the swap."""
    quote = _flow_groups(event, mint)
    trade = event.get("trade") if isinstance(event, dict) else None
    target = _flow_groups(event, trade.get("mint")) if isinstance(trade, dict) else set()
    return None in quote or len(quote) > 1 or bool(quote and target and quote != target)


def has_external_usdc_transfer(event):
    return _external_quote(event, USDC)


def has_external_quote_transfer(event):
    trade = event.get("trade") if isinstance(event, dict) else None
    asset = trade.get("quote_asset") if isinstance(trade, dict) else None
    mint = WSOL if asset == "SOL" else asset
    return isinstance(mint, str) and mint in QUOTE_UNITS and _external_quote(event, mint)


def has_external_target_transfer(event, mint):
    groups = _flow_groups(event, mint)
    return None in groups or len(groups) > 1


def _require(ok):
    if not ok:
        raise ValueError("INCOMPLETE_SWAP_EVIDENCE")


def _raw(value):
    _require(isinstance(value, str) and re.fullmatch(r"0|[1-9][0-9]{0,19}", value))
    result = int(value)
    _require(result < 2**64)
    return result


def _balances(rows, names):
    balances = {}
    for row in rows:
        index = row["accountIndex"]
        _require(type(index) is int and 0 <= index < len(names))
        account, mint, owner = names[index], row["mint"], row["owner"]
        program, units = row["programId"], row["uiTokenAmount"]
        decimals = units["decimals"]
        _require(account not in balances and valid_pubkey(owner) and valid_pubkey(mint)
                 and program in PROGRAMS and type(decimals) is int and 0 <= decimals <= 255)
        if mint in QUOTE_UNITS:
            _require((program, decimals) == (LEGACY_TOKEN_PROGRAM, QUOTE_UNITS[mint][1]))
        balances[account] = ((mint, owner, program, decimals), _raw(units["amount"]))
    return balances


_JUPITER = "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4"


def _check_setup(ix, swap, keys, before, after, wallet):
    """Accept only an inert Jupiter account preamble for an existing account."""
    payer, addr, owner, asset, ata, system, token, end = ix["accounts"]
    _require(ix["programId"] == swap["programId"] == _JUPITER and ix.get("data") == "ExB52vNjYms"
             and "parsed" not in ix and payer == end == keys[0]["pubkey"] and keys[0]["signer"] is True
             and (owner, ata, system) == (wallet, ASSOCIATED_TOKEN_PROGRAM, SYSTEM)
             and addr in swap["accounts"] and set(ix["accounts"]) <= {k["pubkey"] for k in keys}
             and addr == canonical_token_account(owner, asset, token)
             and before[addr][0][:3] == after[addr][0][:3] == (asset, wallet, token))


def _instructions(outer, inner, keys, before, after, wallet):
    groups = {}
    for group in inner:
        index = group["index"]
        _require(type(index) is int and 0 <= index < len(outer) and index not in groups)
        groups[index] = group["instructions"]
    # Routers can make several pool calls for one fill. All pool instructions
    # must be nested under the same recognized swap or routing instruction.
    indices = [i for i, ix in enumerate(outer) if ix["programId"] in DEX_PROGRAMS
               or any(row["programId"] in DEX_PROGRAMS for row in groups.get(i, ()))]
    _require(indices)
    index = indices[-1]
    for setup in indices[:-1]:
        _require(not groups.get(setup))
        _check_setup(outer[setup], outer[index], keys, before, after, wallet)
    _require(outer[index]["programId"] in DEX_PROGRAMS | SOL_ROUTERS)
    sequence = []
    for i, ix in enumerate(outer):
        sequence.append((i, False, ix))
        sequence.extend((i, True, child) for child in groups.get(i, ()))
    return index, sequence


def quote_movements(inflow, outflow, decimals):
    """Expose both directions only for a two-way settlement, in original units."""
    if not inflow or not outflow:
        return {}
    amounts = {"route_inflow": _units(str(inflow), decimals),
               "route_outflow": _units(str(outflow), decimals)}
    _require(all(amounts.values()))
    return amounts


def _check_net_hop(account, transfers, before, after, wallet):
    """A checked Token-2022 pass-through may credit less than the instruction.

    Require two independent, exactly reconciled receiver balances consistent
    with the same integral basis-point rate. Never adjust the target or quote.
    """
    (src, via, sent), (debit, dst, spent) = transfers
    _require(via == debit == account and len({src, via, dst}) == 3
             and all(key in before and key in after for key in (src, via, dst)))
    _require(before[src][0][1] != wallet and before[dst][0][1] != wallet
             and before[src][1] - after[src][1] == sent and before[via][1] == after[via][1])
    received = after[dst][1] - before[dst][1]
    _require(0 < received < spent < sent)
    # Each receiver loses ceil(amount * bps / 10000) raw units. Intersect
    # the two integer ranges, rejecting ambiguous or conflicting evidence.
    low, high = 1, 9999
    for amount, net in ((sent, spent), (spent, received)):
        difference = amount - net
        low = max(low, (difference - 1) * 10000 // amount + 1)
        high = min(high, difference * 10000 // amount)
    _require(low == high)


def _check_router_wrap(account, sequence, route, route_accounts, wallet, before, after, meta, names):
    """Prove a third-party native pass-through without pricing it as wallet SOL."""
    (asset, owner, program, decimals), tokens = before[account]
    _require((asset, program, decimals) == (WSOL, LEGACY_TOKEN_PROGRAM, 9)
             and owner != wallet and {owner, account} <= route_accounts and before[account] == after[account])
    index = names.index(account)
    reserve = meta["preBalances"][index]
    _require(type(reserve) is int and reserve > tokens and reserve == meta["postBalances"][index])
    moves = []
    for i, inner, ix in sequence:
        info = ix.get("parsed", {}).get("info", {})
        if isinstance(info, dict) and account in (info.get("source"), info.get("destination"), info.get("account")):
            _require(i == route and inner)
            moves.append((ix["programId"], ix["parsed"]["type"], info))
    (system, transfer, funding), (token, sync, wrapped), (spl, kind, debit) = moves
    paid = funding["lamports"]
    _require((system, transfer, token, sync) == (SYSTEM, "transfer", program, "syncNative")
             and type(paid) is int and paid > 0 and funding["destination"] == wrapped["account"] == account
             and funding["source"] in route_accounts and funding["source"] not in (account, wallet)
             and spl == program and kind in ("transfer", "transferChecked")
             and debit["source"] == account and debit["destination"] in route_accounts
             and debit["authority"] == owner and before[debit["destination"]][0][1] != wallet
             and _raw((debit["tokenAmount"] if kind == "transferChecked" else debit)["amount"]) == paid)


def _split(tx, trade, mint, wallet, direction):
    quote = WSOL if trade["quote_asset"] == "SOL" else trade["quote_asset"]
    symbol, dp = QUOTE_UNITS[quote]
    _require(trade["quote_decimals"] == dp)
    meta, message = tx["meta"], tx["transaction"]["message"]
    keys = message["accountKeys"]
    names = [key["pubkey"] for key in keys]
    _require(meta["err"] is None and len(set(names)) == len(names) and keys[names.index(wallet)]["signer"] is True)
    before = _balances(meta["preTokenBalances"], names)
    after = _balances(meta["postTokenBalances"], names)
    accounts = {a: entry[0] for a, entry in before.items()}
    for a, (identity, _) in after.items():
        _require(accounts.setdefault(a, identity) == identity)

    outer = message["instructions"]
    route, sequence = _instructions(outer, meta["innerInstructions"], keys, before, after, wallet)
    route_accounts = set(outer[route]["accounts"])
    _require(wallet in route_accounts and route_accounts <= set(names))
    # A created and closed WSOL account can be absent from both state vectors.
    # Require explicit initialization, wallet ownership, closure, and zero net.
    opened, closed = set(), set()
    changes = Counter()
    hops = {}
    quote_in = quote_out = target = other = target_outflow = 0
    side = 1 if direction == "BUY" else -1
    for i, inner, ix in sequence:
        program = ix["programId"]
        if program not in PROGRAMS:
            continue
        kind = ix["parsed"]["type"]
        if kind in ("getAccountDataSize", "initializeImmutableOwner"):
            continue
        info = ix["parsed"]["info"]
        if kind in ("initializeAccount", "initializeAccount2", "initializeAccount3"):
            account = info["account"]
            _require(account not in opened and account not in before and account in names)
            opened.add(account)
            if account not in after:
                _require(info["mint"] == WSOL and info["owner"] == wallet and program == LEGACY_TOKEN_PROGRAM)
                accounts[account] = (WSOL, wallet, program, 9)
            _require(accounts[account][:3] == (info["mint"], info["owner"], program))
            continue
        if kind == "syncNative":
            _require(program == LEGACY_TOKEN_PROGRAM and WSOL not in (quote, mint))
            _check_router_wrap(info["account"], sequence, route, route_accounts, wallet, before, after, meta, names)
            continue
        if kind == "closeAccount":
            account = info["account"]
            _require(account in opened and account not in after and account not in closed
                     and info["owner"] == wallet and accounts[account] == (WSOL, wallet, program, 9))
            closed.add(account)
            continue
        _require(kind in ("transfer", "transferChecked"))
        src, dst = info["source"], info["destination"]
        _require(src not in closed and dst not in closed and src != dst)
        _require((src in before or src in opened) and (dst in before or dst in opened))
        asset, owner, token_program, decimals = accounts[src]
        dest_asset, dest_owner, dest_program, dest_decimals = accounts[dst]
        _require(asset == dest_asset and token_program == program == dest_program and decimals == dest_decimals)
        if kind == "transferChecked":
            units = info["tokenAmount"]
            _require(info["mint"] == asset and type(units["decimals"]) is int and units["decimals"] == decimals)
            raw = _raw(units["amount"])
        else:
            raw = _raw(info["amount"])
        if asset not in (mint, quote) and program == TOKEN_2022_PROGRAM:
            checked = (kind == "transferChecked" and inner and i == route
                       and info.get("authority") == owner and {src, dst} <= route_accounts)
            hops.setdefault(asset, []).append((src, dst, raw) if checked else None)
        if owner != wallet and dest_owner != wallet:
            continue
        _require(owner != dest_owner)
        if not raw:
            # Only a checked, independently authorized zero debit after settlement.
            _require(not inner and i > route and kind == "transferChecked" and owner == wallet
                     and info.get("authority") == wallet and asset == quote and dst not in route_accounts)
            continue
        if owner == wallet:
            _require(info.get("authority") == wallet or (
                info.get("multisigAuthority") == wallet and wallet in info.get("signers", [])))
        account, delta = (src, -raw) if owner == wallet else (dst, raw)
        changes[account] += delta
        if not inner:
            _require(i > route and asset in (quote, mint) and delta < 0 and dst not in route_accounts)
            if asset == quote:
                other += raw
            else:
                _require(decimals == trade["token_decimals"])
                target_outflow += raw
            continue
        _require(i == route and src in route_accounts and dst in route_accounts)
        if asset == mint:
            _require(delta * side > 0 and decimals == trade["token_decimals"])
            target += delta
        elif asset == quote:
            if delta > 0:
                quote_in += delta
            else:
                quote_out -= delta
        else:
            # No pre-existing intermediate inventory may fund the route.
            _require(changes[account] >= 0)

    for a, (asset, owner, _, _) in accounts.items():
        if owner != wallet:
            continue
        _require((a in before or a in opened) and (a in after or a in closed))
        delta = (after[a][1] if a in after else 0) - (before[a][1] if a in before else 0)
        if asset not in (mint, quote) and delta == 0 and changes[a] > 0:
            _check_net_hop(a, hops.get(asset, ()), before, after, wallet)
        else:
            _require(changes[a] == delta and (asset in (mint, quote) or delta == 0))
    dex = quote_in - quote_out
    net = dex - other
    _require(target * side > 0 and (target - target_outflow) * side == _raw(trade["token_amount_raw"]) > 0
             and dex * side < 0
             and -net * side == _raw(trade["quote_amount_raw"]) > 0
             and trade["quote_legs"] == [{"asset": trade["quote_asset"], "raw_delta": str(net), "decimals": dp}])
    result = {"currency": symbol, "instruction_index": route,
              "dex_amount": _units(str(abs(dex)), dp), "wallet_amount": _units(str(abs(net)), dp),
              "other_outflow": _units(str(other), dp) if other else "0"}
    result.update(quote_movements(quote_in, quote_out, dp))
    if target_outflow:
        result["dex_quantity"] = _units(str(abs(target)), trade["token_decimals"])
        result["other_token_outflow"] = _units(str(target_outflow), trade["token_decimals"])
    return result


def prove_swap_amounts(tx, event, *, mint, wallet, signature, slot, block_time, raw_hash, direction):
    """Return positive quote magnitudes for one archive-bound swap, else None."""
    try:
        if not signed_swap_evidence(event, wallet=wallet, signature=signature, slot=slot,
                                    block_time=block_time, raw_hash=raw_hash):
            return None
        trade = event["trade"]
        if (not valid_pubkey(mint) or mint in EXCLUDED_MINTS or direction not in ("BUY", "SELL")
                or event.get("trade_legs") is not None or trade["mint"] != mint or trade["direction"] != direction
                or trade.get("quote_normalization")
                or tx["transaction"]["signatures"][0] != signature or tx["slot"] != slot or tx["blockTime"] != block_time):
            return None
        raw = json.dumps(tx, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        if hashlib.sha256(raw).hexdigest() != raw_hash:
            return None
        return _split(tx, trade, mint, wallet, direction)
    except (AttributeError, KeyError, IndexError, ValueError, TypeError, RecursionError):
        return None
