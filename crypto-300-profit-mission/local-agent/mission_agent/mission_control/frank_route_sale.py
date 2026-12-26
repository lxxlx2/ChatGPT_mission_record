"""Read-only sales in a single signed, archive-bound router instruction.

A router can debit the signer inside each pool CPI, or use its own token
accounts between a signer debit and settlement. Account balances, CPI calls
and funding order must all agree. No category, position or alert decisions.
"""
from collections import Counter, defaultdict
import hashlib
import json

from ..frank.parser import DEX_PROGRAMS, INFRA_PROGRAMS, WSOL
from ..meme.fomo_crosschain import SOL_ROUTERS
from ..meme.history_classification import PUMP_SELL_V3, PUMP_TRADE_EVENT, _pump_sell_proceeds
from ..meme.holder_ranks import LEGACY_TOKEN_PROGRAM, PROGRAMS, b58decode32, find_program_address
from ..meme.launch_identity import PUMP_PROGRAM, pump_bonding_curve_address
from ..signals.buy_admission import EXCLUDED_MINTS, exact_mint, _units
from ..signals.multi_buy_proof import _b58
from ..signals.route_buy import QUOTE_UNITS, SYSTEM
from .archived_wallet_facts import _instructions
from .frank_swap_amounts import _balances, _raw, _require


# Only for pool calls nested in a known router. These additional programs
# witnessed paired transfers in archived routes. They do not admit a trade
# on their own, or extend the scanner's DEX allowlist.
_JUPITER_POOL = "jupZ4m2GqUCJ5iueMfzQf8khFfH31d4XAQt3RzCT9Vd"
_JUPITER_VAULT = "jupeiUmn818Jg1ekPURTpr4mFo29p46vygyykFJ3wZC"
_POOLS = (DEX_PROGRAMS - SOL_ROUTERS) | {
    "DRVSpZ2YUYYKgZP8XtLhAGtT1zYSCKzeHfb4DgRnrgqD",
    "LanMV9sAd7wArD4vJFi2qDdfnVhFxYSUg6eADduJ3uj",
    "SCoRcH8c2dpjvcJD6FiPbCSQyQgu3PcUAWj2Xxx3mqn",
    _JUPITER_POOL,
    "BiSoNHVpsVZW2F7rx2eQ59yQwKxzU5NvBcmKshCSUypi",
    "TessVdML9pBGgG9yGks7o4HewRaXVAMuoVj4x83GLQH",
    "riptK81hDxhe5pW5jSzSM9iRA8azgEgLJ4dXkPtBS7j",
    "ALPHAQmeA7bjrVuccPsYPiCvsi428SNwte66Srvs4pHA",
}


def _pump_output(call, event, mint, wallet, src, dst, qty):
    # A native Pump sell credits lamports without an SPL transfer. Bind the
    # CPI event to the actual sell before accepting the later wrap + sync.
    accounts = call["accounts"]
    data = _b58(call["data"], 24)
    minimum = int.from_bytes(data[16:24], "little")
    _require(data[:8] == PUMP_SELL_V3 and int.from_bytes(data[8:16], "little") == qty
             and accounts[1:3] == [mint, WSOL] and accounts[5] == pump_bonding_curve_address(mint)[0]
             and (accounts[6], accounts[8], accounts[9]) == (dst, wallet, src)
             and event["programId"] == PUMP_PROGRAM and event["stackHeight"] == 3
             and event["accounts"] == [find_program_address([b"__event_authority"], PUMP_PROGRAM)[0]])
    try:
        value = _pump_sell_proceeds(event["data"], mint, wallet, qty, minimum)
    except ValueError:
        # Earlier TradeEvent layout ends eight bytes before the newer one.
        raw = _b58(event["data"], 399)
        def read(i):
            return int.from_bytes(raw[i:i+8], "little")
        _require(raw[:16] == PUMP_TRADE_EVENT and raw[16:48] == b58decode32(mint)
                 and read(56) == qty and raw[64] == 0 and raw[65:97] == b58decode32(wallet)
                 and raw[137:169] == bytes(32) and raw[233] in (0, 1)
                 and raw[274] in (0, 1) and raw[275:291] == bytes(16)
                 and raw[266:274] == b"\x04\0\0\0sell" and raw[307:343] == bytes(36)
                 and read(343) == read(48) and read(299) <= read(177))
        value = read(48) - read(177) - read(225)
    _require(value and value >= minimum and value > 0)
    return value


