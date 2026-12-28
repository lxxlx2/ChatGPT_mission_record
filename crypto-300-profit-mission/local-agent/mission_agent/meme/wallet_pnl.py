"""Observed target-token moves and gross FIFO metrics for one CA wallet."""
from bisect import bisect_right
from collections import defaultdict
from itertools import groupby
from graphlib import CycleError, TopologicalSorter
from decimal import Decimal, InvalidOperation, localcontext
from fractions import Fraction

from ..market.sol_usd import USDC, WSOL
from ..mission_control.wallet_cost_fifo import Asset
from ..signals.classifier import USDT
from .holder_ranks import valid_pubkey


MAX_RAW = 2**64 - 1
JOINT_ORDER_ALTERNATIVES = 2048
MAX_MARK_SKEW_SECONDS = 300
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


def wallet_quote_pair(market, mint, quote_mint):
    pairs = market.get("native_pairs")
    pair = pairs.get(quote_mint) if isinstance(pairs, dict) else None
    for candidate in (pair, market.get("main_pair")):
        if (isinstance(candidate, dict) and candidate.get("base_address") == mint
                and candidate.get("quote_address") == quote_mint):
            return candidate
    return {}


def _mark(market, mint, quote_mint, balance, events):
    if callable(market):
        market = market(quote_mint)
    if not isinstance(market, dict):
        return None
    pair, observed = wallet_quote_pair(market, mint, quote_mint), market.get("observed_at")
    if (market.get("status") != "OK" or market.get("source") != "DEXSCREENER_API"
            or market.get("chain") != "solana" or market.get("mint") != mint
            or not pair or not _observed_at(observed)):
        return None
    anchor=balance.get("observed_at") if isinstance(balance,dict) else None
    # A quote refreshed after a long account-history scan cannot mark an old
    # balance as if it were a contemporaneous position, including when every
    # historical trade itself was before the quote.
    if not _observed_at(anchor) or abs(observed-anchor)>MAX_MARK_SKEW_SECONDS:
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


def _single_account_order(events, account, start, reverse):
    # An account's before/after balances are directed edges. Hierholzer's
    # traversal postpones dead ends, including a final buy after a round trip.
    outgoing = defaultdict(list)
    for event in reversed(events) if not reverse else events:
        outgoing[event[3][account][0]].append(event)
    stack = [(start, None)]
    trail = []
    while stack:
        balance, event = stack[-1]
        if outgoing[balance]:
            next_event = outgoing[balance].pop()
            stack.append((next_event[3][account][1], next_event))
        else:
            stack.pop()
            if event is not None:
                trail.append(event)
    trail.reverse()
    balance = start
    for event in trail:
        before, after = event[3][account]
        if before != balance:
            return None
        balance = after
    return trail if len(trail) == len(events) else None


def _slot_order(events, balances):
    by_account = defaultdict(list)
    for event in events:
        for account in event[3]:
            by_account[account].append(event)

    dependencies = TopologicalSorter()
    any_local_tie = False
    for account, edges in by_account.items():
        start = balances.get(account, 0)
        first = _single_account_order(edges, account, start, False)
        if first is None:
            return None, False
        tied = first != _single_account_order(edges, account, start, True)
        if len(by_account) == 1:
            return first, tied
        any_local_tie |= tied
        if not tied:
            previous = None
            for event in first:
                signature = event[0]
                if previous is None:
                    dependencies.add(signature)
                else:
                    dependencies.add(signature, previous)
                previous = signature

    if any_local_tie:
        # The other accounts can resolve an ordering that one account alone
        # cannot. Match the full joint transitions in this uncommon case.
        try:
            first = _joint_account_order(events, balances, False)
            return first, first is not None and first != _joint_account_order(events, balances, True)
        except _OrderSearchExhausted:
            return None, False

    try:
        dependencies.prepare()
    except CycleError:
        return None, False
    by_signature = {event[0]: event for event in events}
    ordered = []
    tied = False
    while dependencies.is_active():
        ready = dependencies.get_ready()
        tied |= len(ready) > 1
        ordered.extend(by_signature[signature] for signature in ready)
        dependencies.done(*ready)
    return ordered, tied


class _OrderSearchExhausted(Exception):
    """The balance graph has too many competing paths to prove FIFO order."""


