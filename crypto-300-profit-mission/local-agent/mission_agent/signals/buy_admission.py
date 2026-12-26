"""Local, explicit asset qualification and conservative buy admission.

No symbol, venue, quote mint or classifier verdict alone establishes Meme identity.
Unknown, conflicting and explicitly excluded records fail closed.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import time

from ..meme.holder_ranks import valid_pubkey
from ..frank.parser import DEX_PROGRAMS, WSOL
from .classifier import QUOTE_MINTS, USDT, independent_swap_order, transaction_market_trades
from .policy import BUY_DELIVERY_MAX_AGE_SECONDS, USDC
from .reconciliation import _base58_size
from .runtime_io import parse_unique_json, read_regular_file_bytes

# Independently documented non-Meme asset identities. Match the complete mint,
# never a ticker; a local positive label cannot override known exclusion.
# https://learn.backpack.exchange/blog/backpack-token-ticker-bp
BACKPACK_MINT = "BPxxfRCXkUVhig4HS1Lh7kZqV6SPJhzfEk4x6fVBjPCy"
EXCLUDED_MINTS = QUOTE_MINTS | {BACKPACK_MINT}


def exact_mint(mint):
    return valid_pubkey(mint)

@dataclass(frozen=True)
class Asset:
    status: str
    source: str
    observed_at: int
    name: str | None


def qualification(path, as_of, *, sha256=None):
    """Read trusted local observations, never fetch or infer qualification."""
    payload = read_regular_file_bytes(
        path,
        max_bytes=1_048_576,
        nofollow=False,
        file_error=(ValueError, "QUALIFICATION_FILE_REQUIRED"),
        size_error=(ValueError, "QUALIFICATION_TOO_LARGE"),
    )
    if sha256 is not None and hashlib.sha256(payload).hexdigest() != sha256:
        raise ValueError("QUALIFICATION_SHA256_MISMATCH")

    doc = parse_unique_json(
        payload,
        require_dict=False,
        duplicate_error=(ValueError, "DUPLICATE_QUALIFICATION_KEY"),
        invalid_error=(ValueError, "INVALID_QUALIFICATION"),
    )
    if (not isinstance(doc, dict) or type(doc.get("version")) is not int or doc["version"] != 1
            or not isinstance(doc.get("records"), list)):
        raise ValueError("INVALID_QUALIFICATION")
    result = {}
    for r in doc["records"]:
        if not isinstance(r, dict) or r.get("chain") != "solana" or not exact_mint(r.get("mint")):
            raise ValueError("INVALID_ASSET_IDENTITY")
        status, source, at = r.get("status"), r.get("source"), r.get("observed_at")
        name = r.get("name")
        if (status not in ("VERIFIED_MEME", "EXCLUDED", "PENDING")
                or not isinstance(source, str) or not 1 <= len(source.strip()) <= 512
                or type(at) is not int or not 0 < at <= as_of
                or (name is not None and (not isinstance(name, str) or not 1 <= len(name.strip()) <= 80))):
            raise ValueError("INVALID_ASSET_QUALIFICATION")
        mint = r["mint"]
        if mint in result:
            raise ValueError("DUPLICATE_ASSET_QUALIFICATION")
        result[mint] = Asset(status, source.strip(), at, name.strip() if name else None)
    return result


MEME_SCOPE_BLOCKED = "MEME_SCOPE_BLOCKED"


def qualification_path(path=None, *, default=None):
    configured = path or os.environ.get("FRANK_BUY_QUALIFICATIONS_PATH") or default
    return Path(configured) if configured else None


def effective_qualification(manual_path, category_path, as_of, *, scanner_db=None, auto_mint=None,
                            dashboard_receipts=None):
    """Apply explicit local manual choices over validated category receipts."""
    from .category_evidence import read_category_evidence

    receipts = read_category_evidence(category_path, as_of)
    if dashboard_receipts:
        # Historical supplements are supplied by the read-only projection only.
        from .category_evidence import merge_category_assets
        merge_category_assets(receipts, dashboard_receipts)
    if scanner_db is not None:
        from .category_evidence import merge_category_assets, read_scanner_category_evidence

        receipts = merge_category_assets(receipts, read_scanner_category_evidence(scanner_db, as_of, mint=auto_mint))
    try:
        if manual_path is None:
            raise FileNotFoundError("MANUAL_QUALIFICATION_UNAVAILABLE")
        receipts.update(qualification(manual_path, as_of))
    except FileNotFoundError:
        if not receipts:
            raise
    return receipts


class BuyDeliveryGate:
    """Local evidence required for a new Frank notification."""

    def __init__(self, path=None, *, clock=time.time, category_evidence_path=None):
        self.path = qualification_path(path)
        # Existing deployments must opt in explicitly; no source is fetched here.
        self.category_evidence_path = Path(category_evidence_path) if category_evidence_path is not None else None
        self.clock = clock

    def block_reason(self, db, signal):
        return self.assess(db, signal, for_delivery=True)[1]

    def assess(self, db, signal, *, for_delivery=False):
        if not isinstance(signal, dict):
            return None, "TRIGGER_IS_NOT_PROVEN_BUY"
        if signal.get("delivery_mode") != "LIVE" or signal.get("delivery_forbidden"):
            return None, "HISTORICAL_DELIVERY_FORBIDDEN"
        if signal.get("person_id") != "frank":
            return None, "NOT_FRANK_BUY"
        mint = signal.get("mint")
        if not exact_mint(mint):
            return None, "INVALID_SOLANA_MINT"
        if mint in EXCLUDED_MINTS:
            return None, "EXCLUDED_NON_MEME_MINT"
        signature = signal.get("triggering_signature")
        if (not _base58_size(signature, 64)
                or signature != signal.get("latest_trade_signature")
                or signature != signal.get("latest_buy_signature")):
            return None, "TRIGGER_IS_NOT_PROVEN_BUY"
        as_of = int(self.clock())
        try:
            assets = effective_qualification(self.path, self.category_evidence_path, as_of, scanner_db=db, auto_mint=mint)
        except (OSError, ValueError, RecursionError):
            return None, "MEME_QUALIFICATION_UNAVAILABLE"
        asset = assets.get(mint)
        if not asset or asset.status != "VERIFIED_MEME":
            return None, ("MEME_QUALIFICATION_EXCLUDED" if asset and asset.status == "EXCLUDED"
                          else "MEME_QUALIFICATION_UNPROVEN")

        rows = db.execute(
            "SELECT wallet, signature, slot, block_time, raw_hash, body FROM signatures "
            "WHERE person_id = ? AND signature = ? LIMIT 2", ("frank", signature),
        ).fetchall()
        if len(rows) == 1:
            row = rows[0]
            try:
                evidence = json.loads(row["body"])
            except (TypeError, ValueError):
                evidence = None
            fact = admit_buy(evidence, assets, wallet=row["wallet"], signature=row["signature"],
                             slot=row["slot"], block_time=row["block_time"], raw_hash=row["raw_hash"], mint=mint)
            if fact:
                frozen = signal.get("verified_buy")
                trigger = signal.get("triggered_at")
                if for_delivery and frozen is None:
                    # With no enqueue-time proof, a newly observed classification
                    # must not turn an old pending signal into a new notification.
                    if type(trigger) is not int or trigger <= 0:
                        return None, "LEGACY_SIGNAL_TRIGGER_TIME_UNVERIFIED"
                    if asset.observed_at > trigger:
                        return None, "LEGACY_QUALIFICATION_OBSERVED_LATE"
                if frozen is not None and (
                    not isinstance(frozen, dict)
                    or any(frozen.get(key) != value for key, value in fact.items() if key != "name")
                ):
                    return None, "FROZEN_BUY_FACT_CONFLICT"
                stage = signal.get("signal_type")
                if not isinstance(stage, str) or type(trigger) is not int or not fact["at"] <= trigger <= as_of:
                    return None, "BUY_NOTIFICATION_TIME_UNVERIFIED"
                max_age = BUY_DELIVERY_MAX_AGE_SECONDS.get(stage)
                if max_age is None:
                    return None, "BUY_NOTIFICATION_TIME_UNVERIFIED"
                if as_of - fact["at"] > max_age:
                    return None, "BUY_NOTIFICATION_EXPIRED"
                return fact, None
        return None, "TRIGGER_IS_NOT_PROVEN_BUY"


def _units(raw, decimals):
    if (not isinstance(raw, str) or not re.fullmatch(r"[1-9][0-9]{0,29}", raw)
            or type(decimals) is not int or not 0 <= decimals <= 255):
        return None
    if not decimals:
        return raw
    raw = raw.zfill(decimals + 1)
    fraction = raw[-decimals:].rstrip("0")
    return raw[:-decimals] + ("." + fraction if fraction else "")


def _wallet_balances(evidence, mint, decimals):
    """Check each owned balance before using a net change, including zero."""
    rows = evidence.get("token_balance_deltas")
    if not isinstance(rows, list) or not exact_mint(evidence.get("wallet")):
        return None
    indices = Counter(row.get("account_index") for row in rows
                      if isinstance(row, dict) and type(row.get("account_index")) is int)
    balances = []
    for row in rows:
        if not isinstance(row, dict) or not exact_mint(row.get("mint")):
            return None
        if row["mint"] != mint:
            continue
        owned = row.get("owner") == evidence["wallet"]
        if row.get("wallet_owned") is not owned:
            return None
        if not owned:
            continue
        index = row.get("account_index")
        before, after = row.get("pre_amount"), row.get("post_amount")
        if (type(index) is not int or index < 0 or indices[index] != 1
                or type(row.get("decimals")) is not int or row["decimals"] != decimals
                or any(not isinstance(n, str) or not re.fullmatch(r"[0-9]{1,30}", n) for n in (before, after))
                or row.get("delta") != str(int(after) - int(before))):
            return None
        balances.append((int(before), int(after)))
    return balances


def single_buy_balance_matches(event, trade):
    """Keep the late single-buy check separate from historical legacy admission."""
    balances = _wallet_balances(event["evidence"], trade["mint"], trade["token_decimals"])
    return bool(balances) and sum(post - pre for pre, post in balances) == int(trade["token_amount_raw"])


def _mixed_balance_matches(event, mint, decimals):
    """Reconcile one asset across all signed legs, preserving gross swaps.

    Archived balances have indices, not account addresses. Group transfers by
    wallet address and match the resulting balance changes with multiplicity.
    """
    evidence = event["evidence"]
    balances = _wallet_balances(evidence, mint, decimals)
    if balances is None:
        return False
    quote = mint in QUOTE_MINTS
    transfers = {flow["instruction"]: flow for flow in evidence["wallet_token_transfer_flows"]}
    targets, payments = {}, defaultdict(list)
    for leg in event["trade_legs"]:
        ref = leg["instruction_evidence"]["payment_transfer" if quote else "target_transfer"]
        flow = transfers[ref]
        if flow["mint"] != mint:
            continue
        incoming = flow["direction"] == "IN"
        account = flow.get("destination" if incoming else "source")
        if not exact_mint(account) or type(flow["decimals"]) is not int or flow["decimals"] != decimals:
            return False
        if quote:
            delta = ("" if incoming else "-") + flow["raw_amount"]
            payments[account].append({"instruction": ref, "scope": "inner", "delta": delta})
        else:
            before, after = int(leg["referenced_pre_raw"]), int(leg["referenced_post_raw"])
            opening, current = targets.get(account, (before, before))
            if current != before:
                return False
            targets[account] = (opening, after)
    if not quote:
        observed, expected = Counter(balances), Counter(targets.values())
        return bool(targets) and not (expected - observed) and all(a == b for a, b in observed - expected)
    return _quote_balances_match(evidence, mint, balances, payments)


def _quote_balances_match(evidence, mint, balances, payments):
    """Remove separately proven temporary accounts before matching balances."""
    if mint == WSOL:
        transient = evidence.get("decoded_transient_token_flows")
        closed = evidence.get("closed_token_accounts")
        if not isinstance(transient, list) or not isinstance(closed, list):
            return False
        for row in transient:
            address = row.get("account") if isinstance(row, dict) else None
            if (not exact_mint(address) or address not in payments or row.get("mint") != WSOL
                    or row.get("owner") != evidence["wallet"] or type(row.get("decimals")) is not int
                    or row["decimals"] != 9
                    or not any(isinstance(c, dict) and c.get("account") == address
                               and c.get("owner") == c.get("destination") == evidence["wallet"] for c in closed)):
                return False
            refs = payments.pop(address)
            archived = row.get("transfer_refs")
            if (not isinstance(archived, list) or len(archived) != len(refs)
                    or any(ref not in archived for ref in refs)
                    or row.get("net_transfer_raw") != str(sum(int(r["delta"]) for r in refs))):
                return False
    # Reusing a quote account can leave a tiny or zero net change. Match
    # accounts with the same net by the opening balance their debits require.
    available, required = defaultdict(list), defaultdict(list)
    for pre, post in balances:
        available[post - pre].append(pre)
    for refs in payments.values():
        change = opening = 0
        for ref in refs:
            change += int(ref["delta"])
            opening = max(opening, -change)
        required[change].append(opening)
    for change in available.keys() | required.keys():
        funds, needs = available[change], required[change]
        if len(funds) < len(needs) or (change and len(funds) != len(needs)):
            return False
        if any(fund < need for fund, need in zip(sorted(funds, reverse=True), sorted(needs, reverse=True))):
            return False
    return True


def _bound_trade(event, trade):
    if not trade or not _mixed_balance_matches(event, trade["mint"], trade["token_decimals"]):
        return None
    asset = trade["quote_asset"]
    quote = WSOL if asset == "SOL" else asset
    if (trade["quote_decimals"] != (9 if quote == WSOL else 6)
            or not _mixed_balance_matches(event, quote, trade["quote_decimals"])):
        return {**trade, "quote_amount_raw": None, "quote_asset": None, "quote_legs": [],
                "amount_predicate": "UNDETERMINED", "amount_predicate_reason": "QUOTE_BALANCE_UNVERIFIED"}
    return trade


def _verified_trade_legs(event):
    """Match each indexed swap to its signed debit and corresponding credit.

    This validates the archived leg layout, independently of any subsequent
    position resolution. The caller still binds the event to the raw signature.
    """
    legs, evidence = event.get("trade_legs"), event.get("evidence")
    if (event.get("trade") is not None or not isinstance(legs, list) or len(legs) < 2
            or not isinstance(evidence, dict) or evidence.get("wallet") != event.get("wallet")):
        return None
    flows = evidence.get("wallet_token_transfer_flows")
    authorities = evidence.get("inner_instruction_authority_evidence")
    programs = evidence.get("program_ids")
    if (not isinstance(flows, list) or len(flows) != 2 * len(legs)
            or not isinstance(authorities, list) or not isinstance(programs, list)):
        return None
    debits = {entry["instruction"] for entry in authorities
              if isinstance(entry, dict) and isinstance(entry.get("instruction"), str)
              and entry.get("matches_wallet") is True and entry.get("account") == event.get("wallet")
              and entry.get("field") in ("authority", "owner")}
    transfers = {}
    for flow in flows:
        if not isinstance(flow, dict) or flow.get("scope") != "inner":
            return None
        outer, inner, ref = flow.get("outer_index"), flow.get("inner_index"), flow.get("instruction")
        if (type(outer) is not int or type(inner) is not int or min(outer, inner) < 0
                or ref != f"{outer}:{inner}" or ref in transfers):
            return None
        transfers[ref] = (outer, flow.get("direction"), flow.get("mint"),
                          flow.get("raw_amount"), flow.get("decimals"))
    indices = {}
    for leg in legs:
        if not isinstance(leg, dict) or leg.get("direction") not in ("BUY", "SELL"):
            return None
        index, proof = leg.get("leg_index"), leg.get("instruction_evidence")
        mint, side = leg.get("mint"), leg["direction"]
        if (type(index) is not int or index < 0 or index in indices or not isinstance(proof, dict)
                or not isinstance(proof.get("program"), str) or proof["program"] not in DEX_PROGRAMS
                or proof["program"] not in programs or not exact_mint(mint) or mint in QUOTE_MINTS
                or (indices and index <= next(reversed(indices)))):
            return None
        token, quote = leg.get("token_amount_raw"), leg.get("quote_amount_raw")
        asset = leg.get("quote_asset")
        if asset not in ("SOL", USDC, USDT):
            return None
        currency = WSOL if asset == "SOL" else asset
        decimals = leg.get("quote_decimals")
        buying = side == "BUY"
        before, after = leg.get("referenced_pre_raw"), leg.get("referenced_post_raw")
        if (not _units(token, leg.get("token_decimals")) or not _units(quote, leg.get("quote_decimals"))
                or any(not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,30}", value)
                       for value in (before, after))
                or int(after) - int(before) != (1 if buying else -1) * int(token)
                or leg.get("quote_legs") != [{"asset": asset, "decimals": decimals,
                                               "raw_delta": ("-" if buying else "") + quote}]
                or leg.get("route_amount_semantics") != "DIRECT_OR_SINGLE_TARGET_QUOTE"
                or leg.get("route_intermediate_evidence_status") != "NO_INTERMEDIATE_TRANSFER_OBSERVED"
                or leg.get("route_intermediate_assets") != []):
            return None
        target, payment = proof.get("target_transfer"), proof.get("payment_transfer")
        if (not isinstance(target, str) or not isinstance(payment, str)
                or (payment if buying else target) not in debits
                or transfers.get(target) != (index, "IN" if buying else "OUT", mint, token, leg["token_decimals"])
                or transfers.get(payment) != (index, "OUT" if buying else "IN", currency, quote, decimals)):
            return None
        indices[index] = leg
    return indices if independent_swap_order(legs, flows) else None


def proven_trade_leg(event, mint, leg_index, direction):
    """Return one bound multi-swap leg after the caller verifies signed_swap_evidence."""
    if not isinstance(event, dict) or type(leg_index) is not int:
        return None
    leg = (_verified_trade_legs(event) or {}).get(leg_index)
    return _bound_trade(event, leg) if leg and leg["mint"] == mint and leg["direction"] == direction else None


def _buy_trade(event, mint, leg_index):
    if event.get("trade_legs") is None:
        trade = event.get("trade")
        return trade if leg_index is None and isinstance(trade, dict) else None
    if leg_index is not None:
        return proven_trade_leg(event, mint, leg_index, "BUY")
    if not _verified_trade_legs(event):
        return None
    trade = next((leg for leg in transaction_market_trades(event)
                  if leg["mint"] == mint and leg["direction"] == "BUY"), None)
    return _bound_trade(event, trade)


def signed_swap_evidence(event, *, wallet, signature, slot, block_time, raw_hash):
    """Require a successful signed DEX action bound to the indexed transaction."""
    if not isinstance(event, dict) or event.get("classification") != "ACTIVE_TRADE":
        return False
    evidence = event.get("evidence")
    if (not isinstance(evidence, dict) or not exact_mint(wallet) or not _base58_size(signature, 64)
            or type(slot) is not int or slot < 0 or type(block_time) is not int
            or not 0 < block_time <= 4_000_000_000 or not isinstance(raw_hash, str)
            or not re.fullmatch(r"[0-9a-f]{64}", raw_hash)
            or any(row.get(k) != v for row in (event, evidence)
                   for k, v in (("wallet", wallet), ("signature", signature), ("slot", slot), ("block_time", block_time)))
            or evidence.get("raw_transaction_sha256") != raw_hash
            or evidence.get("tx_err", False) is not None
            or event.get("frank_is_signer") is not True or evidence.get("wallet_is_signer") is not True
            or evidence.get("mechanical_classification") != "ACTIVE_SWAP_LIKE"):
        return False
    proof = evidence.get("classification_evidence")
    return isinstance(proof, dict) and all(proof.get(k) is True for k in
            ("dex_program_interaction", "swap_instruction_evidence", "opposing_economic_flows"))


def _matches_receipt(trade):
    before, after = trade.get("referenced_pre_raw"), trade.get("referenced_post_raw")
    return (isinstance(before, str) and isinstance(after, str)
            and re.fullmatch(r"[0-9]{1,30}", before) and re.fullmatch(r"[0-9]{1,30}", after)
            and int(after) - int(before) == int(trade["token_amount_raw"]))


_AUXILIARY_BUY = "SIGNED_DEX_SWAP_SINGLE_TARGET_PRIMARY_QUOTE_WITH_AUXILIARY_LEGS"


def _auxiliary_receipt(event, trade, primary):
    """One wallet debit, one acquired target and additional quote credits.

    The credit may be an intermediate unwrap. It does not establish a second
    payment or prove how much of the primary debit paid for this token.
    """
    details, legs = event.get("classification_details"), trade.get("quote_legs")
    if (event.get("classification_reason") != _AUXILIARY_BUY
            or event.get("trade_legs") is not None or not isinstance(details, dict)
            or not isinstance(legs, list) or not 2 <= len(legs) <= 3 or not _matches_receipt(trade)
            or details.get("target_assets") != [trade["mint"]]):
        return False
    quote = {"SOL": WSOL, USDC: USDC, USDT: USDT}
    if details.get("opposing_quote_assets") != [quote[primary["asset"]]]:
        return False
    expected = {trade["mint"]: (trade["token_amount_raw"], trade["token_decimals"])}
    for leg in legs:
        if not isinstance(leg, dict) or leg.get("asset") not in ("SOL", USDC, USDT):
            return False
        asset, decimals = quote[leg["asset"]], leg.get("decimals")
        if (asset in expected or type(decimals) is not int or decimals != (9 if asset == WSOL else 6)
                or (leg != primary and not _units(leg.get("raw_delta"), decimals))):
            return False
        expected[asset] = (leg["raw_delta"], decimals)
    changed = details.get("changed_assets")
    return (primary in legs and isinstance(changed, list) and len(changed) == len(expected)
            and changed == [{"mint": asset, "delta": delta, "decimals": decimals}
                            for asset, (delta, decimals) in sorted(expected.items())])


def prove_buy(event, *, wallet, signature, slot, block_time, raw_hash, mint, allow_unpriced=False, leg_index=None):
    """Bind an active buy to the archived wallet event before applying category evidence."""
    if mint in EXCLUDED_MINTS or not exact_mint(mint):
        return None
    if not signed_swap_evidence(event, wallet=wallet, signature=signature, slot=slot,
                                block_time=block_time, raw_hash=raw_hash):
        return None
    trade = _buy_trade(event, mint, leg_index)
    if not isinstance(trade, dict) or trade.get("mint") != mint or trade.get("direction") != "BUY":
        return None
    tokens = _units(trade.get("token_amount_raw"), trade.get("token_decimals"))
    quote_raw, quote_decimals = trade.get("quote_amount_raw"), trade.get("quote_decimals")
    paid = _units(quote_raw, quote_decimals)
    currency = trade.get("quote_asset")
    legs = trade.get("quote_legs")
    if tokens is None:
        return None
    if event.get("trade_legs") and quote_raw is None:
        if not allow_unpriced:
            return None
    else:
        if paid is None or currency not in ("SOL", USDC, USDT):
            return None
        primary = {"asset": currency, "raw_delta": "-" + quote_raw, "decimals": quote_decimals}
        if legs != [primary] or event.get("classification_reason") == _AUXILIARY_BUY:
            if not allow_unpriced or not _auxiliary_receipt(event, trade, primary):
                return None
            paid, currency = None, None
    route_evidence = trade.get("route_intermediate_evidence_status")
    route_amount = trade.get("route_amount_semantics")
    if route_evidence != "NO_INTERMEDIATE_TRANSFER_OBSERVED" or route_amount != "DIRECT_OR_SINGLE_TARGET_QUOTE":
        # A routed swap may prove the wallet's single final receipt while its
        # total outflow cannot be attributed to the target. Only the read-only
        # buy page can show that receipt without attaching an amount paid.
        intermediates = trade.get("route_intermediate_assets")
        if (not allow_unpriced or route_evidence != "UNVERIFIED"
                or route_amount != "GROSS_QUOTE_OUT_NOT_EXACT_FINAL_TARGET_COST"
                or not isinstance(intermediates, list) or not intermediates
                or not _matches_receipt(trade)):
            return None
        paid, currency = None, None
    fact = {"mint": mint, "signature": signature, "slot": slot, "at": block_time,
            "quantity": tokens, "paid": paid, "currency": {USDC: "USDC", USDT: "USDT"}.get(currency, currency)}
    if trade.get("leg_indices"):
        fact["leg_indices"] = trade["leg_indices"]
    elif type(trade.get("leg_index")) is int:
        fact["leg_index"] = trade["leg_index"]
    return fact


def admit_buy(event, assets, *, wallet, signature, slot, block_time, raw_hash, mint, allow_unpriced=False, leg_index=None):
    """Return only qualified facts bound to this classified, archived wallet event."""
    asset = assets.get(mint)
    if not asset or asset.status != "VERIFIED_MEME":
        return None
    fact = prove_buy(event, wallet=wallet, signature=signature, slot=slot, block_time=block_time,
                     raw_hash=raw_hash, mint=mint, allow_unpriced=allow_unpriced, leg_index=leg_index)
    return {**fact, "name": asset.name} if fact is not None else None


def needs_archive_replay(event, identity, *, direction="BUY"):
    if not isinstance(event, dict) or event.get("classification") != "ACTIVE_TRADE":
        return False
    trade, evidence = event.get("trade"), event.get("evidence")
    return (
        isinstance(trade, dict) and isinstance(evidence, dict)
        and identity["mint"] not in EXCLUDED_MINTS
        and trade.get("mint") == identity["mint"] and trade.get("direction") == direction
        and event.get("frank_is_signer") is True and evidence.get("wallet_is_signer") is True
        and evidence.get("raw_transaction_sha256") == identity["raw_hash"]
        and all(source.get(key) == identity[key] for source in (event, evidence)
                for key in ("wallet", "signature", "slot", "block_time"))
        and not {"quote_legs", "route_amount_semantics", "route_intermediate_evidence_status"} & trade.keys()
    )