def _transfer(ix, accounts):
    kind, info = ix["parsed"]["type"], ix["parsed"]["info"]
    src, dst = info["source"], info["destination"]
    mint, owner, program, dp = accounts[src]
    other, recipient, token, precision = accounts[dst]
    _require(src != dst and (mint, program, dp) == (other, token, precision) and program == ix["programId"])
    _require(info.get("authority") == owner or (
        "authority" not in info and info.get("multisigAuthority") == owner and owner in info["signers"]))
    if kind == "transfer":
        qty = _raw(info["amount"])
    else:
        _require(kind in ("transferChecked", "transferCheckedWithFee") and info["mint"] == mint)
        units = info["tokenAmount"]
        _require(type(units["decimals"]) is int and units["decimals"] == dp)
        qty = _raw(units["amount"])
        if kind == "transferCheckedWithFee":
            _require(program != LEGACY_TOKEN_PROGRAM and info["feeAmount"]["decimals"] == dp
                     and _raw(info["feeAmount"]["amount"]) == 0)
    _require(qty > 0)
    return src, dst, mint, owner, recipient, qty


def _sale(tx, event, mint):
    meta, msg = tx["meta"], tx["transaction"]["message"]
    wallet, evidence = event["wallet"], event["evidence"]
    keys = [k["pubkey"] for k in msg["accountKeys"]]
    _require(exact_mint(mint) and mint not in EXCLUDED_MINTS and not event.get("trade_legs")
             and event["classification"] in ("UNKNOWN_NEEDS_REVIEW", "ACTIVE_TRADE")
             and event["frank_is_signer"] is True and evidence["wallet_is_signer"] is True
             and meta["err"] is None and evidence["tx_err"] is None and wallet == evidence["wallet"]
             and tx["transaction"]["signatures"][0] == event["signature"] == evidence["signature"]
             and tx["slot"] == event["slot"] == evidence["slot"]
             and tx["blockTime"] == event["block_time"] == evidence["block_time"]
             and len(keys) == len(set(keys)) and msg["accountKeys"][keys.index(wallet)]["signer"] is True)
    outer = msg["instructions"]
    route, = [i for i, ix in enumerate(outer) if ix["programId"] in SOL_ROUTERS]
    router = outer[route]
    authorized = set(router["accounts"])
    _require(wallet in authorized and authorized <= set(keys)
             and all(i == route or ix["programId"] in INFRA_PROGRAMS for i, ix in enumerate(outer)))
    before, after = (_balances(meta[k], keys) for k in ("preTokenBalances", "postTokenBalances"))
    accounts, precision, net = {}, {}, Counter()
    for sign, snapshot in ((-1, before), (1, after)):
        for addr, (identity, raw) in snapshot.items():
            asset, holder, token, dp = identity
            _require(accounts.setdefault(addr, identity) == identity
                     and precision.setdefault(asset, (token, dp)) == (token, dp))
            if holder == wallet:
                net[asset] += sign * raw
    _require(net[mint] < 0)
    quote, = [a for a in QUOTE_UNITS if net[a] > 0]
    symbol, dp = QUOTE_UNITS[quote]
    _require(all(not n or a in (mint, quote, WSOL) for a, n in net.items()))
    trade = event.get("trade")
    if trade is not None:
        _require(trade["direction"] == "SELL" and trade["mint"] == mint
                 and trade["token_amount_raw"] == str(-net[mint]) and trade["token_decimals"] == precision[mint][1]
                 and trade["quote_asset"] == ("SOL" if quote == WSOL else quote)
                 and trade["quote_amount_raw"] == str(net[quote]) and trade["quote_decimals"] == dp)
    bound = json.dumps(tx, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    _require(hashlib.sha256(bound).hexdigest() == evidence["raw_transaction_sha256"])

    instructions = list(_instructions(tx))
    inner = [ix for (i, j), ix in instructions if i == route and j >= 0]
    calls = defaultdict(list)
    changes, deposits, opened, closed = Counter(), {}, set(), set()
    actor = wallet
    parent = nested = None
    gross = internal = other = sold = wrapped = refunded = 0
    synced = None
    for (i, j), ix in instructions:
        program = ix["programId"]
        if i == route and j >= 0:
            height = ix["stackHeight"]
            _require(type(height) is int and 2 <= height <= 4)
            if height == 2:
                parent, nested = j, None
            elif height == 3:
                nested = j
            else:
                # The only supported fourth-level transfer is the vault
                # program paying out within the Jupiter pool call.
                _require(nested is not None and program in PROGRAMS
                         and inner[parent]["programId"] == _JUPITER_POOL
                         and inner[nested]["programId"] == _JUPITER_VAULT
                         and _JUPITER_VAULT in inner[parent]["accounts"]
                         and set(inner[nested]["accounts"]) <= set(inner[parent]["accounts"]))
        if program == SYSTEM:
            info = ix["parsed"]["info"]
            if ix["parsed"]["type"] == "createAccount":
                deposits[info["newAccount"]] = (info["source"], info["lamports"])
            if wallet in (info.get("source"), info.get("destination")):
                _require(ix["parsed"]["type"] == "transfer" and info["source"] == wallet)
                amount, destination = info["lamports"], info["destination"]
                _require(type(amount) is int and amount > 0)
                if destination in opened:
                    _require(not wrapped and i == route and j >= 0 and height == 2 and destination not in closed)
                    wrapped = amount
                    synced = destination
                    changes[destination] += amount
                else:
                    _require(closed and destination == keys[0])
                    refunded += amount
            continue
        if program not in PROGRAMS:
            continue
        kind = ix["parsed"]["type"]
        if kind in ("getAccountDataSize", "initializeImmutableOwner"):
            continue
        info = ix["parsed"]["info"]
        if kind in ("initializeAccount", "initializeAccount2", "initializeAccount3"):
            addr = info["account"]
            _require(addr in keys and addr not in before and addr not in opened)
            opened.add(addr)
            if addr not in after:
                _require((info["mint"], info["owner"], program) == (WSOL, wallet, LEGACY_TOKEN_PROGRAM))
                accounts[addr] = (WSOL, wallet, program, 9)
            _require(accounts[addr][:3] == (info["mint"], info["owner"], program))
            continue
        if kind == "syncNative":
            _require(synced == info["account"] and accounts[synced][0] == WSOL and i == route)
            synced = None
            continue
        if kind == "closeAccount":
            addr = info["account"]
            _require(addr not in after and not closed and accounts[addr] == (WSOL, wallet, LEGACY_TOKEN_PROGRAM, 9)
                     and program == LEGACY_TOKEN_PROGRAM and info["owner"] == info["destination"] == wallet)
            closed.add(addr)
            continue
        src, dst, asset, owner, recipient, qty = _transfer(ix, accounts)
        _require({src, dst}.isdisjoint(closed) and {src, dst} <= before.keys() | opened and synced is None)
        changes[src] -= qty
        changes[dst] += qty
        if i != route:
            _require(j < 0 and i > route and asset == quote and owner == wallet and recipient != wallet
                     and dst not in authorized and gross)
            other += qty
            continue
        _require(j >= 0 and {src, dst, owner} <= authorized)
        if height == 2:
            if owner == wallet and asset == mint:
                # Router custody must use the same authority until settlement.
                _require(not sold and recipient in authorized and recipient != wallet and not calls)
                actor = recipient
            elif asset == quote and owner == actor != wallet:
                if recipient == wallet:
                    gross += qty
                else:
                    _require(recipient != actor)
            elif asset == quote and owner == wallet and recipient != wallet and gross:
                internal += qty
            else:
                _require(wallet not in (owner, recipient) and actor not in (owner, recipient))
        else:
            call = inner[parent]
            _require(call["programId"] in _POOLS and call["programId"] in authorized
                     and {src, dst, owner} <= set(call["accounts"]) <= authorized)
            if height == 4:
                _require({src, dst, owner} <= set(inner[nested]["accounts"]))
            if actor != wallet:
                _require(wallet not in (owner, recipient))
            if actor in (owner, recipient):
                _require(owner != recipient and actor in call["accounts"])
                calls[parent].append((src, dst, asset, -qty if owner == actor else qty))
                if recipient == wallet and asset == quote:
                    gross += qty
        if owner == wallet and asset == mint:
            sold += qty
        if owner == actor and (actor != wallet or asset not in (mint, quote)):
            _require(changes[src] >= 0)
        _require(recipient != wallet or asset != mint)
    # Same boundary as frank_swap_amounts._split. A debit made by the
    # router reduces its settlement. Only later outer transfers are separate.
    settlement = gross - internal
    _require(sold == -net[mint] and settlement - other == net[quote] > 0 and calls and synced is None)

    # Pair each pool's input and output. Never let a previous balance, an
    # independent route, or a reverse trade supply the quote for this sale.
    reachable = {mint}
    consumed, produced = set(), set()
    native = 0
    for index, group in calls.items():
        debit, = {asset for _, _, asset, delta in group if delta < 0}
        output = {asset for _, _, asset, delta in group if delta > 0}
        if not output and inner[index]["programId"] == PUMP_PROGRAM:
            (src, dst, _, delta), = group
            _require(debit == mint and actor == wallet and not native)
            end = next((k for k in range(index+1, len(inner)) if inner[k]["stackHeight"] == 2), len(inner))
            native = _pump_output(inner[index], inner[end-1], mint, wallet, src, dst, -delta)
            _require(inner[end]["parsed"]["info"]["destination"] in closed
                     and inner[end]["programId"] == SYSTEM and inner[end]["parsed"]["info"]["lamports"] == native)
            output.add(WSOL)
        credit, = output
        _require(debit in reachable and debit != quote and credit not in (mint, debit) and credit not in consumed)
        consumed.add(debit)
        produced.add(credit)
        reachable.add(credit)
    _require(consumed - produced == {mint} and produced - consumed == {quote} and native == wrapped)

    # Check both sides, including custody accounts and vaults. On closure,
    # release existing WSOL and any route change back to the signer only.
    for addr in accounts:
        pre = before[addr][1] if addr in before else 0
        post = after[addr][1] if addr in after else 0
        if addr not in closed:
            _require(addr in after and post - pre == changes[addr])
            if actor != wallet and accounts[addr][1] == actor:
                _require(not changes[addr])
            continue
        idx = keys.index(addr)
        if addr in opened:
            payer, rent = deposits[addr]
            _require(payer == keys[0] and meta["preBalances"][idx] == 0)
        else:
            rent = meta["preBalances"][idx] - pre
        w = keys.index(wallet)
        _require(changes[addr] >= 0 and meta["postBalances"][idx] == 0 and rent == refunded > 0
                 and meta["postBalances"][w] - meta["preBalances"][w] == pre + changes[addr])
    quantity = _units(str(sold), precision[mint][1])
    amounts = dict(instruction_index=route, currency=symbol, dex_amount=_units(str(settlement), dp),
                   other_outflow=_units(str(other), dp) if other else "0", wallet_amount=_units(str(net[quote]), dp))
    if internal:
        amounts.update(route_inflow=_units(str(gross), dp), route_outflow=_units(str(internal), dp))
    _require(quantity and amounts["dex_amount"] and amounts["other_outflow"] and amounts["wallet_amount"])
    return dict(mint=mint, signature=event["signature"], slot=event["slot"], at=event["block_time"],
                direction="SELL", quantity=quantity, received=amounts["dex_amount"], currency=symbol,
                swap_amounts=amounts)


def prove_route_sale(tx, event, *, mint):
    """Use only with the transaction and fresh event from read_archived_trade."""
    try:
        return _sale(tx, event, mint)
    except (AttributeError, KeyError, IndexError, TypeError, ValueError, OverflowError, RecursionError):
        return None