def _joint_account_order(events, opening, reverse):
    # Shared transactions must fit every involved account. A remaining set
    # determines the current balance vector, irrespective of the prefix order.
    # Memoize impossible suffixes and stop at the first complete witness.
    sequence = list(reversed(events)) if reverse else events
    balances = dict(opening)
    dead = set()
    choices = [iter(range(len(sequence)))]
    tried_at_depth = [False]
    alternatives = 0
    path = []
    remaining = (1 << len(sequence)) - 1
    while choices:
        for index in choices[-1]:
            bit = 1 << index
            if not remaining & bit or (remaining ^ bit) in dead:
                continue
            event = sequence[index]
            if any(balances.get(key, 0) != before for key, (before, _) in event[3].items()):
                continue
            # A forced transition costs no search budget, irrespective of how
            # many signatures the slot contains. Charge only alternative paths.
            if tried_at_depth[-1]:
                alternatives += 1
                if alternatives > JOINT_ORDER_ALTERNATIVES:
                    raise _OrderSearchExhausted
            tried_at_depth[-1] = True
            balances.update((key, after) for key, (_, after) in event[3].items())
            path.append(index)
            remaining ^= bit
            if not remaining:
                return [sequence[i] for i in path]
            choices.append(iter(range(len(sequence))))
            tried_at_depth.append(False)
            break
        else:
            dead.add(remaining)
            choices.pop()
            tried_at_depth.pop()
            if path:
                index = path.pop()
                balances.update((key, before) for key, (before, _) in sequence[index][3].items())
                remaining |= 1 << index
    return None


def _balance_order(events):
    balances = {}
    ordered = []
    ambiguous = set()
    for slot, rows in groupby(events, key=lambda event: event[1]):
        block = list(rows)
        if len(block) > 1:
            block, tied = _slot_order(block, balances)
            if block is None:
                return None, set()
            if tied:
                ambiguous.add(slot)
        for event in block:
            if any(balances.get(key, 0) != before for key, (before, _) in event[3].items()):
                return None, set()
            balances.update((key, after) for key, (_, after) in event[3].items())
        ordered.extend(block)
    return ordered, ambiguous


def _order_sensitive_metrics(events, ambiguous, sale_currency=None):
    # FIFO leaves a suffix of acquisitions. A sale consumes an interval of the
    # same sequence. A tied group can have a known total cost even when its
    # individual lots cannot be ordered (e.g. two disjoint account purchases).
    acquired = disposed = 0
    sale_boundaries = []
    tied_lots = []
    mixed_exits = False
    for slot, rows in groupby(events, key=lambda event: event[1]):
        start = acquired
        prices = set()
        exit_types = set()
        for _, _, _, _, delta, side, quote in rows:
            if delta > 0:
                acquired += delta
                if slot in ambiguous:
                    prices.add((quote[0], Fraction(quote[1], delta)) if side == "BUY" and quote else None)
            elif delta < 0:
                counted_sale = side == "SELL" and (sale_currency is None or (quote and quote[0] == sale_currency))
                if slot in ambiguous:
                    exit_types.add(bool(counted_sale))
                if counted_sale:
                    if sale_boundaries and sale_boundaries[-1] == disposed:
                        sale_boundaries.pop()
                    else:
                        sale_boundaries.append(disposed)
                    sale_boundaries.append(disposed - delta)
                disposed -= delta
        if len(prices) > 1:
            tied_lots.append((start, acquired))
        mixed_exits |= len(exit_types) > 1
    remaining_uncertain = any(start < disposed < end for start, end in tied_lots)
    realized_uncertain = mixed_exits
    for start, end in tied_lots:
        boundary = bisect_right(sale_boundaries, start)
        if boundary < len(sale_boundaries) and sale_boundaries[boundary] < end:
            realized_uncertain = True
    return remaining_uncertain, realized_uncertain


