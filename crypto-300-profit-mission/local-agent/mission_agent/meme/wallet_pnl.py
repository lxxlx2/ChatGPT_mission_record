"""Observed target-token moves and gross FIFO metrics for one CA wallet."""
from collections import Counter
from decimal import Decimal, InvalidOperation, localcontext
from fractions import Fraction

from ..market.sol_usd import USDC, WSOL
from ..mission_control.wallet_cost_fifo import Asset
from ..signals.classifier import USDT
from .holder_ranks import valid_pubkey


MAX_RAW = 2**64 - 1
BASIS = "GROSS_FIFO_EXCLUDING_NETWORK_FEES"


def _raw(value):
    return type(value) is int and 0 <= value <= MAX_RAW


def _decimals(value):
    return type(value) is int and 0 <= value <= 255


def _observed_at(value):
    # Bounds also reject NaN and infinity without converting untrusted integers.
    return type(value) in (int, float) and 0 < value < 4102444800


def _slot(value):
    return _raw(value) and value > 0


def _denomination(mint):
    return {WSOL: "SOL", USDC: "USDC", USDT: "USDT"}.get(mint, "SPL_TOKEN")


def _quote(value, mint):
    if not isinstance(value, (tuple, list)) or len(value) != 3:
        return None
    asset, decimals, raw = value
    if asset == "SOL":
        asset = WSOL
    if (not valid_pubkey(asset) or asset == mint or not _decimals(decimals)
            or not _raw(raw) or not raw or (asset == WSOL and decimals != 9)
            or (asset in (USDC, USDT) and decimals != 6)):
        return None
    return (asset, decimals), raw


def _movement(row, mint):
    if not isinstance(row, dict):
        return None
    signature, slot = row.get("signature"), row.get("slot")
    timestamp, balances = row.get("block_time"), row.get("balances")
    if (not isinstance(signature, str) or not 1 <= len(signature) <= 128 or not _slot(slot)
            or (timestamp is not None and not _observed_at(timestamp))
            or not isinstance(balances, list) or not balances):
        return None
    accounts = {}
    for item in balances:
        if not isinstance(item, dict):
            return None
        account, before, after = item.get("account"), item.get("pre_raw"), item.get("post_raw")
        if not valid_pubkey(account) or account in accounts or not _raw(before) or not _raw(after):
            return None
        accounts[account] = before, after
    delta = sum(after - before for before, after in accounts.values())
    side = row.get("side")
    if abs(delta) > MAX_RAW or (side is not None and side != ("BUY" if delta > 0 else "SELL" if delta < 0 else None)):
        return None
    return signature, slot, timestamp, accounts, delta, side, _quote(row.get("quote"), mint)


def _balance_snapshot(balance, events):
    if not isinstance(balance, dict):
        return None
    raw, slot, timestamp = balance.get("raw"), balance.get("slot"), balance.get("observed_at")
    if (not _raw(raw) or not _slot(slot) or not _observed_at(timestamp)
            or any(slot < event[1] or (event[2] is not None and timestamp < event[2]) for event in events)):
        return None
    accounts = balance.get("accounts")
    if accounts is not None and (not isinstance(accounts, dict) or any(
        not valid_pubkey(account) or not _raw(raw) for account, raw in accounts.items()
    ) or sum(accounts.values()) != raw):
        return None
    return {"raw": str(raw), "slot": slot, "observed_at": timestamp}


