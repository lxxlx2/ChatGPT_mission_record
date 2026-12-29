"""Opening evidence for one verified Orca Whirlpool, independent of token issuance.

orca-so/whirlpools @ 044d08286c12eff1948b78f8cb692bb9e05ebdcd,
programs/whirlpool/src/{state/whirlpool,instructions/{,v2/}{initialize_pool,
swap,two_hop_swap},instructions/adaptive_fee/initialize_pool_with_adaptive_fee}.
"""
import base64
from functools import lru_cache
import re

from .opening_common import direct_children
from .dbc_history_payment import SYSTEM
from .dbc_opening import _amount, _credited_target_amount, _forwarded_credit, discriminator
from .holder_ranks import LEGACY_TOKEN_PROGRAM as TOKEN, PROGRAMS, TOKEN_2022_PROGRAM, _b58, b58decode32, find_program_address, valid_pubkey
from .launchlab_opening import RENT, _authorized
from .pool_programs import WHIRLPOOL as PROGRAM, decode_pool
from .pool_vaults import _data

MEMO = "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr"
UNKNOWN = "TRANSACTION_EVIDENCE_INCOMPLETE"
INIT, INIT_V2, ADAPTIVE, SWAP, SWAP_V2, TWO, TWO_V2 = (
    discriminator("global:" + name) for name in (
        "initialize_pool", "initialize_pool_v2", "initialize_pool_with_adaptive_fee",
        "swap", "swap_v2", "two_hop_swap", "two_hop_swap_v2",
    )
)
NON_TRADES = {discriminator("global:" + x) for x in (
    "initialize_tick_array", "initialize_dynamic_tick_array", "initialize_reward", "initialize_reward_v2",
    "set_reward_emissions", "set_reward_emissions_v2", "open_position", "open_position_with_metadata",
    "open_bundled_position", "open_position_with_token_extensions", "update_fees_and_rewards",
    "increase_liquidity", "decrease_liquidity", "increase_liquidity_v2", "decrease_liquidity_v2",
    "increase_liquidity_by_token_amounts_v2", "reposition_liquidity_v2", "collect_fees", "collect_fees_v2",
    "collect_reward", "collect_reward_v2", "collect_protocol_fees", "collect_protocol_fees_v2", "set_fee_rate",
    "set_protocol_fee_rate", "set_reward_authority", "set_reward_authority_by_super_authority", "lock_position",
    "reset_position_range", "set_fee_rate_by_delegated_fee_authority", "set_adaptive_fee_constants",
)}


def _check(condition):
    if not condition:
        raise ValueError(UNKNOWN)


@lru_cache(maxsize=512)
def _pda(seed, *keys):
    return find_program_address([seed, *(b58decode32(k) if isinstance(k, str) else k for k in keys)], PROGRAM)


def _sides(pool):
    mint, quote = pool["mint"], pool["quote"]
    bv, qv = pool["base_vault"], pool["quote_vault"]
    keys = (mint, quote, bv, qv, pool["config"], pool["pool"])
    _check(pool["program"] == PROGRAM and len(set(keys)) == len(keys)
           and all(valid_pubkey(k) and k != SYSTEM for k in keys))
    tier, spacing = pool["fee_tier_index"], pool["tick_spacing"]
    _check(type(tier) is int and 0 <= tier < 65536 and type(spacing) is int and 0 < spacing < 65536)
    ma, mb, va, vb = (mint, quote, bv, qv) if b58decode32(mint) < b58decode32(quote) else (quote, mint, qv, bv)
    address, bump = _pda(b"whirlpool", pool["config"], ma, mb, tier.to_bytes(2, "little"))
    _check(address == pool["pool"] and bump == pool["bump"])
    return ma, mb, va, vb


