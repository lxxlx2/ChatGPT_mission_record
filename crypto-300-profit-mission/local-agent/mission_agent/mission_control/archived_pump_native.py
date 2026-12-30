"""Native Pump CPI movements distinct from SPL CloseAccount proceeds."""

import hashlib

from ..frank.parser import WSOL
from ..meme.history_classification import PUMP_TRADE_EVENT
from ..meme.holder_ranks import LEGACY_TOKEN_PROGRAM, PROGRAMS, b58decode32, find_program_address
from ..meme.launch_identity import PUMP_PROGRAM, pump_bonding_curve_address
from ..meme.pool_programs import PUMP as PUMP_SWAP
from ..signals.multi_buy_proof import _b58
from ..signals.route_buy import SYSTEM
from .archived_route_legs import _pump_output
from .frank_swap_amounts import _raw, _require


def _disc(method):
    return hashlib.sha256(method).digest()[:8]


def _u64(data, at):
    return int.from_bytes(data[at:at + 8], "little")


def volume_close(call, children, wallet, timestamp, ending):
    """Decode a close separately from any trade, before reading its current balance."""
    program, height = call["programId"], call["stackHeight"]
    _require(program in (PUMP_PROGRAM, PUMP_SWAP) and height in (1, 2))
    authority = find_program_address([b"__event_authority"], program)[0]
    accumulator = find_program_address([b"user_volume_accumulator", b58decode32(wallet)], program)[0]
    event, = children
    _require(call["accounts"] == [wallet, accumulator, authority, program]
             and _b58(call["data"], 8) == _disc(b"global:close_user_volume_accumulator")
             and event["stackHeight"] == height + 1 and event["programId"] == program
             and event["accounts"] == [authority])
    raw = _b58(event["data"], 88)
    _require(raw[:16] == PUMP_TRADE_EVENT[:8] + _disc(b"event:CloseUserVolumeAccumulatorEvent")
             and raw[16:48] == b58decode32(wallet) and _u64(raw, 48) == timestamp
             and raw[56:] == bytes(32) and ending[accumulator] == 0)
    return accumulator


def _sell_v2(call, event, leg, wallet, timestamp, authority, accumulator):
    """The older sell debits the curve directly for all four recipients."""
    keys = call["accounts"]
    mint, curve = keys[1], keys[10]
    data, raw = _b58(call["data"], 24), _b58(event["data"], 367)
    _require(keys[2] == WSOL and keys[3] in PROGRAMS and keys[4] == LEGACY_TOKEN_PROGRAM
             and keys[13] == wallet and keys[19] == accumulator and keys[23:] == [SYSTEM, authority, PUMP_PROGRAM]
             and curve == pump_bonding_curve_address(mint)[0]
             and data[:8] == _disc(b"global:sell_v2") and raw[:16] == PUMP_TRADE_EVENT
             and raw[16:48] == b58decode32(mint) and raw[64] == 0 and raw[65:97] == b58decode32(wallet)
             and raw[137:169] == b58decode32(keys[6]) and _u64(raw, 97) == timestamp
             and raw[266:274] == bytes([4, 0, 0, 0]) + b"sell")
    info = leg["parsed"]["info"]
    _require(leg["programId"] == keys[3] and leg["parsed"]["type"] == "transferChecked"
             and info["source"] == keys[14] and info["destination"] == keys[11]
             and info["mint"] == mint and info["authority"] == wallet
             and _raw(info["tokenAmount"]["amount"]) == _u64(data, 8) == _u64(raw, 56))
    gross, fee, creator, buyback = (_u64(raw, i) for i in (48, 177, 225, 299))
    net = gross - fee - creator
    _require(net > 0 and net >= _u64(data, 16) and len({curve, wallet, keys[6], keys[8], keys[16]}) == 5
             and fee == (gross * _u64(raw, 169) + 9999) // 10000
             and creator == (gross * _u64(raw, 217) + 9999) // 10000
             and fee * _u64(raw, 291) // 10000 == buyback <= fee)
    return [(curve, wallet, net), (curve, keys[16], creator),
            (curve, keys[6], fee - buyback), (curve, keys[8], buyback)]


def pump_movements(call, children, wallet, timestamp, opening, ending):
    """Return only direct program debits. System/SPL legs are replayed separately."""
    keys = call["accounts"]
    authority = find_program_address([b"__event_authority"], PUMP_PROGRAM)[0]
    accumulator = find_program_address([b"user_volume_accumulator", b58decode32(wallet)], PUMP_PROGRAM)[0]
    event = children[-1]
    _require(call["programId"] == PUMP_PROGRAM and call["stackHeight"] == 2 and event["stackHeight"] == 3
             and event["programId"] == PUMP_PROGRAM and event["accounts"] == [authority])
    if len(keys) == 26:
        return _sell_v2(call, event, children[-2], wallet, timestamp, authority, accumulator)
    _require(len(keys) == 17 and keys[2] == WSOL and keys[3] in PROGRAMS
             and keys[4] == LEGACY_TOKEN_PROGRAM and keys[8] == wallet
             and keys[11] == accumulator and keys[14:] == [SYSTEM, authority, PUMP_PROGRAM])
    mint, curve, pool, user, beneficiary = keys[1], keys[5], keys[6], keys[9], keys[13]
    _require(curve == pump_bonding_curve_address(mint)[0]
             and len({wallet, curve, beneficiary, accumulator, keys[10]}) == 5)
    buy = len(children) == 3 and children[1]["programId"] == SYSTEM
    verb = b"buy_exact_quote_in" if buy else b"sell"
    raw = _b58(event["data"], 421 if buy else 399)
    gross, qty, fee, creator = (_u64(raw, i) for i in (48, 56, 177, 225))
    bps, buyback = (_u64(raw, len(verb) + i) for i in (287, 295))
    _require(raw[:16] == PUMP_TRADE_EVENT and raw[16:48] == b58decode32(mint)
             and raw[64] == int(buy) and raw[65:97] == b58decode32(wallet)
             and _u64(raw, 97) == timestamp and raw[266:270] == len(verb).to_bytes(4, "little")
             and raw[270:270 + len(verb)] == verb and gross == _u64(raw, 339 + len(verb))
             and fee == (gross * _u64(raw, 169) + 9999) // 10000
             and creator == (gross * _u64(raw, 217) + 9999) // 10000
             and 0 < bps <= 10000 and fee * bps // 10000 == buyback
             and ending[beneficiary] - opening[beneficiary] == buyback)
    leg = children[0] if buy else children[-2]
    info = leg["parsed"]["info"]
    _require(leg["programId"] == keys[3] and leg["parsed"]["type"] == "transferChecked"
             and info["mint"] == mint and _raw(info["tokenAmount"]["amount"]) == qty
             and (info["source"], info["destination"], info["authority"]) ==
             ((pool, user, curve) if buy else (user, pool, wallet)))
    moves = [(curve, beneficiary, buyback)]
    if buy:
        transfer = children[1]["parsed"]
        paid = transfer["info"]
        data = _b58(call["data"], 25)
        _require(data[:8] == _disc(b"global:buy_exact_quote_in_v3") and qty >= _u64(data, 16)
                 and transfer["type"] == "transfer" and paid["source"] == wallet
                 and paid["destination"] == curve and paid["lamports"] == _u64(data, 8)
                 and paid["lamports"] == gross + fee + creator)
    else:
        moves.append((curve, wallet, _pump_output(call, event, mint, wallet, user, pool, qty)))
    return moves
