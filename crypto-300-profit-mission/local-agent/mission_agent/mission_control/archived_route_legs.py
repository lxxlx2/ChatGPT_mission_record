"""Instruction-bound SPL and Pump amounts shared by archived projections."""

from ..frank.parser import WSOL
from ..meme.history_classification import PUMP_SELL_V3, PUMP_TRADE_EVENT, _pump_sell_proceeds
from ..meme.holder_ranks import LEGACY_TOKEN_PROGRAM, b58decode32, find_program_address
from ..meme.launch_identity import PUMP_PROGRAM, pump_bonding_curve_address
from ..signals.multi_buy_proof import _b58
from .frank_swap_amounts import _raw, _require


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