def decode_account(mint, observed, address, account):
    """Validate the finalized Whirlpool and orient both reserves to the requested mint."""
    try:
        _check(type(observed) is int and observed > 0)
        pair = decode_pool(account, address)
        raw = _data(account, PROGRAM)
        first = mint == pair["base_mint"]
        _check(first or mint == pair["quote_mint"])
        pool = dict(program=PROGRAM, pool=address, mint=mint, slot=observed,
                    quote=pair["quote_mint" if first else "base_mint"],
                    base_vault=pair["base_vault" if first else "quote_vault"],
                    quote_vault=pair["quote_vault" if first else "base_vault"],
                    config=_b58(raw[8:40]), bump=raw[40], tick_spacing=int.from_bytes(raw[41:43], "little"),
                    fee_tier_index=int.from_bytes(raw[43:45], "little"))
        _check(_sides(pool)[0] == pair["base_mint"])
        return pool
    except (KeyError, TypeError, ValueError):
        return None


def _create(pool, sides, a, data, signers, nested):
    ma, mb, va, vb = sides
    op, config, address = data[:8], pool["config"], pool["pool"]
    tier = pool["fee_tier_index"].to_bytes(2, "little")
    fee_account = _pda(b"fee_tier", config, tier)[0]
    _check(a[:3] == [config, ma, mb] and a[-2:] == [SYSTEM, RENT])
    adaptive = op == ADAPTIVE
    _check(adaptive == (pool["fee_tier_index"] != pool["tick_spacing"]))
    if op == INIT:
        # The legacy bump argument is ignored by the program. The account bump is checked above.
        _check(len(a) == 11 and len(data) == 27 and a[4:9] == [address, va, vb, fee_account, TOKEN])
        _check(data[9:11] == tier)
        payer, price = a[3], data[11:]
    else:
        _check(a[3:5] == [_pda(b"token_badge", config, m)[0] for m in (ma, mb)])
        _check(a[-7:-4] == [va, vb, fee_account] and all(k in PROGRAMS for k in a[-4:-2]))
        if adaptive:
            _check(len(a) == 16 and _authorized(a[6], signers, nested)
                   and a[7:9] == [address, _pda(b"oracle", address)[0]])
            _check(data[24:] == b"\x00" or (len(data) == 33 and data[24] == 1))
        else:
            _check(len(a) == 14 and len(data) == 26 and a[6] == address and data[8:10] == tier)
        payer, price = a[5], data[8:24] if adaptive else data[10:]
    _check(4295048016 <= int.from_bytes(price, "little") <= 79226673515401279992447579055)
    _check(all(_authorized(key, signers, nested) for key in (payer, va, vb)))
    return "CREATE", payer, None


def _remaining(tail, extra, two):
    # Anchor accepts zero padding after an absent Option (used by some routers).
    if tail and not any(tail):
        return
    _check(len(tail) >= 5 and tail[0] == 1)
    count = int.from_bytes(tail[1:5], "little")
    _check(len(tail) == 5 + 2 * count and sum(tail[6::2]) <= extra)
    _check(len(set(tail[5::2])) == count)
    for kind, length in zip(tail[5::2], tail[6::2]):
        _check(kind in ((3, 4, 5, 7, 8) if two else (0, 1, 6)) and (kind < 6 or length <= 3))


