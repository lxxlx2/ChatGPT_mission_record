"""Read-only independent V1 reference for historical active market exchanges.

Input comes from independently decoded wallet originals, never from V1 events,
signals, evaluations or notifications. Only signed token quantities are summed.
A missing direct USDC amount is unknown, never a USD conversion. This reference
is for the original behavior-only V1 period, before the later admission filter.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from ..frank.parser import ParsedTransaction

from ..hashing import digest
from .policy import POLICY_SHA256, USDC, load_policy

_ACC = "FRANK_ACCUMULATION_SIGNAL"
_MULT = "FRANK_MULTIPLE_SIGNAL"


@dataclass(frozen=True)
class Exchange:
    signature: str
    mint: str
    slot: int
    at: int
    quantity: Decimal  # wallet token movement, negative for sale
    usdc: Decimal | None  # magnitude, only when directly attributable
    token_decimals: int | None = None


_WSOL = "So11111111111111111111111111111111111111112"
_QUOTES = {USDC, _WSOL,
           "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB"}
_ROUTERS = {"DF1ow4tspfHX9JwWJsAb9epbkA8hmpSEAtxXy1V27QBH",
            "proVF4pMXVaYqmy4NjniPh4pqKNfMmsihgd4wdkCX3u",
            "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4"}


def _reference_leg(row, tx, keys, counts):
    wallet = row["wallet"]
    original = tx if isinstance(tx, ParsedTransaction) else ParsedTransaction(tx)
    msg, meta = original.message, original.meta
    if msg["accountKeys"][keys.index(wallet)]["signer"] is False:
        counts["unsigned"] += 1
        return None
    if msg["accountKeys"][keys.index(wallet)]["signer"] is not True:
        raise ValueError("UNKNOWN_SIGNER")
    if meta["err"] is not None:
        counts["failed"] += 1
        return None
    accounts, delta, transfers, precision_by_mint = {}, Counter(), [], {}
    for field, sign in (("preTokenBalances", -1), ("postTokenBalances", 1)):
        found = set()
        for bal in meta[field]:
            index = bal["accountIndex"]
            if type(index) is not int or not 0 <= index < len(keys) or index in found:
                raise ValueError("INVALID_TOKEN_ACCOUNT_INDEX")
            found.add(index)
            if bal.get("owner") != wallet:
                continue
            info = bal["uiTokenAmount"]
            key = keys[bal["accountIndex"]]
            pair = bal["mint"], info["decimals"]
            mint, dp = pair
            if (type(dp) is not int or not 0 <= dp <= 255 or (mint == USDC and dp != 6)
                    or precision_by_mint.setdefault(mint, dp) != dp
                    or not isinstance(info["amount"], str) or not info["amount"].isdigit()):
                raise ValueError("INVALID_TOKEN_UNITS")
            if accounts.setdefault(key, pair) != pair:
                raise ValueError("TOKEN_ACCOUNT_REUSED")
            delta[pair[0]] += sign * Decimal(info["amount"]).scaleb(-pair[1])
    for (index, inner), ix in original.instructions:
        item = ix.get("parsed")
        if (ix.get("program") != "spl-token" or not isinstance(item, dict)
                or item.get("type") not in ("transfer", "transferChecked")):
            continue
        move = item["info"]
        source, dest = move["source"], move["destination"]
        if (source in accounts) == (dest in accounts):
            continue
        mint, precision = accounts.get(source, accounts.get(dest))
        token = move.get("tokenAmount", move)
        if move.get("mint", mint) != mint or token.get("decimals", precision) != precision:
            raise ValueError("TRANSFER_IDENTITY_CONFLICT")
        if not isinstance(token["amount"], str) or not token["amount"].isdigit():
            raise ValueError("INVALID_TRANSFER_UNITS")
        amount = Decimal(token["amount"]).scaleb(-precision)
        transfers.append((index if inner >= 0 else None, mint, -amount if source in accounts else amount))
    targets = [m for m in delta if m not in _QUOTES and delta[m]]
    if not targets:
        if any(m not in _QUOTES for _, m, _ in transfers):
            raise ValueError("UNRESOLVED_ZERO_NET_ROUTE")
        counts["no_target"] += 1
        return None
    groups = {idx for idx, m, _ in transfers if m in targets}
    if len(groups) != 1 or None in groups:
        raise ValueError("UNRESOLVED_ROUTER")
    index, = groups
    if msg["instructions"][index]["programId"] not in _ROUTERS:
        raise ValueError("UNSUPPORTED_ROUTER")
    # A simultaneous debit of a second quote currency is not a USDC price.
    if any(delta[q] for q in _QUOTES - {USDC}):
        # Closing the signer's pre-existing WSOL account can return the
        # previous inventory as native SOL. Require the exact native credit
        # and a flat WSOL transfer balance inside the route.
        closed = [ix["parsed"]["info"] for _, ix in original.instructions
                  if ix.get("program") == "spl-token" and isinstance(ix.get("parsed"), dict)
                  and ix["parsed"].get("type") == "closeAccount"]
        w = keys.index(wallet)
        if (len(closed) != 1 or closed[0]["owner"] != wallet or closed[0]["destination"] != wallet
                or accounts.get(closed[0]["account"]) != (_WSOL, 9)
                or meta["postBalances"][keys.index(closed[0]["account"])] != 0
                or any(delta[q] for q in _QUOTES - {USDC, _WSOL})
                or delta[_WSOL] >= 0 or sum(v for _, q, v in transfers if q == _WSOL)
                or meta["postBalances"][w] - meta["preBalances"][w] != -delta[_WSOL].scaleb(9)):
            raise ValueError("UNRESOLVED_MIXED_QUOTES")
        counts["closed_wsol_refund"] += 1
    terminal = []
    for mint in targets:
        movements = [a for _, m, a in transfers if m == mint]
        if not movements or delta[mint] * sum(movements) <= 0:
            raise ValueError("INCONSISTENT_TARGET")
        # Token-2022 credits may be reduced in transit. The V1 position is
        # the observed post-minus-pre delta, never the larger gross transfer.
        if delta[mint] != sum(movements):
            if not 0 < delta[mint] < sum(movements):
                raise ValueError("INCONSISTENT_TARGET_UNITS")
            counts["net_credit_below_transfer"] += 1
        if min(movements) < 0 < max(movements):
            if not (delta[mint] > 0 and sum(movements) == delta[mint]):
                raise ValueError("UNRESOLVED_MIXED_ROUTE")
            # Retained bridge dust is not a second independently priced buy.
            counts["retained_bridge"] += 1
        else:
            terminal.append(mint)
    if len(terminal) != 1:
        raise ValueError("UNRESOLVED_MULTIPLE_TERMINALS")
    mint, = terminal
    units = delta[mint]
    inner = sum(v for i, m, v in transfers if i == index and m == USDC)
    outside = [v for i, m, v in transfers if i != index and m == USDC]
    if not inner and not delta[USDC] and units < 0 and keys[0] == wallet and (
            meta["postBalances"][0] > meta["preBalances"][0]):
        counts["native_sale"] += 1
        amount = None
    elif (units * inner < 0 and units * delta[USDC] < 0 and inner + sum(outside) == delta[USDC]
          and all(x <= 0 for x in outside)):
        # V1 uses wallet net USDC, not a current USD conversion or pro-rated fee.
        amount = abs(delta[USDC]) if len(targets) == 1 else None
    else:
        raise ValueError("UNRESOLVED_QUOTE")
    counts["buys" if units > 0 else "sales"] += 1
    return Exchange(row["sig"], mint, row["slot"], row["at"], units, amount, precision_by_mint[mint])


def _tick(at):
    return at - (at - 29 * 60) % 3600


def _amount(buys):
    return sum((b.usdc for b in buys if b.usdc is not None), Decimal(0))


def _episode(legs, policy, through):
    """Evaluate independent prefix windows. The scheduler fires before a tied trade."""
    acc, mult = policy["mapping"][_ACC], policy["mapping"][_MULT]
    first = legs[0]
    episode = digest(dict(policy=policy["policy_id"], person="frank", mint=first.mint,
                          first_buy=first.signature))
    # Reconstruct inventory from signed deltas; no production state transitions.
    balances = [Decimal(0)]
    for leg in legs:
        balances.append(balances[-1] + leg.quantity)
    emitted = set()
    buys = []
    watch = t0 = None
    hft = False
    for n, leg in enumerate(legs, 1):
        if balances[n] <= 0:
            break
        history = legs[:n]
        if leg.quantity > 0:
            buys.append(leg)
            threshold = [b for b in buys if b.at >= leg.at - mult["t0_window_seconds"]]
            if t0 is None and (
                (len(threshold) >= mult["t0_repeated_buy_count"]
                 and _amount(threshold) >= Decimal(mult["t0_repeated_amount_min"]))
                or any(b.usdc is not None and b.usdc >= Decimal(mult["t0_large_buy_min"])
                       for b in threshold[:-1])
            ):
                t0 = leg.at
        hft |= sum(x.at >= leg.at - mult["hft_window_seconds"] for x in history) >= mult["hft_swaps_min"]
        end = min(legs[n].at if n < len(legs) else through, leg.at + mult["stale_after_seconds"])
        for at in (leg.at, *range(_tick(leg.at) + 3600, end + 1, 3600)):
            rolling = [b for b in buys if b.at >= at - acc["window_seconds"]]
            recent = [x for x in history if x.at >= at - mult["net_buy_window_seconds"]]
            sold = [x.at for x in recent if x.quantity < 0]
            # Include the inventory carried into the distribution window.
            start = sum(x.at < at - mult["distribution_window_seconds"] for x in history)
            peak = max(balances[start:n + 1])
            latest = buys[-1]
            persist = mult["persistence"]["B"]
            gates = {
                "accumulation": len(rolling) >= acc["count_min"]
                                and _amount(rolling) >= Decimal(acc["quote_quantity_min"]),
                "meaningful": t0 is not None and _amount(buys) >= Decimal(mult["cumulative_amount_min"]),
                "persistent": watch == _tick(at) - 3600 or (
                    len(buys) >= persist["buy_count_min"]
                    and latest.at - first.at >= persist["buy_span_seconds_min"]),
                "retained": balances[n] >= max(balances[:n+1]) * Decimal(mult["retention_ratio_min"])
                            or sum(x.quantity for x in recent) > 0,
                "distribution_ok": peak - balances[n] <= peak * Decimal(mult["distribution_drop_ratio_gt"])
                                   or bool(sold and latest.at > max(sold)),
                "not_hft": not hft,
                "fresh": (t0 is not None and at - t0 <= mult["stale_after_seconds"])
                         or at - latest.at <= mult["fresh_buy_window_seconds"],
            }
            stages = []
            if gates["accumulation"] and _ACC not in emitted:
                stages.append((_ACC, "PRECONFIRM", ["local"]))
                emitted.add(_ACC)
            if (_ACC in emitted and _MULT not in emitted
                    and all(value for key, value in gates.items() if key != "accumulation")):
                stages.append((_MULT, "SUSPECTED_CONVICTION", ["local", "gmail"]))
                emitted.add(_MULT)
            if at != leg.at:
                hour = [x for x in history if x.at >= at - 3600]
                watch = at if (
                    not hft and sum(x.quantity > 0 for x in hour) >= 2
                    and all(x.usdc is not None for x in hour)
                    and sum(x.usdc if x.quantity > 0 else -x.usdc for x in hour) > 0
                ) else None
            for kind, stage, channels in stages:
                key = dict(policy_id=policy["policy_id"], policy_hash=POLICY_SHA256,
                           person_id="frank", mint=first.mint, episode_id=episode,
                           signal_type=kind, stage=stage)
                amounts = {}
                if first.token_decimals is not None:
                    def raw(value):
                        return str(int(value.scaleb(first.token_decimals)))
                    amounts = dict(latest_buy=str(latest.quantity), latest_quote_amount=str(latest.usdc)
                                   if latest.usdc is not None else None, last_buy_at=latest.at,
                                   gross_token_bought=raw(sum(b.quantity for b in buys)),
                                   gross_token_sold=raw(sum((-x.quantity for x in history if x.quantity < 0), Decimal(0))),
                                   current_token_position=raw(balances[n]))
                yield dict(**key, **amounts, signal_id=digest(key), channels=channels, triggered_at=at,
                           triggering_signature=leg.signature, latest_trade_signature=leg.signature,
                           latest_buy_signature=latest.signature, first_buy_at=first.at,
                           buy_count=len(buys), sell_count=n-len(buys), known_usdc=str(_amount(buys)),
                           current_token_quantity=str(balances[n]))


def predict_signals(exchanges, *, policy_path, through):
    """Expect one final net economic leg per signature/mint, not router hops."""
    policy = load_policy(policy_path)
    if type(through) is not int or through < 0:
        raise ValueError("INVALID_REPLAY_HORIZON")
    by_mint = defaultdict(list)
    seen = set()
    for exchange in exchanges:
        if (type(exchange.slot) is not int or exchange.slot < 0 or type(exchange.at) is not int
                or not 0 <= exchange.at <= through or not exchange.signature or not exchange.mint
                or not exchange.quantity.is_finite() or not exchange.quantity
                or (exchange.usdc is not None and (not exchange.usdc.is_finite() or exchange.usdc <= 0))):
            raise ValueError("INVALID_REFERENCE_EXCHANGE")
        key = (exchange.signature, exchange.mint)
        if key in seen:
            raise ValueError("UNRESOLVED_OR_DUPLICATE_EXCHANGE")
        seen.add(key)
        by_mint[exchange.mint].append(exchange)
    predicted = []
    for group in by_mint.values():
        if (len({e.token_decimals for e in group}) != 1
                or any(e.token_decimals is not None and (type(e.token_decimals) is not int
                       or not 0 <= e.token_decimals <= 255 or e.quantity.scaleb(e.token_decimals) % 1)
                       for e in group)):
            raise ValueError("INCONSISTENT_TOKEN_SCALE")
        group.sort(key=lambda e: e.slot)
        if any(left.slot == right.slot or left.at > right.at for left, right in zip(group, group[1:])):
            raise ValueError("UNRESOLVED_EVENT_ORDER")
        episode = []
        balance = Decimal(0)
        for exchange in group:
            if not episode and exchange.quantity < 0:
                continue
            episode.append(exchange)
            balance += exchange.quantity
            if balance <= 0:
                predicted.extend(_episode(episode, policy, through))
                episode, balance = [], Decimal(0)
        if episode:
            predicted.extend(_episode(episode, policy, through))
    return sorted(predicted, key=lambda x: (x["triggered_at"], x["signal_id"]))

def replay_window(reference, archive_root, legacy_archive_root):
    """Evaluate the frozen single-target V1 profile from the supplied original window only."""
    from ..mission_control.archived_wallet_facts import _bound_transaction

    if (reference["person_id"] != "frank" or reference.get("policy_sha256") != POLICY_SHA256
            or not reference["transactions"] or archive_root is None):
        raise ValueError("V1_POLICY_AND_ORIGINALS_REQUIRED")
    events, counts, through = [], Counter(), 0
    for event in reference["transactions"]:
        row = dict(sig=event["signature"], wallet=reference["wallet"], slot=event["slot"],
                   at=event["block_time"], raw_sha256=event["raw_sha256"])
        original, _ = _bound_transaction(archive_root, row, legacy_archive_root)
        through = max(through, row["at"])
        leg = _reference_leg(row, original, original.names, counts)
        if leg is not None:
            events.append(leg)
    policy = Path(__file__).resolve().parents[2] / "config/frank_local_signal_v1.json"
    return predict_signals(events, policy_path=policy, through=through)
