"""Read-only independent V1 reference for historical active market exchanges.

Input comes from independently decoded wallet originals, never from V1 events,
signals, evaluations or notifications. Only signed token quantities are summed.
A missing direct USDC amount is unknown, never a USD conversion. This reference
is for the original behavior-only V1 period, before the later admission filter.
"""
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from ..hashing import digest
from .policy import POLICY_SHA256, load_policy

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
                yield dict(**key, signal_id=digest(key), channels=channels, triggered_at=at,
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