def _route(pool, sides, a, data):
    """Return authority, target-pool hop, and the exact transfer positions in its frame."""
    ma, mb, va, vb = sides
    op, address = data[:8], pool["pool"]
    two, checked = op in (TWO, TWO_V2), op in (SWAP_V2, TWO_V2)
    end, flags = (59, 24) if two else (42, 40)
    size = {SWAP: 11, SWAP_V2: 15, TWO: 20, TWO_V2: 24}[op]
    _check(len(a) >= size and len(data) >= end and int.from_bytes(data[8:16], "little") > 0)
    _check(all(flag in (0, 1) for flag in data[flags:flags + (3 if two else 2)]))
    if checked:
        _remaining(data[end:], len(a) - size, two)
    else:
        _check(len(data) == end and a[0] == TOKEN)
    if two:
        pools = a[:2] if checked else a[2:4]
        _check(pools[0] != pools[1] and address in pools)
        n = pools.index(address)
        start = 21 if checked else 18
        _check(a[start:start + 2] == [_pda(b"oracle", key)[0] for key in pools])
    else:
        _check(a[4 if checked else 2] == address and a[size - 1] == _pda(b"oracle", address)[0])
        n = 0
    forward = bool(data[flags + 1 + n])
    if op == TWO_V2:
        # The middle transfer goes directly between vaults. It is never a wallet buy.
        _check(a[23] == MEMO and all(k in PROGRAMS for k in a[5:8]))
        _check(a[2+n:4+n] == ([ma, mb] if forward else [mb, ma]))
        _check(a[9+2*n:11+2*n] == ([va, vb] if forward else [vb, va]))
        return a[14], n, [
            (a[5], a[8], a[9], a[2], a[14]),
            (a[6], a[10], a[11], a[3], a[0]),
            (a[7], a[12], a[13], a[4], a[1]),
        ]
    if checked:
        _check(a[2] == MEMO and a[5:7] == [ma, mb] and all(k in PROGRAMS for k in a[:2]))
        payer, offset, pa, pb = a[3], 7, a[0], a[1]
    else:
        payer, offset, pa, pb = a[1], (4 + 4*n if two else 3), TOKEN, TOKEN
    ua, av, ub, bv = a[offset:offset + 4]
    _check((av, bv) == (va, vb) and len(set((va, vb, ua, ub))) == 4)
    if not forward:
        ma, mb, va, vb, ua, ub, pa, pb = mb, ma, vb, va, ub, ua, pb, pa
    return payer, 2*n, [(pa, ua, va, ma, payer), (pb, vb, ub, mb, address)]


def _transfer(ix, expected, checked):
    program, source, destination, mint, authority = expected
    if checked:
        value = _amount(ix, *expected, allow_zero=True)
        _check(value is not None)
        return value
    parsed = ix["parsed"]
    info = parsed["info"]
    _check(ix["programId"] == program and parsed["type"] == "transfer"
           and (info["source"], info["destination"], info["authority"]) == (source, destination, authority)
           and info.get("mint", mint) == mint)
    value = info["amount"]
    _check(isinstance(value, str) and value.isascii() and value.isdigit() and len(value) <= 20 and 0 <= int(value) < 2**64)
    return int(value)


def _traded_credit(meta, address, a_to_b, paid, gross):
    """Reconcile a forwarded or temporary Token-2022 credit using Orca's own fee event."""
    stack, matches = [], []
    for line in meta.get("logMessages") or ():
        call = re.fullmatch(r"Program (\w+) invoke \[(\d+)\]", line)
        if call:
            stack.append(call[1])
            _check(int(call[2]) == len(stack))
        elif line.startswith("Program data: ") and stack and stack[-1] == PROGRAM:
            raw = base64.b64decode(line[14:], validate=True)
            if raw[:8] != discriminator("event:Traded") or _b58(raw[8:40]) != address:
                continue
            _check(len(raw) == 121 and raw[40] in (0, 1))
            if (raw[40] == a_to_b and int.from_bytes(raw[73:81], "little") == paid
                    and int.from_bytes(raw[81:89], "little") == gross):
                matches.append(gross - int.from_bytes(raw[97:105], "little"))
        else:
            done = re.fullmatch(r"Program (\w+) success", line)
            if done:
                _check(stack and stack.pop() == done[1])
    _check(not stack and len(matches) == 1 and matches[0] > 0)
    return matches[0]


