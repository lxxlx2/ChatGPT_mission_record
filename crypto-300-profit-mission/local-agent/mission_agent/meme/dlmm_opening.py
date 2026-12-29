"""Meteora DLMM pair creation and pool-specific opening swaps.

MeteoraAg/dlmm-sdk idls/dlmm.json at d495a323 (0.13.1) and 3a8ffd8b.
A pair's first swap says nothing about earlier trades in other pools.
"""
from functools import lru_cache

from ..signals.multi_buy_proof import _amount as raw_amount, _balances
from .opening_common import direct_children
from .dbc_history_payment import SYSTEM
from .dbc_opening import _amount, _changes_close_authority, _match_leg, discriminator
from .holder_ranks import (
    LEGACY_TOKEN_PROGRAM, PROGRAMS, TOKEN_2022_PROGRAM, _b58, b58decode32,
    find_program_address, valid_pubkey,
)
from .launchlab_opening import RENT, UNKNOWN, _authorized
from .pool_programs import DLMM as PROGRAM, decode_pool
from .pool_vaults import _data

EVENT = find_program_address([b"__event_authority"], PROGRAM)[0]
MEMO = "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr"
CREATE = {discriminator("global:initialize_" + name): name for name in (
    "lb_pair", "lb_pair2", "customizable_permissionless_lb_pair",
    "customizable_permissionless_lb_pair2", "permission_lb_pair",
)}
SWAPS = {discriminator("global:swap" + mode + version): (mode, bool(version))
         for mode in ("", "_exact_out", "_with_price_impact") for version in ("", "2")}
# Known instructions that may reference a pair without executing a swap.
NON_TRADES = {discriminator("global:" + name) for name in """
    add_liquidity add_liquidity2 add_liquidity_by_strategy add_liquidity_by_strategy2
    add_liquidity_by_strategy_one_side add_liquidity_by_weight add_liquidity_by_weight2
    add_liquidity_one_side add_liquidity_one_side_precise add_liquidity_one_side_precise2
    cancel_limit_order claim_fee claim_fee2 claim_protocol_fee2 claim_reward claim_reward2
    close_limit_order_if_empty close_position close_position2 close_position_if_empty
    decrease_position_length fund_reward go_to_a_bin increase_oracle_length
    increase_position_length increase_position_length2 initialize_bin_array
    initialize_bin_array_bitmap_extension initialize_position initialize_position2
    initialize_position_by_operator initialize_position_pda initialize_reward
    migrate_bin_array migrate_position patch_bin_array_bitmap_extension place_limit_order
    rebalance_liquidity remove_all_liquidity remove_liquidity remove_liquidity2
    remove_liquidity_by_range remove_liquidity_by_range2 set_activation_point
    set_pair_status set_pair_status_permissionless set_permissionless_operation_bits
    set_pre_activation_duration set_pre_activation_swap_address update_base_fee_parameters
    update_dynamic_fee_parameters update_fees_and_reward2 update_fees_and_rewards
    update_position_operator update_reward_duration update_reward_funder
    withdraw_ineligible_reward withdraw_protocol_fee
""".split()}


def _require(ok):
    if not ok:
        raise ValueError(UNKNOWN)


@lru_cache(maxsize=1024)
def _addresses(pair, x, y):
    key = b58decode32(pair)
    return (find_program_address([key, b58decode32(x)], PROGRAM)[0],
            find_program_address([key, b58decode32(y)], PROGRAM)[0],
            find_program_address([b"oracle", key], PROGRAM)[0])


def _layout(pool):
    _require(pool["program"] == PROGRAM and type(pool["target_is_x"]) is bool)
    x, y = pool["mint"], pool["quote"]
    rx, ry = pool["base_vault"], pool["quote_vault"]
    if not pool["target_is_x"]:
        x, y, rx, ry = y, x, ry, rx
    _require(len({x, y, rx, ry, pool["pool"], SYSTEM, PROGRAM}) == 7)
    vx, vy, oracle = _addresses(pool["pool"], x, y)
    _require((rx, ry) == (vx, vy))
    return x, y, rx, ry, oracle


