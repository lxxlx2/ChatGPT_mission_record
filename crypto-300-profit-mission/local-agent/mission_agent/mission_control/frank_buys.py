"""Read-only Frank buys over the existing signed trade ledger."""
import base64
from contextlib import closing
from decimal import Decimal, InvalidOperation, localcontext
import hashlib
from fractions import Fraction
from heapq import merge
import json
import re
import sqlite3

from .archived_wallet_facts import read_archived_trade
from .frank_category_index import read_index
from .frank_route_sale import prove_route_sale
from .frank_swap_amounts import has_external_target_transfer, has_external_quote_transfer, prove_swap_amounts
from .wallet_activity import connect
from .wallet_activity_paging import _source
from ..meme.market_parity import number
from ..signals.buy_admission import (
    EXCLUDED_MINTS, _units, effective_qualification, exact_mint, needs_archive_replay, prove_buy,
    proven_trade_leg, qualification, signed_swap_evidence,
)
from ..signals.category_evidence import _CONFLICT, merge_category_assets
from ..signals.classifier import USDT, event_trades
from ..signals.historical_usd_tick import observe_usd_tick
from ..signals.person_scope import PersonWalletScope
from ..signals.policy import USDC
from ..signals.runtime_io import parse_unique_json, read_regular_file_bytes
from ..signals.route_buy import QUOTE_UNITS, route_buy


_TRADE_IDENTITY = ("wallet", "signature", "slot", "block_time", "raw_hash", "mint")
_QUOTE_ASSET = {"SOL": "SOL", "USDC": USDC, "USDT": USDT}
_QUOTE_SYMBOL = {asset: symbol for symbol, asset in _QUOTE_ASSET.items()}
_QUOTE_DECIMALS = {symbol: dp for symbol, dp in QUOTE_UNITS.values()}
_SELL_SIDES = {"SELL", "EXIT", "SELL_POSITION_UNRESOLVED"}
_MAX_USD_EVIDENCE_BYTES = 4 * 1024 * 1024


def _second_conversion(capture, asset, second):
    fields = ("source_url", "source_sha256", "raw_base64")
    if any(not isinstance(capture.get(field), str) for field in fields):
        return None
    try:
        raw = base64.b64decode(capture["raw_base64"], validate=True)
        if hashlib.sha256(raw).hexdigest() != capture["source_sha256"]:
            return None
        result = observe_usd_tick(asset, second, url=capture["source_url"], raw=raw)
    except (ValueError, RecursionError):
        return None
    if result["status"] == "OBSERVED_SECOND_CONVERSION":
        return Decimal(result["usd_per_quote_unit"])
    return None