def _money(value, mint):
    with localcontext() as context:
        context.prec = 80
        text = format(Decimal(value.numerator) / Decimal(value.denominator), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return {"value": text, "mint": mint, "denomination": _denomination(mint)}


def _mark(market, mint, quote_mint, balance, events):
    if callable(market):
        market = market(quote_mint)
    if not isinstance(market, dict):
        return None
    pair, observed = market.get("main_pair"), market.get("observed_at")
    if (market.get("status") != "OK" or market.get("source") != "DEXSCREENER_API"
            or market.get("chain") != "solana" or market.get("mint") != mint
            or not isinstance(pair, dict) or pair.get("base_address") != mint
            or pair.get("quote_address") != quote_mint or not _observed_at(observed)):
        return None
    # When a trade lacks time, a market read at or after the balance observation
    # still follows that trade because the finalized balance slot covers it.
    if any(observed < (event[2] if event[2] is not None else balance["observed_at"]) for event in events):
        return None
    price = pair.get("price_native")
    if type(price) not in (str, int, float) or len(str(price)) > 128:
        return None
    try:
        precise = Decimal(str(price))
    except InvalidOperation:
        return None
    if not precise.is_finite() or precise <= 0 or abs(precise.adjusted()) > 256:
        return None
    return Fraction(precise), observed


def project_wallet_pnl(mint, owner, decimals, movements, *, history_complete, balance, market=None):
    """Project verified wallet-boundary movements without imputing cost or time."""
    result = {"version": 1, "basis": BASIS, "owner": owner, "mint": mint, "balance": None,
              "transactions": [], "avg_cost": None, "realized": None, "unrealized": None,
              "mark_observed_at": None}
    if not valid_pubkey(mint) or not valid_pubkey(owner) or not _decimals(decimals):
        return result
    valid = history_complete is True
    by_signature = {}
    for row in movements:
        event = _movement(row, mint)
        if event is None:
            valid = False
            continue
        signature = event[0]
        if signature in by_signature:
            valid = False
            by_signature[signature] = None
            continue
        by_signature[signature] = event
    events = sorted((event for event in by_signature.values() if event is not None),
                    key=lambda event: (event[1], event[0]))
    result["balance"] = _balance_snapshot(balance, events)
    for signature, slot, timestamp, _, delta, side, quote in events:
        if side is None:
            continue
        amount = None
        if quote is not None:
            (asset, precision), raw = quote
            amount = {"mint": asset, "denomination": _denomination(asset), "decimals": precision, "raw": str(raw)}
        result["transactions"].append({"signature": signature, "slot": slot, "block_time": timestamp,
                                       "side": side, "token_raw": str(abs(delta)), "quote": amount})

    changed_slots = Counter(event[1] for event in events if any(
        before != after for before, after in event[3].values()
    ))
    if not valid or any(count > 1 for count in changed_slots.values()):
        return result

    fifo = Asset(mint, decimals)
    for signature, slot, _, accounts, delta, side, quote in events:
        if any(fifo.accounts.get(account, 0) != before for account, (before, _) in accounts.items()):
            return result
        fifo.accounts.update({account: after for account, (_, after) in accounts.items()})
        if delta > 0:
            currency, price = quote if side == "BUY" and quote is not None else (None, None)
            fifo.add(signature, slot, delta, "WALLET_ACQUISITION", quote=currency,
                     price=Fraction(price) if price is not None else None)
        elif delta < 0:
            costs, covered, missing = fifo.remove(-delta)
            if missing:
                return result
            if side == "SELL":
                currency, proceeds = quote if quote is not None else (None, None)
                movement = {"movement_id": signature, "source_fact_id": signature, "slot": slot}
                fifo.sell(movement, -delta, costs, covered, currency,
                          Fraction(proceeds) if proceeds is not None else None)

    snapshot = result["balance"]
    # A contradictory supplied snapshot is evidence that the window might miss
    # a movement. An absent snapshot does not contradict a complete input window.
    if balance is not None:
        if snapshot is None or fifo.quantity != int(snapshot["raw"]):
            return result
        live_accounts = balance.get("accounts")
        if live_accounts is not None and (
            {account: raw for account, raw in live_accounts.items() if raw} !=
            {account: raw for account, raw in fifo.accounts.items() if raw}
        ):
            return result
    if fifo.sold and fifo.sold == fifo.covered and len(fifo.pnl_by_quote) == 1:
        (asset, precision), value = next(iter(fifo.pnl_by_quote.items()))
        result["realized"] = _money(value / 10**precision, asset)
    if snapshot is None or not fifo.quantity:
        return result
    currencies = {lot.quote for lot in fifo.fifo if lot.cost is not None}
    if len(currencies) != 1 or any(lot.cost is None for lot in fifo.fifo):
        return result
    asset, precision = next(iter(currencies))
    cost = sum((lot.cost * lot.remaining / lot.quantity for lot in fifo.fifo), Fraction()) / 10**precision
    quantity = Fraction(fifo.quantity, 10**decimals)
    result["avg_cost"] = _money(cost / quantity, asset)
    mark = _mark(market, mint, asset, snapshot, events)
    if mark is not None:
        price, result["mark_observed_at"] = mark
        result["unrealized"] = _money(quantity * price - cost, asset)
    return result