def decode_account(mint, observed, address, account):
    """Accept either side of a finalized LbPair. Bind both reserve PDAs."""
    try:
        _require(type(observed) is int and observed > 0 and account["owner"] == PROGRAM)
        ids = decode_pool(account, address)
        target = mint == ids["base_mint"]
        _require(target or mint == ids["quote_mint"])
        base, quote = ("base", "quote") if target else ("quote", "base")
        pool = dict(mint=mint, pool=address, program=PROGRAM, slot=observed, target_is_x=target,
                    quote=ids[quote + "_mint"], base_vault=ids[base + "_vault"],
                    quote_vault=ids[quote + "_vault"])
        _require(_layout(pool)[4] == _b58(_data(account, PROGRAM)[552:584]))
        return pool
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def _creation(pair, layout, a, data, signers, nested):
    variant = CREATE[data[:8]]
    permissioned = variant == "permission_lb_pair"
    start = int(permissioned)
    _require(a[start] == pair and a[start + 2:start + 7] == list(layout))
    _require(_authorized(a[8], signers, nested))
    if permissioned:
        _require(_authorized(a[0], signers, nested))
        if len(data) == 20:  # Legacy admin
            _require(a[13:17] == [SYSTEM, RENT, EVENT, PROGRAM])
            token_index = 11
        else:
            _require(len(data) == 22 and _authorized(a[10], signers, nested))
            _require(a[15:18] == [SYSTEM, EVENT, PROGRAM])
            token_index = 13
        _require(all(k in PROGRAMS for k in a[token_index:token_index + 2]))
    else:
        v2 = variant.endswith("2")
        custom = variant.startswith("customizable")
        if custom:
            _require(data[17] in (0, 1) and data[18] in (0, 1)
                     and len(data) == 83 + 8 * data[18] and data[19 + 8 * data[18]] in (0, 1))
        else:
            _require(len(data) == (108 if v2 else 14))
        if v2:
            _require(a[11] in PROGRAMS and a[12] in PROGRAMS and a[13] == SYSTEM)
            event_pos = 14 + int(custom)
        else:
            _require(a[9:11] == [LEGACY_TOKEN_PROGRAM, SYSTEM] and (custom or a[11] == RENT))
            event_pos = 12
        _require(a[event_pos:event_pos + 2] == [EVENT, PROGRAM])
    return "CREATE", a[8], None