def _read_usd_evidence(path):
    """Index explicitly supplied USD observation records once per request."""
    if path is None:
        return {}, {}, None
    try:
        raw = read_regular_file_bytes(path, max_bytes=_MAX_USD_EVIDENCE_BYTES, nofollow=False,
                                      file_error=(OSError, "USD_EVIDENCE_FILE_REQUIRED"))
        document = parse_unique_json(raw, parse_float=Decimal)
    except (OSError, ValueError, InvalidOperation, RecursionError):
        return {}, {}, None
    if (not isinstance(document, dict) or type(document.get("version")) is not int
            or document["version"] not in (1, 2) or not isinstance(document.get("records"), list)
            or (document["version"] == 2 and not isinstance(document.get("captures"), list))):
        return {}, {}, None

    observations = {}
    for row in document["records"]:
        if not isinstance(row, dict):
            continue
        key = tuple(row.get(field) for field in _TRADE_IDENTITY)
        if tuple(type(value) for value in key) != (str, str, int, int, str, str):
            continue
        fields = row.keys() & {"spent_usd", "usd_per_quote_unit"}
        asset, source = row.get("quote_asset"), row.get("source")
        if (not isinstance(asset, str) or asset not in _QUOTE_ASSET.values()
                or not isinstance(source, str) or not source.strip()
                or not isinstance(row.get("source_sha256"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", row["source_sha256"])
                or type(row.get("source_at")) is not int or row["source_at"] != row["block_time"]
                or len(fields) != 1):
            continue
        field, = fields
        amount = number(row[field])
        if amount is None or Decimal(amount) <= 0:
            continue
        key += (asset,)
        # Conflicting references cannot silently choose the last input row.
        value = (field, Decimal(amount))
        observations[key] = value if key not in observations else None
    captures = {}
    if document["version"] == 2:
        for row in document["captures"]:
            if not isinstance(row, dict):
                continue
            asset, second = row.get("asset"), row.get("block_time")
            if not isinstance(asset, str) or asset not in _QUOTE_ASSET or type(second) is not int:
                continue
            key = (asset, second)
            # Duplicate (even if malformed or identical) is ambiguous.
            captures[key] = None if key in captures else _second_conversion(row, asset, second)
    return observations, captures, hashlib.sha256(raw).hexdigest()


def _trade_usd_key(item, identity):
    return tuple(identity[field] for field in _TRADE_IDENTITY) + (_QUOTE_ASSET.get(item["currency"]),)


def _buy_usd(item, identity, observations, captures):
    key = _trade_usd_key(item, identity)
    empty = {"spent_usd": None, "entry_price_usd": None}
    if item["paid"] is None:
        return empty
    # The old receipt identity has no source instruction ordinal. A same-second
    # conversion rate is reusable for a proven leg, but whole-transaction totals
    # cannot be copied into several purchases.
    if "leg_index" in item:
        observations = {}
    observation = observations.get(key)
    if (observation and observation[0] == "spent_usd"
            and item.get("swap_amounts", {}).get("other_outflow", "0") != "0"):
        # A whole-transaction receipt cannot distinguish the additional transfer.
        return empty
    if observation is None:
        rate = captures.get((item["currency"], identity["block_time"]))
        if key in observations or rate is None:
            return empty
        field, value = "usd_per_quote_unit", rate
    else:
        field, value = observation
    paid, quantity = Decimal(item["paid"]), Decimal(item["quantity"])
    if isinstance(value, tuple):
        # Keep both market legs exact through multiplication and division.
        bridge, fraction, *venues = value
        amount = Fraction(paid) * fraction
        def decimal_text(ratio):
            with localcontext() as context:
                context.prec = 50
                return format((Decimal(ratio.numerator) / ratio.denominator).normalize(), "f")
        return {**empty, "estimated_spent_usd": decimal_text(amount),
                "estimated_entry_price_usd": decimal_text(amount / Fraction(quantity)),
                **({"usd_estimate_venues": venues[0]} if venues else {}),
                "usd_estimate_basis": ("PAYMENT_ASSET_CROSS_SAME_SECOND" if bridge
                                       else "PAYMENT_ASSET_MARKET_TRADE_SAME_SECOND"),
                "usd_estimate_bridge": bridge}
    with localcontext() as context:
        context.prec = max(50, len(value.as_tuple().digits) + len(paid.as_tuple().digits))
        spent = value if field == "spent_usd" else paid * value
        prices = (format(spent.normalize(), "f"), format((spent / quantity).normalize(), "f"))
    if observation is None:
        return {**empty, "estimated_spent_usd": prices[0], "estimated_entry_price_usd": prices[1],
                "usd_estimate_basis": "PAYMENT_ASSET_MARKET_TRADE_SAME_SECOND"}
    return {"spent_usd": prices[0], "entry_price_usd": prices[1]}


def _payment_keys(items, observations, captures):
    """One request per proven payment asset and second, excluding pinned records and conflicts."""
    return tuple(dict.fromkeys(
        (item["currency"], identity["block_time"])
        for item, identity in items
        if item["paid"] is not None and item["currency"] in _QUOTE_ASSET
        and (item["currency"], identity["block_time"]) not in captures
        and ("leg_index" in item or _trade_usd_key(item, identity) not in observations)
    ))


def _add_usd_supplements(source, items, observations, captures, *, refresh, receipt_venues=None):
    keys = _payment_keys(items, observations, captures)
    if not keys:
        return {}
    refresh_info = {}
    states = {}
    try:
        if refresh:
            states = source.lookup_or_queue(keys)
            pending = [state for state in states.values()
                       if state["status"] in {"PENDING", "DEFERRED", "RETRYABLE"} or state.get("repair_pending")]
            if pending:
                refresh_info["usd_pending"] = True
                if all(state.get("retry_after_seconds", 0) > 0 for state in pending):
                    refresh_info["usd_retry_after_seconds"] = min(state["retry_after_seconds"] for state in pending)
        elif hasattr(source, "cached_observations"):
            states = source.cached_observations(keys)
        else:
            states = {key: {"status": "OBSERVED_SECOND_CONVERSION", "usd_per_quote_unit": value}
                      for key, value in source.cached_rates(keys).items()}
    except (OSError, sqlite3.OperationalError):
        # A local read failure must not retire the page's pending price timer.
        return {"usd_pending": True, "usd_retry_after_seconds": 15} if refresh else {}
    except (ValueError, sqlite3.Error):
        return {}

    def mark_conflict(key):
        for item, identity in items:
            if ((item["currency"], identity["block_time"]) == key and item["paid"] is not None
                    and ("leg_index" in item or _trade_usd_key(item, identity) not in observations)):
                item["usd_evidence_gap"] = "IN_SECOND_PRICES_DISAGREE"

    for key in keys:
        state = states.get(key) or {}
        observed = state.get("status") == "OBSERVED_SECOND_CONVERSION"
        cross = state.get("source") == "KRAKEN_SPOT_CROSS"
        public = None
        if not observed and state.get("reason") == "IN_SECOND_PRICES_DISAGREE":
            mark_conflict(key)
            continue
        if (key[0] == "USDC" and (not observed or cross)
                and getattr(source, "public_root", None) is not None):
            from .frank_public_markets import market_result, market_pending
            public = market_result(source.public_root, key[1])
            if (refresh and not observed and getattr(source, "public_automatic", False)
                    and market_pending(source.public_root, key[1])):
                refresh_info["usd_pending"] = True
                refresh_info["usd_retry_after_seconds"] = min(15, refresh_info.get("usd_retry_after_seconds", 15))
            if public == "IN_SECOND_PRICES_DISAGREE":
                mark_conflict(key)
                continue
        if not observed:
            if public:
                captures[key] = public
            continue
        if cross:
            if (key == ("USDC", state.get("source_at")) and state.get("bridge") in ("BTC", "ETH", "SOL", "USDT")
                    and isinstance(state.get("fraction"), Fraction) and state["fraction"] > 0):
                if public and public[1] != state["fraction"]:
                    mark_conflict(key)
                    continue
                captures[key] = (state["bridge"], state["fraction"])
                if receipt_venues is not None:
                    receipt_venues[key] = ["Kraken", "Kraken"]
            continue
        rate = number(state.get("usd_per_quote_unit"))
        if rate is not None and Decimal(rate) > 0:
            captures[key] = Decimal(rate)
            venue = {"KRAKEN_SPOT_POST_TRADE": "Kraken", "binance_us": "Binance US",
                     "bitfinex": "Bitfinex"}.get(state.get("source"))
            if venue and receipt_venues is not None:
                receipt_venues[key] = [venue]
    return refresh_info


def _encode(row):
    return base64.urlsafe_b64encode(json.dumps(row, separators=(",", ":")).encode()).decode().rstrip("=")


def _decode(cursor, binding):
    try:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", cursor):
            raise ValueError()
        values = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        version, source, cutoff, rowmax, sigmax, at, rowid = values
        if version != 4 or source != binding or any(
                type(n) is not int or not 0 <= n < 2**63 for n in (cutoff, rowmax, sigmax, at)
        ) or not 0 < at <= cutoff or type(rowid) is not int or not rowid or not -(2**94) < rowid <= rowmax:
            raise ValueError()
        return cutoff, rowmax, sigmax, at, rowid
    except (TypeError, ValueError):
        raise ValueError("INVALID_OR_STALE_CURSOR") from None


def _decode_usd_page(cursor, scope, as_of):
    try:
        if not re.fullmatch(r"usd\.[A-Za-z0-9_-]{1,1536}", cursor):
            raise ValueError()
        encoded = cursor[4:]
        binding, cutoff, ids = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
        if (binding != scope or type(cutoff) is not int or not 0 < cutoff <= as_of
                or not isinstance(ids, list) or not 1 <= len(ids) <= 30
                or any(type(value) is not int or not value or not -(2**94) < value < 2**63 for value in ids)
                or len(set(ids)) != len(ids)):
            raise ValueError()
        return cutoff, ids
    except (TypeError, ValueError, RecursionError):
        raise ValueError("INVALID_OR_STALE_CURSOR") from None


def _sale_fact(event, *, mint, wallet, signature, slot, block_time, raw_hash, leg_index=None):
    if not signed_swap_evidence(event, wallet=wallet, signature=signature, slot=slot,
                                block_time=block_time, raw_hash=raw_hash):
        return None
    if event.get("trade_legs") is not None:
        trade = proven_trade_leg(event, mint, leg_index, "SELL")
    else:
        trade = event.get("trade") if leg_index is None else None
    if (not isinstance(trade, dict)
            or trade.get("mint") != mint or trade.get("direction") != "SELL"
            or (quantity := _units(trade.get("token_amount_raw"), trade.get("token_decimals"))) is None):
        return None
    raw, decimals = trade.get("quote_amount_raw"), trade.get("quote_decimals")
    asset = trade.get("quote_asset")
    currency = _QUOTE_SYMBOL.get(asset) if isinstance(asset, str) else None
    received = None
    if (currency and not trade.get("quote_normalization") and isinstance(raw, str)
            and trade.get("quote_legs") == [{"asset": asset, "raw_delta": raw, "decimals": decimals}]
            and trade.get("route_intermediate_evidence_status") == "NO_INTERMEDIATE_TRANSFER_OBSERVED"
            and trade.get("route_amount_semantics") == "DIRECT_OR_SINGLE_TARGET_QUOTE"):
        received = _units(raw, decimals)
    return {"mint": mint, "signature": signature, "slot": slot,
            "at": block_time, "quantity": quantity, "received": received,
            "currency": currency if received else None, "direction": "SELL",
            **({"leg_index": leg_index} if leg_index is not None else {})}


def _quote_units_match(event, item):
    """Check the actual quote legs, including older grouped buys of one mint."""
    indices = item.get("leg_indices") or [item.get("leg_index")]
    if not isinstance(indices, list):
        return False
    legs = [leg for leg in event_trades(event)
            if leg.get("mint") == item["mint"] and leg.get("leg_index") in indices]
    currency = item["currency"]
    return len(legs) == len(indices) and all(
        leg.get("quote_asset") == _QUOTE_ASSET[currency]
        and leg.get("quote_decimals") == _QUOTE_DECIMALS[currency] for leg in legs
    )


def _trade_fact(event, identity, row, archive_root, legacy_archive_root, *, timeline, allow_replay,
                retry_ids=None):
    if identity["mint"] in EXCLUDED_MINTS:
        return None
    is_sale = row["side"] in _SELL_SIDES
    if is_sale:
        item = _sale_fact(event, **identity, leg_index=row["leg_index"])
    else:
        item = prove_buy(event, **identity, allow_unpriced=True, leg_index=row["leg_index"])
    missing = item is None or (is_sale and item["received"] is None)
    direction = "SELL" if is_sale else "BUY"
    legacy = missing and needs_archive_replay(event, identity, direction=direction)
    # Only the read-only projection can refine a single swap's consideration.
    # Keep the original admission decision and all independently identified legs.
    check_swap = item is not None and "leg_index" not in item and "leg_indices" not in item
    field = "received" if is_sale else "paid"
    external_transfer = check_swap and has_external_quote_transfer(event)
    external_target = has_external_target_transfer(event, identity["mint"])
    # A quote credit and debit can cancel within the same route. Neither
    # external-transfer flags nor a specific quote symbol detect that case.
    replay_swap = check_swap and (external_transfer or external_target or item["currency"] is None
                                  or item["currency"] in _QUOTE_ASSET)
    if allow_replay and archive_root is not None and (legacy or replay_swap):
        original, replay = read_archived_trade(
            archive_root, {"sig": row["signature"], "wallet": row["wallet"], "slot": row["slot"],
                           "at": row["block_time"], "raw_sha256": row["raw_hash"]},
            legacy_archive_root=legacy_archive_root,
        )
        if original is None and retry_ids is not None and (not item or item[field] is None or
                                                            external_transfer or external_target):
            retry_ids.add(row["source_id"])
        verified = (_sale_fact(replay, **identity, leg_index=row["leg_index"]) if is_sale else
                    prove_buy(replay, **identity, allow_unpriced=True))
        if legacy and verified:
            item, event = verified, replay
        external_transfer = external_transfer or has_external_quote_transfer(replay)
        external_target = external_target or has_external_target_transfer(replay, identity["mint"])
        if (verified and item and verified["quantity"] == item["quantity"]
                and "leg_index" not in verified and "leg_indices" not in verified):
            amounts = prove_swap_amounts(original, replay, **identity, direction=direction)
            if not amounts and not is_sale and item[field] is None:
                route = route_buy(original, replay)
                if route and route["mint"] == item["mint"] and route["quantity"] == item["quantity"]:
                    amounts = route.get("swap_amounts")
                    if "route_payment" in route and not external_target:
                        item["route_payment"] = route["route_payment"]
            if (amounts and item["currency"] in (None, amounts["currency"])
                    and item[field] in (None, amounts["wallet_amount"])):
                item[field] = amounts["dex_amount"]
                item["quantity"] = amounts.get("dex_quantity", item["quantity"])
                item["currency"] = amounts["currency"]
                item["swap_amounts"] = amounts
    if item and "swap_amounts" not in item and "leg_index" not in item and "leg_indices" not in item:
        if external_target:
            item["quantity"] = None
        if external_target or external_transfer:
            item[field] = item["currency"] = None
    # The ledger can still prove the trade even when its quote scale is
    # inconsistent. Never convert that raw amount or feed it into USD lookup.
    if item and item["currency"] and "swap_amounts" not in item and not _quote_units_match(event, item):
        item[field] = item["currency"] = None
    if timeline and item is not None and not is_sale:
        item["direction"] = "BUY"
        if row["side"] == "REENTRY":
            item["reentry"] = True
    return item


def _route_rows(db, archive_root, legacy_archive_root, *, start, cutoff, sigmax, boundary, row_ids,
                mint, assets, pending, timeline, signature_ids=None, retry_ids=None):
    """Merge signed, previously unindexed swaps without rewriting the ledger.

    Negative keys are private cursor IDs in a namespace distinct from trade
    rowids. Both tables have independent high-water marks for ordinary paging.
    """
    if not sigmax:
        return
    # Read each archive once. Older unindexed events have no leg count in
    # SQLite, so expand *after* confirming the signature against the original.
    limit = " AND s.rowid IN (SELECT value FROM json_each(?))" if signature_ids is not None else ""
    # A person/time index would revisit every historical Frank signature on each arrival.
    plan = "NOT INDEXED" if limit else ""
    records = db.execute(f"""
        SELECT s.rowid AS source_id,s.wallet,s.signature,s.slot,s.block_time,s.raw_hash,s.body
        FROM signatures s {plan}
        WHERE s.person_id='frank' AND s.block_time BETWEEN ? AND ? AND s.rowid<=?
          AND CASE WHEN json_valid(s.body) THEN json_extract(s.body,'$.classification') END='UNKNOWN_NEEDS_REVIEW'
          AND NOT EXISTS (SELECT 1 FROM trades t WHERE t.signature=s.signature AND t.wallet=s.wallet)
    """ + limit + " ORDER BY s.block_time DESC,s.rowid ASC",
        (start, min(cutoff, boundary[0]) if boundary else cutoff, sigmax,
         *((signature_ids,) if limit else ())))
    selected = {-(i >> 31) for i in row_ids if i < 0} if row_ids is not None else None
    for row in records:
        if selected is not None and row["source_id"] not in selected:
            continue
        base = -(row["source_id"] << 31)
        if boundary and (row["block_time"], base) >= boundary:
            continue
        try:
            event = json.loads(row["body"])
        except (TypeError, ValueError):
            continue
        if (not isinstance(event, dict) or event.get("classification") != "UNKNOWN_NEEDS_REVIEW"
                or event.get("frank_is_signer") is not True or event.get("trade") or event.get("trade_legs")
                or any(event.get(k) != row[k] for k in ("wallet", "signature", "block_time", "slot"))):
            continue
        tx, replay = read_archived_trade(archive_root, {
            "sig": row["signature"], "wallet": row["wallet"], "slot": row["slot"],
            "at": row["block_time"], "raw_sha256": row["raw_hash"],
        }, legacy_archive_root=legacy_archive_root)
        if tx is None and retry_ids is not None:
            retry_ids.add(row["source_id"])
            continue
        late = event.get("classification_reason") == "LATE_ACTIVE_TRADE_REVIEW"
        if late:
            fields = ("classification", "classification_reason", "trade", "trade_legs")
            if (not replay or replay.get("classification") != "ACTIVE_TRADE"
                    or event.get("late_trade_evidence") != {key: replay.get(key) for key in fields}):
                continue
        # The cursor packs the signature rowid and array ordinal. The proof
        # uses the outer instruction index, which need not be contiguous.
        direct = late or bool(replay and replay.get("trade_legs"))
        legs = event_trades(replay) if direct else [None]
        # A fresh parser may recognize several previously unknown swaps. It
        # must not overwrite a contradictory, originally recorded balance.
        saved = event.get("evidence")
        if direct and replay.get("trade_legs") and isinstance(saved, dict):
            fields = ("token_balance_deltas", "decoded_transient_token_flows")
            original = {key: saved[key] for key in fields if key in saved}
            replay = {**replay, "evidence": {**replay["evidence"], **original}}
        for n in reversed(range(len(legs))):
            trade_id = base + n
            if boundary and (row["block_time"], trade_id) >= boundary:
                continue
            if row_ids is not None and trade_id not in row_ids:
                continue
            if direct:
                leg = legs[n]
                if not isinstance(leg, dict) or (leg.get("direction") == "SELL" and not timeline):
                    continue
                details = dict(row, side=leg["direction"], leg_index=leg.get("leg_index"), mint=leg["mint"])
                identity = {key: details[key] for key in _TRADE_IDENTITY}
                item = _trade_fact(replay, identity, details, archive_root, legacy_archive_root,
                                   timeline=timeline, allow_replay=True)
            else:
                item = route_buy(tx, replay)
                if timeline and item is None:
                    item = prove_route_sale(tx, replay, mint=mint)
            if not item or (mint and item["mint"] != mint):
                continue
            asset = assets.get(item["mint"])
            status = asset.status if asset else "PENDING"
            if status == ("PENDING" if pending else "VERIFIED_MEME"):
                yield dict(row, trade_id=trade_id, mint=item["mint"], projection=item)


def payment_windows(db, ids, archive_root, legacy_archive_root, evidence_path, now, retry_ids):
    """Internal automatic-mode feed. No category data, page cursors, or notification writes."""
    selected = json.dumps(ids)
    trades = db.execute("""
        SELECT s.rowid AS source_id,t.mint,t.side,s.wallet,s.signature,s.slot,s.block_time,s.raw_hash,s.body,
               CASE WHEN json_valid(t.body) THEN json_extract(t.body,'$.leg_index') END AS leg_index
        FROM signatures s NOT INDEXED JOIN trades t ON s.wallet=t.wallet AND s.signature=t.signature
        WHERE s.rowid IN (SELECT value FROM json_each(?)) AND s.person_id='frank'
          AND s.block_time BETWEEN 1 AND ? AND t.side IN ('BUY','ADD','REENTRY')
        ORDER BY s.rowid DESC""", (selected, now))
    routes = _route_rows(db, archive_root, legacy_archive_root, start=1, cutoff=now, sigmax=max(ids),
                         boundary=None, row_ids=None, mint=None, assets={}, pending=True, timeline=False,
                         signature_ids=selected, retry_ids=retry_ids)
    items = []
    for rows, indexed in ((trades, True), (routes, False)):
        for row in rows:
            try:
                event = parse_unique_json(row["body"])
            except (TypeError, ValueError):
                continue
            if event.get("person_id") != "frank":
                continue
            identity = {key: row[key] for key in _TRADE_IDENTITY}
            item = (_trade_fact(event, identity, row, archive_root, legacy_archive_root,
                                timeline=False, allow_replay=True, retry_ids=retry_ids)
                    if indexed else row["projection"])
            if item:
                items.append((item, identity))
    observations, captures, _ = _read_usd_evidence(evidence_path)
    return _payment_keys(items, observations, captures)


def _pending_reasons(db):
    # This is a read-only projection. Reading older ledgers must never discover
    # or enqueue work, including when the source had no record for the mint.
    columns = {row[1] for row in db.execute("PRAGMA table_info(buy_category_keyless_pending)")}
    if not {"mint", "outcome"} <= columns:
        return {}
    retry = "retry_at" if "retry_at" in columns else "NULL"
    reasons = {}
    for key, outcome, retry_at in db.execute(f"SELECT mint,outcome,{retry} FROM buy_category_keyless_pending"):
        if outcome == "SOURCE_NO_RECORD":
            reasons[key] = "暂无收录，待补查" if retry_at is not None else "分类源暂无收录"
        elif retry_at is not None:
            reasons[key] = "分类待重试"
        elif outcome in (None, "REQUEST_RESERVED"):
            reasons[key] = "等待分类"
    return reasons


def read_buys(database, qualifications, *, as_of, days="7", mint=None, cursor=None, scope="verified",
              archive_root=None, legacy_archive_root=None, usd_evidence_path=None,
              category_evidence_path=None, category_index_path=None, person_scope=None, usd_source=None,
              refresh_usd=False, timeline=False, history_projection=False):
    # The normal Dashboard does not pass a person scope. This internal seam
    # accepts a trusted local partition, not a recipient or arbitrary HTTP input.
    if person_scope is not None and not isinstance(person_scope, PersonWalletScope):
        raise ValueError("INVALID_PERSON_WALLET_SCOPE")
    if days not in ("1", "7", "30", "all") or (mint is not None and not exact_mint(mint)):
        raise ValueError("INVALID_BUY_QUERY")
    if scope not in ("verified", "pending") or (scope == "pending" and refresh_usd):
        raise ValueError("INVALID_BUY_QUERY")
    pending = scope == "pending"
    if history_projection and (not pending or days != "all" or person_scope is not None):
        raise ValueError("INVALID_HISTORY_PROJECTION")
    if pending:
        usd_source = None
    if timeline and (mint is None or days != "all" or refresh_usd):
        raise ValueError("INVALID_BUY_QUERY")
    observations, captures, evidence_sha = _read_usd_evidence(usd_evidence_path)
    source = _source(database)
    with closing(connect(database)) as db:
        db.execute("BEGIN")
        if _source(database) != source:
            raise ValueError("INVALID_OR_STALE_CURSOR")
        index = read_index(category_index_path, as_of) if person_scope is None else {}
        missing_base = False
        try:
            assets = effective_qualification(qualifications, category_evidence_path, as_of, scanner_db=db,
                                             dashboard_receipts=index)
        except FileNotFoundError:
            missing_base = True
            assets = {}
        if category_index_path and person_scope is None:
            from pathlib import Path
            from .frank_public_labels import read_catalog
            from .frank_public_markets import DIRECTORY
            public = read_catalog(Path(category_index_path).parent / DIRECTORY, as_of=as_of)
            if public:
                try:
                    overrides = qualification(qualifications, as_of) if qualifications else {}
                except FileNotFoundError:
                    overrides = {}
                # A corroborating directory cannot erase the original name or timestamp.
                merge_category_assets(assets, {
                    address: asset for address, asset in public.items()
                    if address not in overrides and (address not in assets or
                        assets[address].status != asset.status or asset.source == _CONFLICT)
                })
        if missing_base and not assets and not pending:
            return {"status": "QUALIFICATION_UNAVAILABLE", "rows": [], "next_cursor": None}
        # Only membership can move a row across a page boundary. Display names,
        # source timestamps and retry labels may change between adjacent reads.
        # Bind the cursor to the exact same inclusion/exclusion set used by SQL.
        if pending:
            members = EXCLUDED_MINTS | {m for m, a in assets.items() if a.status != "PENDING"}
        else:
            members = {m for m, a in assets.items() if a.status == "VERIFIED_MEME"}
        membership = sorted(members if mint is None else members.intersection({mint}))
        inputs = (source, days, mint, scope, membership, archive_root, legacy_archive_root, evidence_sha)
        if pending:
            if history_projection:
                # Only the background reader requests these internal fields. A
                # manual PENDING decision is also a deliberate override.
                try:
                    manual = qualification(qualifications, as_of) if qualifications else {}
                except FileNotFoundError:
                    manual = {}
                inputs += (sorted(manual),)
            reasons = _pending_reasons(db)
            for address, receipt in index.items():
                if receipt.status == "PENDING" and reasons.get(address) in (None, "分类源暂无收录"):
                    reasons[address] = "未标注 Meme"
        if timeline:
            inputs += ("single-mint-timeline",)
        if person_scope is not None:
            inputs += (("staged-person", person_scope.person_id, person_scope.wallets),)
        binding = hashlib.sha256(repr(inputs).encode()).hexdigest()
        if refresh_usd and usd_source is not None:
            # A price refresh rechecks the visible trades even if a new buy or
            # a new qualification has since changed the ordinary page order.
            refresh_scope = ("v4", source, days, mint, qualifications, archive_root, legacy_archive_root, person_scope)
            usd_scope = hashlib.sha256(repr(refresh_scope).encode()).hexdigest()
        joined = " FROM trades t JOIN signatures s ON s.wallet=t.wallet AND s.signature=t.signature WHERE "
        if person_scope is None:
            where, params = ["s.person_id='frank'"], []
        else:
            where = ["s.person_id=?", "s.wallet IN (SELECT value FROM json_each(?))"]
            params = [person_scope.person_id, json.dumps(person_scope.wallets)]
        where.append("t.side IN ('BUY','ADD','REENTRY','SELL','EXIT','SELL_POSITION_UNRESOLVED')" if timeline
                     else "t.side IN ('BUY','ADD','REENTRY')")
        boundary = row_ids = None
        sigmax = (db.execute("SELECT coalesce(max(rowid),0) FROM signatures").fetchone()[0]
                  if archive_root is not None and person_scope is None else 0)
        if refresh_usd and usd_source is not None and isinstance(cursor, str) and cursor.startswith("usd."):
            cutoff, row_ids = _decode_usd_page(cursor, usd_scope, as_of)
            rowmax = max(0, max(row_ids))
            where.append("t.rowid IN (SELECT value FROM json_each(?))")
            params.append(json.dumps([key for key in row_ids if key > 0]))
        elif cursor is not None:
            cutoff, rowmax, high, at, rowid = _decode(cursor, binding)
            sigmax = min(sigmax, high)
            boundary = (at, rowid)
            if cutoff > as_of:
                raise ValueError("INVALID_OR_STALE_CURSOR")
            where.append("(s.block_time,t.rowid)<(?,?)")
            params.extend([at, max(0, rowid)])
        else:
            cutoff = as_of
            if person_scope is None:
                rowmax = db.execute("SELECT coalesce(max(rowid),0) FROM trades").fetchone()[0]
            else:
                rowmax = db.execute("SELECT coalesce(max(t.rowid),0)" + joined + " AND ".join(where),
                                    params).fetchone()[0]
        where.extend(["s.block_time BETWEEN ? AND ?", "t.rowid<=?"])
        start = 1 if days == "all" else cutoff - int(days)*86400
        params.extend([start, cutoff, rowmax])
        if mint is not None:
            where.append("t.mint=?")
            params.append(mint)
        operator = "NOT IN" if pending else "IN"
        where.append(f"t.mint {operator} (SELECT value FROM json_each(?))")
        params.append(json.dumps(membership))
        records = db.execute(
            "SELECT t.rowid AS trade_id,t.mint,t.side,s.wallet,s.signature,s.slot,s.block_time,s.raw_hash,s.body, "
            "CASE WHEN json_valid(t.body) THEN json_extract(t.body,'$.leg_index') END AS leg_index "
            + joined + " AND ".join(where) + " ORDER BY s.block_time DESC,t.rowid DESC", params)
        items, visible_ids, next_cursor = [], [], None
        additional = _route_rows(db, archive_root, legacy_archive_root, start=start, cutoff=cutoff,
                                 sigmax=sigmax, boundary=boundary, row_ids=row_ids,
                                 mint=mint, assets=assets, pending=pending, timeline=timeline)
        for row in merge(records, additional, key=lambda r: (r["block_time"], r["trade_id"]), reverse=True):
            try:
                event = json.loads(row["body"])
            except (ValueError, TypeError):
                continue
            if person_scope is not None and (not isinstance(event, dict) or event.get("person_id") != person_scope.person_id):
                continue
            identity = {key: row[key] for key in _TRADE_IDENTITY}
            item = row["projection"] if row["trade_id"] < 0 else _trade_fact(
                event, identity, row, archive_root, legacy_archive_root, timeline=timeline,
                allow_replay=(person_scope is None or person_scope.person_id == "frank"),
            )
            if timeline and row["trade_id"] < 0 and item:
                item.setdefault("direction", "BUY")
            if not item:
                continue
            asset = assets.get(item["mint"])
            item["name"] = asset.name if asset else None
            if pending:
                item["pending_reason"] = ("分类有冲突" if asset and asset.source == _CONFLICT else
                                          reasons.get(item["mint"], "缺少分类凭证"))
            if history_projection:
                leg = item.get("leg_indices", item.get("leg_index", row["leg_index"] if row["trade_id"] > 0 else None))
                event_key = ("frank", identity["wallet"], identity["signature"], item["mint"], leg)
                item["_event_key"] = hashlib.sha256(json.dumps(event_key).encode()).hexdigest()
                item["_history_scope"] = ("MANUAL" if item["mint"] in manual else
                                          "CONFLICT" if asset and asset.source == _CONFLICT else
                                          "RECHECK" if item["mint"] in index else "LOOKUP")
            if len(items) == 30:
                next_cursor = _encode([4, binding, cutoff, rowmax, sigmax, last["block_time"], last["trade_id"]])
                break
            if not timeline and not history_projection:
                # A stable opaque row key is shared by both scope projections,
                # including cache-only reads and same-signature multi-wallet legs.
                # The source and ledger identity are not exposed as raw values.
                key = (source, row["trade_id"], tuple(identity[field] for field in _TRADE_IDENTITY))
                item["list_row_key"] = hashlib.sha256(repr(key).encode()).hexdigest()
                if usd_source is not None:
                    item["usd_row_key"] = item["list_row_key"]
            visible_ids.append(row["trade_id"])
            items.append((item, identity))
            last = row
    buys = [(item, identity) for item, identity in items if item.get("direction") != "SELL"]
    receipt_venues = {key: ["Kraken"] for key, rate in captures.items() if rate is not None}
    refresh_info = _add_usd_supplements(
        usd_source, buys, observations, captures, refresh=refresh_usd, receipt_venues=receipt_venues,
    ) if usd_source is not None else {}
    if refresh_info.get("usd_pending"):
        refresh_info["usd_refresh_cursor"] = "usd." + _encode([usd_scope, cutoff, visible_ids])
    rows = [item if item.get("direction") == "SELL" else
            {**item, **_buy_usd(item, identity, observations, captures)} for item, identity in items]
    for row in rows:
        venues = receipt_venues.get((row.get("currency"), row["at"]))
        if venues and row.get("estimated_spent_usd") and not row.get("usd_estimate_venues"):
            row["usd_receipt_venues"] = venues
    return {"status": "LOCAL_EVIDENCE_ONLY", "as_of": cutoff, "rows": rows, "next_cursor": next_cursor,
            **({"scope": "pending"} if pending else {}),
            **({"list_refresh_supported": True} if not timeline and not history_projection else {}), **refresh_info}
