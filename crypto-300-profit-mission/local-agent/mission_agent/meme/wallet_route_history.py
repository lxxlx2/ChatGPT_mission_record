"""Apply signed swap receipts only to the focused CA wallet, never the signal ledger."""
from hashlib import sha256
import json

from ..signals.buy_admission import _units
from ..signals.route_buy import QUOTE_UNITS, route_buy
from ..frank.parser import WSOL

BOUND_ROUTE = "WALLET_ROUTE_BOUND_EXCHANGE"
SPLIT_BUY = "WALLET_ROUTE_UNALLOCATED_BUY"
UNKNOWN_QUOTE = "WALLET_SEPARATE_QUOTE_TRANSFER"
UNKNOWN_TARGET = "WALLET_SEPARATE_TARGET_TRANSFER"


def _target(tx, wallet, mint):
    decimals = set()
    net = 0
    for key, sign in (("preTokenBalances", -1), ("postTokenBalances", 1)):
        for row in tx["meta"][key]:
            if row["owner"] == wallet and row["mint"] == mint:
                amount = row["uiTokenAmount"]
                dp = amount["decimals"]
                if type(dp) is not int or not 0 <= dp <= 255:
                    raise ValueError("INVALID_TOKEN_DECIMALS")
                decimals.add(dp)
                net += sign * int(amount["amount"])
    precision, = decimals
    return net, precision


def _raw_units(value, precision):
    whole, _, fraction = value.partition(".")
    raw = str(int(whole + fraction.ljust(precision, "0")))
    if _units(raw, precision) != value or int(raw) >= 2**64:
        raise ValueError("INVALID_SWAP_QUOTE")
    return raw


def _quote(amounts, direction):
    asset, precision = next((key, dp) for key, (unit, dp) in QUOTE_UNITS.items()
                            if unit == amounts["currency"])
    raw = _raw_units(amounts["dex_amount"], precision)
    asset = "SOL" if asset == WSOL else asset
    return dict(quote_asset=asset, quote_amount_raw=raw, quote_decimals=precision,
                quote_legs=[dict(asset=asset, decimals=precision, raw_delta=("-" if direction == "BUY" else "") + raw)],
                swap_amounts=amounts, instruction_evidence={"outer_index": amounts["instruction_index"]})


def _bound_exchange(tx, event, wallet, mint, signature):
    # The historical sale verifier imports the direct Pump decoder from
    # history_classification. Import when invoked to avoid a module cycle.
    from ..mission_control.frank_route_sale import prove_route_sale
    from ..mission_control.frank_swap_amounts import (
        has_external_quote_transfer, has_external_target_transfer, prove_swap_amounts,
    )

    evidence = event["evidence"]
    if (event.get("trade_legs") is not None or evidence["wallet_is_signer"] is not True
            or tx["meta"]["err"] is not None or wallet != event["wallet"] or wallet != evidence["wallet"]
            or signature != tx["transaction"]["signatures"][0] or signature != event["signature"]
            or signature != evidence["signature"]):
        return None
    net, decimals = _target(tx, wallet, mint)
    if not 0 < abs(net) < 2**64:
        return None
    side, quantity = ("BUY" if net > 0 else "SELL"), str(abs(net))
    prior = event.get("trade")
    if prior and (prior["direction"], prior["mint"], prior["token_amount_raw"], prior["token_decimals"]) != (
            side, mint, quantity, decimals):
        return None
    digest = sha256(json.dumps(tx, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    if digest != evidence["raw_transaction_sha256"]:
        return None
    receipt = route_buy(tx, event) if net > 0 else prove_route_sale(tx, event, mint=mint)
    if receipt:
        if receipt["mint"] != mint or receipt["quantity"] != _units(quantity, decimals):
            return None
        amounts = receipt.get("swap_amounts")
    else:
        amounts = None
    if prior and not amounts and not (receipt or {}).get("route_payment"):
        amounts = prove_swap_amounts(tx, event, mint=mint, wallet=wallet, signature=signature,
                                     slot=tx["slot"], block_time=tx["blockTime"], raw_hash=digest, direction=side)
    trade = dict(mint=mint, direction=side, token_amount_raw=quantity, token_decimals=decimals)
    if amounts and "other_token_outflow" in amounts:
        # The verifier accepts only later debits outside the swap. The
        # resulting balance is net, but the trade and its price are gross.
        raw = _raw_units(amounts["dex_quantity"], decimals)
        debit = int(_raw_units(amounts["other_token_outflow"], decimals))
        if int(raw) * (1 if side == "BUY" else -1) - debit != net:
            return UNKNOWN_TARGET, None
        trade.update(token_amount_raw=raw, post_trade_outflow_raw=debit)
    elif prior and has_external_target_transfer(event, mint):
        return UNKNOWN_TARGET, None
    if amounts:
        # Only the exchange debit/credit is a gross FIFO input. Keep the
        # wallet net for inspection, not as the cost of this particular mint.
        trade.update(_quote(amounts, side))
        return BOUND_ROUTE, trade
    if prior and has_external_quote_transfer(event):
        return UNKNOWN_QUOTE, trade
    if net > 0 and receipt:
        # A retained hop balance proves another asset was acquired. Do not
        # assign its cost, or the full route cost, to the selected mint.
        return SPLIT_BUY, trade
    return None


def wallet_route(tx, event, wallet, mint, signature):
    try:
        return _bound_exchange(tx, event, wallet, mint, signature)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, OverflowError, StopIteration, RecursionError):
        return None