def _trade(pool, sides, a, data, signers, group, position, names, meta, ordered, temporary):
    from .launch_flow import _cpi_stack
    from ..signals.multi_buy_proof import _balances

    op = data[:8]
    index, pos = position
    payer, start, expected = _route(pool, sides, a, data)
    _check(payer != pool["pool"] and _authorized(payer, signers, pos > 0))
    if pos == 0 and all(ix.get("stackHeight") is None for ix in group) and all(
            ix.get("programId") in (TOKEN, MEMO) for ix in group[1:]):
        # Legacy RPC receipts before stack heights. Only direct, non-routing SPL frames.
        children = group[1:]
    else:
        _cpi_stack(group[0], group[1:])
        children = direct_children(group, pos)
    transfers = [ix for ix in children if ix.get("programId") in PROGRAMS]
    _check(len(transfers) == {SWAP: 2, SWAP_V2: 2, TWO: 4, TWO_V2: 3}[op])
    checked = op in (SWAP_V2, TWO_V2)
    if op == TWO:
        transfers = transfers[start:start + 2]
        start = 0
    amounts = [_transfer(ix, leg, checked) for ix, leg in zip(transfers, expected)]
    # Zero-liquidity route probes emit two actual zero transfers. Verify
    # the complete frame before skipping them. A missing leg is not zero.
    if not any(amounts):
        return None
    _check(all(amounts))
    before, after = (_balances(meta[k], names) for k in ("preTokenBalances", "postTokenBalances"))
    selected = None
    for i in (start, start + 1):
        program, source, destination, mint, _ = expected[i]
        buying = i != start
        account, vault = (destination, source) if buying else (source, destination)
        _check(vault == pool["base_vault" if mint == pool["mint"] else "quote_vault"])
        vault_info = [rows[vault] for rows in (before, after) if vault in rows]
        _check(vault_info and all(row[:3] == (mint, pool["pool"], program) for row in vault_info))
        scale = vault_info[0][3]
        _check(all(row[3] == scale for row in vault_info))
        if checked:
            decimals = transfers[i]["parsed"]["info"]["tokenAmount"]["decimals"]
            _check(type(decimals) is int and decimals == scale)
        bridge = op == TWO_V2 and i == 1
        owner = (a[1] if buying else a[0]) if bridge else payer
        rows = [balances[account] for balances in (before, after) if account in balances]
        if rows:
            _check(all(row[:4] == (mint, owner, program, scale) for row in rows))
        else:
            who, token, opened, closed = temporary(mint)[account]
            _check(not bridge and who == payer and token == program and opened < (index, pos) < closed)
        if mint == pool["mint"] and not bridge:
            amount = amounts[i]
            if buying and program == TOKEN_2022_PROGRAM:
                leg = transfers[i]
                net = _credited_target_amount(leg, account, payer, mint, names, meta, ordered, amount)
                if net is None:
                    net = _forwarded_credit(leg, account, payer, mint, vault, names, meta, ordered, amount, pool["pool"])
                if net is None:
                    net = _traded_credit(meta, pool["pool"], sides[1] == mint, amounts[start], amount)
                amount = net
            selected = ("BUY" if buying else "SELL", payer, amount)
    return selected


def actions(pool, names, signers, instructions, grouped, meta):
    from .launch_flow import OpeningEvidenceError, _instruction_data, _program, _token_accounts, _transient_sell_sources

    try:
        sides = _sides(pool)
        ordered = [ix for i, outer in enumerate(instructions) for ix in (outer, *grouped.get(i, ()))]
        _check(all(isinstance(ix, dict) for ix in ordered))

        @lru_cache(maxsize=2)
        def temporary(mint):
            _, observed = _token_accounts(meta, names, mint)
            return _transient_sell_sources(instructions, grouped, names, mint, observed)

        result = []
        for i, outer in enumerate(instructions):
            group = [outer, *grouped.get(i, ())]
            for j, ix in enumerate(group):
                if _program(ix, names) != PROGRAM:
                    continue
                a = ix["accounts"]
                _check(isinstance(a, list) and all(isinstance(k, str) and k in names for k in a))
                if pool["pool"] not in a:
                    continue
                data = _instruction_data(ix.get("data")) or b""
                op = data[:8]
                if op in NON_TRADES:
                    continue
                if op in (INIT, INIT_V2, ADAPTIVE):
                    result.append(_create(pool, sides, a, data, signers, j > 0))
                else:
                    trade = _trade(pool, sides, a, data, signers, group, (i, j), names, meta, ordered, temporary)
                    if trade is not None:
                        result.append(trade)
        return result
    except (ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
        raise OpeningEvidenceError(UNKNOWN) from exc