def project_wallet_pnl(mint, owner, decimals, movements, *, history_complete, balance, market=None):
    """Project verified wallet-boundary movements without imputing cost or time."""
    result = {"version": 1, "basis": BASIS, "owner": owner, "mint": mint, "balance": None,
              "transactions": [], "avg_cost": None, "realized": None, "unrealized": None,
              "mark_observed_at": None, "by_quote": []}
    if not valid_pubkey(mint) or not valid_pubkey(owner) or not _decimals(decimals):
        return result
    valid = history_complete is True
    by_signature = {}
    later_debits = {}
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
        if "post_trade_outflow_raw" in row:
            debit = row["post_trade_outflow_raw"]
            delta, side, quote = event[4:]
            if (not _raw(debit) or not debit or not side or not quote or delta * (delta + debit) <= 0
                    or abs(delta + debit) > MAX_RAW):
                valid = False
                by_signature[signature] = None
                continue
            later_debits[signature] = debit
        by_signature[signature] = event
    events = sorted((event for event in by_signature.values() if event is not None),
                    key=lambda event: (event[1], event[0]))
    ordered, ambiguous = _balance_order(events) if valid else (None, set())
    if ordered is not None:
        events = ordered
    result["balance"] = _balance_snapshot(balance, events)
    if later_debits:
        # Order signatures by actual pre/post balances first. Only then split
        # the proven swap and its subsequent non-sale debit for FIFO. Keep
        # the real final account balances on the last leg of the signature.
        expanded = []
        for signature, slot, timestamp, accounts, delta, side, quote in events:
            debit = later_debits.get(signature, 0)
            if debit:
                expanded.append((signature, slot, timestamp, {}, delta + debit, side, quote))
                delta, side, quote = -debit, None, None
            expanded.append((signature, slot, timestamp, accounts, delta, side, quote))
        events = expanded
    for signature, slot, timestamp, _, delta, side, quote in events:
        if side is None:
            continue
        amount = None
        if quote is not None:
            (asset, precision), raw = quote
            amount = {"mint": asset, "denomination": _denomination(asset), "decimals": precision, "raw": str(raw)}
        result["transactions"].append({"signature": signature, "slot": slot, "block_time": timestamp,
                                       "side": side, "token_raw": str(abs(delta)), "quote": amount})

    if ordered is None:
        return result
    remaining_uncertain, realized_uncertain = (_order_sensitive_metrics(events, ambiguous)
                                                if ambiguous else (False, False))
    fifo = Asset(mint, decimals)
    sold_units = defaultdict(int)
    covered_units = defaultdict(int)
    for signature, slot, _, accounts, delta, side, quote in events:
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
                if currency is not None:
                    sold_units[currency] += -delta
                    covered_units[currency] += covered[currency]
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
    if not realized_uncertain and fifo.sold and fifo.sold == fifo.covered and len(fifo.pnl_by_quote) == 1:
        (asset, precision), value = next(iter(fifo.pnl_by_quote.items()))
        result["realized"] = _money(value / 10**precision, asset)
    # Each row refers only to sales received in this currency and remaining
    # acquisition lots paid in this currency. FIFO itself stays wallet-wide.
    remaining = defaultdict(int)
    costs = defaultdict(Fraction)
    if snapshot is not None and not remaining_uncertain:
        for lot in fifo.fifo:
            if lot.cost is not None:
                remaining[lot.quote] += lot.remaining
                costs[lot.quote] += lot.cost * lot.remaining / lot.quantity

    for currency in sorted(sold_units.keys() | remaining.keys()):
        asset, precision = currency
        row = {"mint": asset, "denomination": _denomination(asset),
               "sold_token_raw": str(sold_units[currency]),
               "remaining_token_raw": (str(remaining[currency]) if snapshot and not remaining_uncertain else None),
               "avg_cost": None, "realized": None, "unrealized": None, "mark_observed_at": None}
        if sold_units[currency] and sold_units[currency] == covered_units[currency]:
            uncertain = ambiguous and _order_sensitive_metrics(events, ambiguous, currency)[1]
            if not uncertain:
                row["realized"] = _money(fifo.pnl_by_quote[currency] / 10**precision, asset)
        if remaining[currency]:
            quantity = Fraction(remaining[currency], 10**decimals)
            cost = costs[currency] / 10**precision
            row["avg_cost"] = _money(cost / quantity, asset)
            mark = _mark(market, mint, asset, snapshot, events)
            if mark is not None:
                price, row["mark_observed_at"] = mark
                row["unrealized"] = _money(quantity * price - cost, asset)
            if remaining[currency] == fifo.quantity:
                for key in ("avg_cost", "unrealized", "mark_observed_at"):
                    result[key] = row[key]
        result["by_quote"].append(row)
    return result