def _swap_shape(data, a):
    mode, v2 = SWAPS[data[:8]]
    end = 24
    if mode == "_with_price_impact":
        _require(data[16] in (0, 1))
        end = 19 + 4 * data[16]
    if v2:
        _require(a[13:16] == [MEMO, EVENT, PROGRAM] and len(data) >= end + 4)
        count = int.from_bytes(data[end:end + 4], "little")
        end += 4
        _require(count <= (len(data) - end) // 2)
        remaining = 0
        for _ in range(count):
            _require(data[end] <= 4)
            end += 1 + int(data[end] == 3)
            remaining += data[end]
            end += 1
        _require(remaining <= len(a) - 16)
    else:
        _require(a[13:15] == [EVENT, PROGRAM])
    # Finalized swap2 invocations include fixed-size router buffers. Only
    # padding after a complete remaining-account vector can be ignored.
    _require(end == len(data) or (v2 and mode == "" and not any(data[end:])))
    return mode


def _owner(account, mint, program, before, after, ordered, leg):
    """An intermediate route account can be opened and closed in the same tx."""
    rows = [snapshot[account] for snapshot in (before, after) if account in snapshot]
    _require(all(r[0] == mint and r[2] == program and r[:4] == rows[0][:4] for r in rows))
    owner = before[account][1] if account in before else None
    if not ordered:  # Pool reserve proven by its PDA and vault balance row.
        return rows[0][1]
    for ix in ordered:
        if ix is leg:
            break
        if ix.get("programId") != program:
            continue
        parsed = ix.get("parsed", {})
        info = parsed.get("info", {})
        if info.get("account") != account:
            continue
        if parsed.get("type") in {"initializeAccount", "initializeAccount2", "initializeAccount3"}:
            _require(info["mint"] == mint and valid_pubkey(info["owner"]) and owner is None)
            owner = info["owner"]
        elif parsed.get("type") == "closeAccount":
            owner = None
        elif parsed.get("type") == "setAuthority":
            _require(_changes_close_authority(ix, account, program))
    _require(owner and (not rows or owner == rows[0][1]))
    return owner


def _net_credit(leg, user_out, before, after, ordered, gross):
    # Token-2022 transferChecked reports gross. A closed route account can
    # prove its credit by its subsequent debits. Multiple inbound transfers
    # cannot share one unexplained fee, even if the last balance is known.
    info = leg["parsed"]["info"]
    mint, decimals = info["mint"], info["tokenAmount"]["decimals"]
    inbound = outbound = count = 0
    closed = False
    for ix in ordered:
        if ix.get("programId") != TOKEN_2022_PROGRAM:
            continue
        parsed = ix.get("parsed")
        if not parsed:
            _require(user_out not in ix.get("accounts", ()))
            continue
        move = parsed["info"]
        if user_out not in move.values():
            continue
        kind = parsed["type"]
        if kind in {"initializeAccount", "initializeAccount2", "initializeAccount3", "initializeImmutableOwner"}:
            _require(not closed and not count)
        elif _changes_close_authority(ix, user_out, TOKEN_2022_PROGRAM):
            _require(not closed)
        elif kind == "closeAccount" and move["account"] == user_out:
            _require(not closed and count)
            closed = True
        else:
            _require(not closed and kind == "transferChecked" and move["mint"] == mint
                     and move["tokenAmount"]["decimals"] == decimals)
            amount = raw_amount(move["tokenAmount"]["amount"])
            if move["source"] == user_out:
                outbound += amount
            elif move["destination"] == user_out:
                inbound += amount
                count += 1
    _require(closed == (user_out not in after))
    fee = inbound - outbound + (before[user_out][4] if user_out in before else 0) - (0 if closed else after[user_out][4])
    _require(count > 0 and 0 <= fee < inbound)
    # The pair and buyer are proven even if several deposits share the
    # observed shortfall. Do not apportion it between those swaps.
    return None if fee and count > 1 else gross - fee


def _swap(pool, layout, a, data, signers, nested, children, ordered, names, meta, balances):
    x, y, rx, ry, oracle = layout
    pair = pool["pool"]
    mode = _swap_shape(data, a)
    _require(a[0] == pair and a[2:4] == [rx, ry] and a[6:9] == [x, y, oracle])
    src, dst, user, px, py = a[4], a[5], a[10], a[11], a[12]
    _require(_authorized(user, signers, nested) and user != pair and px in PROGRAMS and py in PROGRAMS
             and len({src, dst, rx, ry, pair}) == 5)
    before, after = balances
    for vault, mint, program in ((rx, x, px), (ry, y, py)):
        _require(vault in before or vault in after)
        _require(_owner(vault, mint, program, before, after, (), None) == pair)
    # The IDL lists X first even on Y->X. Require both opposite vault
    # movements in the swap's own CPI frame, never in a sibling route.
    legs = [ix for ix in children if ix.get("programId") in PROGRAMS]
    _require(len(legs) in (2, 3))
    payment, delivery = legs[0], legs[-1]
    for sell_x, first, second in ((True, (px, rx, x), (py, ry, y)), (False, (py, ry, y), (px, rx, x))):
        ip, iv, im = first
        op, ov, om = second
        paid = _amount(payment, ip, src, iv, im, user)
        gross = _amount(delivery, op, ov, dst, om, pair)
        if not paid or not gross:
            continue
        recipient = _owner(dst, om, op, before, after, ordered, delivery)
        if len(legs) == 3:  # optional host fee, never a second purchase
            # A router can designate its own input account for the rebate.
            # Only the input reserve can credit it, and the fee must not
            # consume the entire payment. Keep the gross trade leg separate.
            if a[9] == src:
                rebate = _amount(legs[1], ip, iv, src, im, pair)
                _require(rebate and rebate < paid and
                         _match_leg(legs[1], names, meta, im, iv, src, user, pair))
            elif a[9] == dst:
                # Host fees can also be paid out of the output reserve to
                # the recipient. The swap event covers the delivery alone.
                rebate = _amount(legs[1], op, ov, dst, om, pair)
                _require(rebate and rebate < gross and
                         _match_leg(legs[1], names, meta, om, ov, dst, recipient, pair))
            else:
                _require(a[9] not in {PROGRAM, rx, ry, pair} and
                         any(_amount(legs[1], p, v, a[9], m, pair) for p, v, m in (first, second)))
        _require(_owner(src, im, ip, before, after, ordered, payment) == user)
        _require(recipient != pair and _match_leg(payment, names, meta, im, iv, src, user, pair)
                 and _match_leg(delivery, names, meta, om, ov, dst, recipient, pair))
        maximum = int.from_bytes(data[8:16], "little")
        minimum = int.from_bytes(data[16:24], "little") if mode != "_with_price_impact" else 0
        _require(paid <= maximum and gross >= minimum)
        # Instruction limits and event amounts are not the buyer's net credit.
        if sell_x == pool["target_is_x"]:
            return "SELL", user, paid
        received = _net_credit(delivery, dst, before, after, ordered, gross) if op == TOKEN_2022_PROGRAM else gross
        _require(received is None or received >= minimum)
        return "BUY", user, received
    raise ValueError(UNKNOWN)


def actions(pool, names, signers, instructions, grouped, meta):
    from .launch_flow import OpeningEvidenceError, _cpi_stack, _instruction_data, _program, _token_batch_members

    try:
        layout = _layout(pool)
        groups = [[outer, *grouped.get(j, ())] for j, outer in enumerate(instructions)]
        _require(all(isinstance(ix, dict) for group in groups for ix in group))
        ordered = [effect for group in groups for ix in group for effect in _token_batch_members(ix)]
        result, balances = [], None
        for group in groups:
            for pos, ix in enumerate(group):
                if _program(ix, names) != PROGRAM:
                    continue
                a = ix.get("accounts")
                _require(isinstance(a, list) and all(isinstance(k, str) and k in names for k in a))
                if pool["pool"] not in a:
                    continue
                data = _instruction_data(ix.get("data")) or b""
                if data[:8] in NON_TRADES:
                    continue
                _cpi_stack(group[0], group[1:])
                if data[:8] in CREATE:
                    result.append(_creation(pool["pool"], layout, a, data, signers, pos > 0))
                else:
                    _require(data[:8] in SWAPS)
                    if balances is None:
                        balances = _balances(meta["preTokenBalances"], names), _balances(meta["postTokenBalances"], names)
                    result.append(_swap(pool, layout, a, data, signers, pos > 0, direct_children(group, pos),
                                        ordered, names, meta, balances))
        return result
    except (KeyError, ValueError, TypeError, IndexError, AttributeError) as exc:
        raise OpeningEvidenceError(UNKNOWN) from exc
