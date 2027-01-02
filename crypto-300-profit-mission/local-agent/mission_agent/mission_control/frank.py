"""Read-only Frank production adapter for Mission Meme V1."""
from __future__ import annotations

import json
import os
import sqlite3
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .db import open_production_ro, open_control_ro
from .payment_evidence import latest_buy_payment_evidence
from .frank_activity_watch import summarize_activity
from .intelligence_preview import analyze_rows
from ..signals.scan_health import collection_gap, poll_epoch

USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
WSOL = "So11111111111111111111111111111111111111112"


def _pid_alive(pid: int | str | None) -> bool:
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (TypeError, ValueError, OverflowError):
        return False


def _token_quantity(event: dict) -> Decimal | None:
    try:
        return Decimal(event["token_amount_raw"]) / (Decimal(10) ** int(event["token_decimals"]))
    except (KeyError, InvalidOperation, ValueError, TypeError):
        return None


def _event_price_usdc(event: dict) -> Decimal | None:
    quantity = _token_quantity(event)
    if not quantity:
        return None
    try:
        amount_predicate=event.get("amount_predicate")
        direct_usdc=amount_predicate in (None,"USDC_DIRECT_NUMERIC")
        if event.get("quote_asset") == USDC and direct_usdc and not event.get("quote_normalization"):
            return Decimal(str(event["quote_quantity"])) / quantity
        if (
            event.get("quote_usdc_status")=="SOL_EVENT_TIME_USDC_VERIFIED"
            and event.get("quote_usdc_equivalent") is not None
        ):
            predicate=event.get("amount_predicate")
            reason=event.get("amount_predicate_reason")
            simple_sol=(
                event.get("quote_asset") in {"SOL",WSOL}
                and predicate in (None,"UNDETERMINED","SOL_EVENT_TIME_USDC_VERIFIED")
                and reason in (None,"NON_USDC_QUOTE","CAUSAL_PREVIOUS_CLOSED_SOLUSDC_REFERENCE")
                and not event.get("route_intermediate_assets")
                and event.get("route_amount_semantics") in (None,"DIRECT_OR_SINGLE_TARGET_QUOTE")
                and not (isinstance(event.get("quote_legs"),list) and len(event.get("quote_legs"))>1)
            )
            if predicate=="SOL_EVENT_TIME_USDC_VERIFIED" or simple_sol:
                return Decimal(str(event["quote_usdc_equivalent"])) / quantity
    except (KeyError, InvalidOperation, ZeroDivisionError, TypeError):
        return None
    return None


def _quote_display(event: dict | None) -> dict:
    if not event:
        return {"asset": None, "quantity": None, "normalized": False, "usdc_equivalent": None}
    original = event.get("original_quote") or {}
    if event.get("quote_normalization") == "SOL_TO_USDC_SHADOW_EQUIVALENT" and original:
        authorized=(
            event.get("amount_predicate")=="SOL_EVENT_TIME_USDC_VERIFIED"
            and event.get("quote_usdc_status")=="SOL_EVENT_TIME_USDC_VERIFIED"
        )
        return {
            "asset": original.get("quote_asset"),
            "quantity": original.get("quote_quantity"),
            "normalized": authorized,
            "usdc_equivalent": event.get("quote_usdc_equivalent") if authorized else None,
        }
    direct_usdc=event.get("amount_predicate") in (None,"USDC_DIRECT_NUMERIC")
    return {
        "asset": event.get("quote_asset"),
        "quantity": event.get("quote_quantity"),
        "normalized": False,
        "usdc_equivalent": (
            event.get("quote_usdc_equivalent")
            if event.get("quote_asset") != USDC
            else event.get("quote_quantity") if direct_usdc else None
        ),
    }


class FrankReader:
    def __init__(self, production_root: Path, person_id: str = "frank"):
        self.root = Path(production_root)
        self.person_id = str(person_id)
        self.database = self.root / "forward.sqlite"
        self.health_path = self.root / "health.json"

    def runtime(self, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        if not self.health_path.is_file():
            return {"status": "UNKNOWN", "reason": "HEALTH_FILE_MISSING"}
        try:
            health = json.loads(self.health_path.read_text())
        except (OSError, ValueError):
            return {"status": "UNKNOWN", "reason": "HEALTH_FILE_UNREADABLE"}
        if not isinstance(health, dict):
            return {"status": "UNKNOWN", "reason": "HEALTH_FILE_UNREADABLE"}
        raw_status = health.get("status")
        pid = health.get("pid")
        alive = _pid_alive(pid)
        last = poll_epoch(health.get("last_successful_poll"))
        poll_interval = health.get("poll_interval_seconds", 30)
        if type(poll_interval) is not int or poll_interval <= 0:
            return {"status": "UNKNOWN", "reason": "HEALTH_FILE_UNREADABLE"}
        age = now - last if last is not None and last <= now else None
        db_ok = False
        try:
            db = open_production_ro(self.database)
            try:
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='signature_detections'").fetchone():
                    # A crash between detection and publishing health must not look caught up.
                    health["observed_raw_pending"] = db.execute(
                        "SELECT count(*) FROM signature_detections WHERE state='RAW_PENDING'"
                    ).fetchone()[0]
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='scanner_rechecks'").fetchone():
                    health["observed_recheck_failures"] = db.execute(
                        "SELECT count(*) FROM scanner_rechecks WHERE failures>0 OR retry_at>0"
                    ).fetchone()[0]
                db_ok = True
            finally:
                db.close()
        except (OSError, ValueError, sqlite3.Error):
            db_ok = False
        gap = collection_gap(health, now=now)
        health["collection_gap"] = gap
        if not alive:
            status, reason = "OFFLINE", "PID_NOT_ALIVE"
        elif age is None and gap and poll_epoch(health.get("last_failure_at")) is not None and (
                0 <= now - poll_epoch(health["last_failure_at"]) <= poll_interval * 3):
            status, reason = "DEGRADED", "COLLECTION_" + gap
        elif age is None:
            status, reason = "UNKNOWN", "LAST_SUCCESSFUL_POLL_UNKNOWN"
        elif age > poll_interval * 3:
            status, reason = "OFFLINE", "HEARTBEAT_STALE"
        elif not db_ok:
            status, reason = "DEGRADED", "PRODUCTION_DB_UNREADABLE"
        elif health.get("source_drift"):
            status, reason = "DEGRADED", "SOURCE_DRIFT"
        elif gap:
            status, reason = "DEGRADED", "COLLECTION_" + gap
        elif raw_status != "RUNNING":
            status, reason = "DEGRADED", "SERVICE_" + str(raw_status or "UNKNOWN")
        elif int(health.get("consecutive_errors") or 0) > 0:
            status, reason = "DEGRADED", "CONSECUTIVE_ERRORS"
        else:
            status, reason = "LIVE", "OK"
        return {**health, "status": status, "service_status": raw_status, "runtime_reason": reason, "pid_alive": alive, "heartbeat_age_seconds": age, "production_db_readable": db_ok}

    def buy_scan_coverage(self, now: float) -> str:
        """Confirm the local Scanner's latest observed head without fetching chain data."""
        try:
            runtime = self.runtime(now)
            live = runtime.get("status") == "LIVE"
            if runtime.get("status") == "DEGRADED" and (gap := collection_gap(runtime, now=now)):
                return "UNKNOWN" if gap in ("REFERENCE_UNAVAILABLE", "REFERENCE_STALE") else "CATCHING_UP"
            if not live:
                return "UNKNOWN"
            db = open_production_ro(self.database)
            try:
                db.execute("BEGIN")
                if db.execute("SELECT 1 FROM signature_detections WHERE state='RAW_PENDING' LIMIT 1").fetchone():
                    return "CATCHING_UP"
                cursors = db.execute(
                    "SELECT c.signature,h.body FROM cursors c LEFT JOIN health h USING(wallet)"
                ).fetchall()
                if not cursors:
                    return "UNKNOWN"
                age_limit = int(runtime.get("poll_interval_seconds") or 30) * 3
                for cursor in cursors:
                    observation = json.loads(cursor["body"] or "{}")
                    if not isinstance(observation, dict):
                        return "UNKNOWN"
                    observed_at = poll_epoch(observation.get("last_successful_poll"))
                    if observed_at is not None and 0 <= now - observed_at <= age_limit and (
                            observation.get("status") in ("RUNNING_WITH_GAPS", "RETRY_PENDING") or collection_gap(observation, now=now)):
                        return "CATCHING_UP"
                    if (observation.get("status") != "RUNNING" or observed_at is None
                            or not 0 <= now - observed_at <= age_limit
                            or not observation.get("last_local_signature")):
                        return "UNKNOWN"
                    if (observation.get("last_chain_signature") != cursor["signature"]
                            or observation["last_local_signature"] != cursor["signature"]):
                        return "CATCHING_UP"
                    lag = observation.get("lag_seconds")
                    if type(lag) is not int or lag != 0:
                        return "UNKNOWN"
                return "CAUGHT_UP"
            finally:
                db.close()
        except (AttributeError, OSError, TypeError, ValueError, OverflowError, sqlite3.DatabaseError):
            return "UNKNOWN"

    def candidates(self) -> list[dict]:
        db = open_production_ro(self.database)
        try:
            rows = db.execute("SELECT person_id,mint,body FROM v1_states WHERE person_id=?",(self.person_id,)).fetchall()
            result = []
            for row in rows:
                try:
                    state = json.loads(row["body"])
                except (TypeError, ValueError):
                    continue
                events = state.get("events") or []
                latest = events[-1] if events else None
                buys = [e for e in events if e.get("direction") == "BUY"]

                signals = db.execute(
                    "SELECT signal_id,signal_type,created_at,body FROM signals WHERE person_id=? AND mint=? AND episode_id=? ORDER BY CAST(created_at AS INTEGER),rowid",
                    (row["person_id"], row["mint"], state.get("episode_id")),
                ).fetchall()

                source_signal_id = None
                source_signal_type = None
                source_signal_at = None
                if signals:
                    signal_row = signals[-1]
                    source_signal_id = signal_row["signal_id"]
                    source_signal_type = signal_row["signal_type"]
                    source_signal_at = signal_row["created_at"]
                    if source_signal_type == "FRANK_MULTIPLE_SIGNAL":
                        pattern = "MULTIPLE"
                    elif source_signal_type == "FRANK_ACCUMULATION_SIGNAL":
                        pattern = "ACCUMULATION"
                    else:
                        continue
                else:
                    # A confirmed re-entry is useful research evidence even before
                    # it qualifies for the frozen ACCUMULATION/MULTIPLE model.
                    # Do not invent an amount threshold here: this is WATCH only,
                    # never an actionable Frank signal by itself.
                    first = events[0] if events else None
                    if state.get("state") != "OPEN" or not first or first.get("direction") != "BUY":
                        continue
                    first_signature = first.get("signature")
                    if not first_signature:
                        continue
                    reentry = db.execute(
                        "SELECT side,block_time FROM trades WHERE signature=? AND mint=? ORDER BY rowid DESC LIMIT 1",
                        (first_signature, row["mint"]),
                    ).fetchone()
                    if not reentry or reentry["side"] != "REENTRY":
                        continue
                    pattern = "REENTRY_WATCH"
                    source_signal_type = "FRANK_REENTRY_WATCH"
                    source_signal_at = str(first.get("at") or reentry["block_time"] or "")
                latest_buy = buys[-1] if buys else None
                latest_buy_price = _event_price_usdc(latest_buy) if latest_buy else None
                quote_display = _quote_display(latest_buy)
                model_quote_asset = latest_buy.get("quote_asset") if latest_buy else None
                model_quote_quantity = latest_buy.get("quote_quantity") if latest_buy else None
                if latest_buy_price is not None:
                    price_status = "SOL_EVENT_TIME_USDC_VERIFIED" if latest_buy and latest_buy.get("quote_usdc_status") == "SOL_EVENT_TIME_USDC_VERIFIED" else "USDC_DIRECT"
                elif latest_buy and latest_buy.get("amount_predicate")=="UNDETERMINED" and model_quote_asset==USDC:
                    reason=latest_buy.get("amount_predicate_reason")
                    price_status = (
                        "ROUTED_QUOTE_PRICE_UNAVAILABLE" if reason=="ROUTED_RESIDUAL_ASSETS"
                        else "COMPOSITE_QUOTE_PRICE_UNAVAILABLE" if reason=="COMPOSITE_QUOTE_LEGS"
                        else "QUOTE_COST_UNDETERMINED"
                    )
                elif model_quote_asset in {"SOL", WSOL} or quote_display["asset"] in {"SOL", WSOL}:
                    price_status = "SOL_EVENT_TIME_USDC_UNAVAILABLE"
                else:
                    price_status = "QUOTE_PRICE_UNAVAILABLE"
                result.append({
                    "person_id": row["person_id"], "mint": row["mint"], "episode_id": state.get("episode_id"),
                    "pattern": pattern, "source_signal_id": source_signal_id, "source_signal_type": source_signal_type,
                    "source_signal_at": source_signal_at, "position_state": state.get("state"), "current_raw": state.get("current_raw"),
                    "buy_count": len(buys), "sell_count": sum(e.get("direction") == "SELL" for e in events),
                    "latest_side": latest.get("direction") if latest else None, "latest_signature": latest.get("signature") if latest else None,
                    "latest_at": latest.get("at") if latest else None, "latest_buy_at": latest_buy.get("at") if latest_buy else None,
                    "latest_buy_price_usdc": str(latest_buy_price) if latest_buy_price is not None else None,
                    "latest_buy_price_status": price_status,
                    # Public/legacy quote fields always describe what Frank actually paid.
                    "latest_buy_quote_asset": quote_display["asset"],
                    "latest_buy_quote_quantity": quote_display["quantity"],
                    "latest_buy_original_quote_asset": quote_display["asset"],
                    "latest_buy_original_quote_quantity": quote_display["quantity"],
                    "latest_buy_quote_was_normalized": quote_display["normalized"],
                    "latest_buy_usdc_equivalent": quote_display["usdc_equivalent"],
                    # Synthetic model fields are explicit so API consumers cannot confuse them with payment evidence.
                    "latest_buy_model_quote_asset": model_quote_asset,
                    "latest_buy_model_quote_quantity": model_quote_quantity,
                    "token_decimals": int(latest_buy.get("token_decimals")) if latest_buy and latest_buy.get("token_decimals") is not None else None,
                    "events": events,
                })
            result.sort(key=lambda x: int(x.get("latest_at") or 0), reverse=True)
            return result
        finally:
            db.close()

    def mint_snapshot(self, mint: str) -> dict:
        """Read Frank's exact-person observed state for one mint without creating a signal."""
        person_id=self.person_id
        db = open_production_ro(self.database)
        try:
            row = db.execute(
                "SELECT person_id,mint,body FROM v1_states WHERE person_id=? AND mint=? LIMIT 1",
                (person_id,mint),
            ).fetchone()
            if not row:
                return {"status":"NOT_OBSERVED","mint":mint}
            try:
                state=json.loads(row["body"])
            except (TypeError,ValueError):
                return {"status":"UNAVAILABLE","reason":"STATE_BODY_INVALID","mint":mint}
            events=state.get("events") or []
            latest=events[-1] if events else None
            buys=[event for event in events if event.get("direction")=="BUY"]
            sells=[event for event in events if event.get("direction")=="SELL"]
            signal=db.execute(
                "SELECT signal_type,created_at FROM signals WHERE person_id=? AND mint=? AND episode_id=? ORDER BY rowid DESC LIMIT 1",
                (row["person_id"],mint,state.get("episode_id")),
            ).fetchone()
            return {
                "status":"OBSERVED","person_id":row["person_id"],"mint":mint,
                "episode_id":state.get("episode_id"),"position_state":state.get("state"),
                "current_raw":state.get("current_raw"),"buy_count":len(buys),"sell_count":len(sells),
                "latest_side":latest.get("direction") if latest else None,
                "latest_at":latest.get("at") if latest else None,
                "latest_signature":latest.get("signature") if latest else None,
                "signal_type":signal["signal_type"] if signal else None,
                "signal_at":signal["created_at"] if signal else None,
            }
        finally:
            db.close()

    def review_activity(self, limit: int = 30) -> list[dict]:
        """Expose ambiguous active swap-like facts without promoting them to trades/signals."""
        db = open_production_ro(self.database)
        try:
            try:
                rows=db.execute(
                    """SELECT signature,block_time,body FROM signatures
                       WHERE person_id=?
                         AND json_extract(body,'$.classification')='UNKNOWN_NEEDS_REVIEW'
                         AND (
                           json_extract(body,'$.evidence.mechanical_classification')='ACTIVE_SWAP_LIKE'
                           OR (
                             json_extract(body,'$.frank_is_signer')=1
                             AND json_extract(body,'$.evidence.tx_err') IS NULL
                             AND json_extract(body,'$.evidence.classification_evidence.opposing_economic_flows')=1
                           )
                         )
                       ORDER BY block_time DESC LIMIT ?""",
                    (self.person_id,limit),
                ).fetchall()
            except sqlite3.Error:
                return []
            result=[]
            for row in rows:
                try:body=json.loads(row["body"])
                except (TypeError,ValueError):continue
                evidence=body.get("evidence") or {}
                grouped={}
                for delta in evidence.get("token_balance_deltas") or []:
                    if not delta.get("wallet_owned"):continue
                    try:
                        raw=int(delta.get("delta") or 0);decimals=int(delta.get("decimals"))
                    except (TypeError,ValueError):continue
                    if not raw:continue
                    mint=delta.get("mint")
                    if not mint:continue
                    item=grouped.setdefault(mint,{"mint":mint,"delta_raw":0,"decimals":decimals})
                    if item["decimals"]!=decimals:continue
                    item["delta_raw"]+=raw
                for flow in evidence.get("decoded_transient_token_flows") or []:
                    try:
                        raw=int(flow.get("net_transfer_raw") or 0);decimals=int(flow.get("decimals"))
                    except (TypeError,ValueError):continue
                    mint=flow.get("mint")
                    if not mint or not raw:continue
                    item=grouped.setdefault(mint,{"mint":mint,"delta_raw":0,"decimals":decimals})
                    if item["decimals"]!=decimals:continue
                    item["delta_raw"]+=raw
                assets=[
                    {**item,"delta_raw":str(item["delta_raw"])}
                    for item in grouped.values() if item["delta_raw"]
                ]
                quote_mints={USDC,WSOL,"Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB"}
                result.append({
                    "signature":row["signature"],"block_time":row["block_time"],
                    "classification_reason":body.get("classification_reason"),
                    "residual_flow_candidates":((body.get("classification_details") or {}).get("residual_flow_candidates") or []),
                    "review_scope":(
                        "ACTIVE_SWAP_LIKE"
                        if evidence.get("mechanical_classification")=="ACTIVE_SWAP_LIKE"
                        else "SIGNED_OPPOSING_FLOW_MARKET_UNPROVEN"
                    ),
                    "candidate_mints":[x["mint"] for x in assets if x["mint"] not in quote_mints],
                    "assets":assets,
                    "program_ids":evidence.get("program_ids") or [],
                    "dex_program_interaction":bool((evidence.get("classification_evidence") or {}).get("dex_program_interaction")),
                    "swap_instruction_evidence":bool((evidence.get("classification_evidence") or {}).get("swap_instruction_evidence")),
                    "opposing_economic_flows":bool((evidence.get("classification_evidence") or {}).get("opposing_economic_flows")),
                })
            return result
        finally:
            db.close()

    def recent_trades(self, limit: int = 100) -> list[dict]:
        db = open_production_ro(self.database)
        try:
            rows = db.execute(
                """SELECT t.wallet,t.signature,t.mint,t.episode_id,t.block_time,t.side,t.body
                   FROM trades t
                   JOIN signatures s ON s.wallet=t.wallet AND s.signature=t.signature
                   WHERE s.person_id=?
                   ORDER BY t.block_time DESC LIMIT ?""",
                (self.person_id,limit),
            ).fetchall()
            result = []
            for row in rows:
                item = dict(row)
                trade = json.loads(item["body"])
                item["body"] = trade
                # Display observable cash leg, not a synthetic model conversion.
                original = trade.get("original_quote") or {}
                if trade.get("quote_normalization") and original:
                    asset = original.get("quote_asset")
                    qty = original.get("quote_quantity")
                else:
                    asset = trade.get("quote_asset")
                    try:
                        qty = str(Decimal(str(trade["quote_amount_raw"])) /
                                  (Decimal(10) ** int(trade["quote_decimals"])))
                    except (KeyError, InvalidOperation, ValueError, TypeError):
                        qty = None
                item["observed_quote_asset"] = asset
                item["observed_quote_quantity"] = qty
                amount = _token_quantity(trade)
                item["token_quantity"] = str(amount) if amount is not None else None
                verified_price = _event_price_usdc({**trade, "quote_quantity": qty})
                item["verified_fill_price_usdc"] = str(verified_price) if verified_price is not None else None
                try:
                    after = trade.get("position_after_raw")
                    item["position_after_token"] = (
                        str(Decimal(str(after)) / (Decimal(10) ** int(trade["token_decimals"])))
                        if after is not None else None
                    )
                except (KeyError, InvalidOperation, ValueError, TypeError):
                    item["position_after_token"] = None
                result.append(item)
            return result
        finally:
            db.close()

    def activity_coverage(self, now: float | None = None) -> dict:
        """Count the local index funnel; this is NOT a full-chain RPC audit."""
        now = time.time() if now is None else float(now)
        db = open_production_ro(self.database)
        try:
            start = db.execute(
                "SELECT MIN(block_time),MAX(block_time),COUNT(*) FROM signatures WHERE person_id=?",
                (self.person_id,),
            ).fetchone()
            windows = {}
            for label, seconds in (("24h", 86400), ("7d", 604800), ("30d", 2592000)):
                cutoff = int(now - seconds)
                sig = db.execute(
                    """SELECT COUNT(*) AS total,
                              SUM(CASE WHEN json_extract(body,'$.classification')='ACTIVE_TRADE' THEN 1 ELSE 0 END) AS active,
                              SUM(CASE WHEN json_extract(body,'$.classification')='UNKNOWN_NEEDS_REVIEW' THEN 1 ELSE 0 END) AS pending
                       FROM signatures WHERE person_id=? AND block_time>=?""",
                    (self.person_id,cutoff),
                ).fetchone()
                trades = db.execute(
                    """SELECT COUNT(*) AS total,
                              SUM(CASE WHEN t.side IN ('BUY','ADD','REENTRY') THEN 1 ELSE 0 END) AS buys,
                              SUM(CASE WHEN t.side IN ('SELL','EXIT','SELL_POSITION_UNRESOLVED') THEN 1 ELSE 0 END) AS sells
                       FROM trades t JOIN signatures s ON s.wallet=t.wallet AND s.signature=t.signature
                       WHERE s.person_id=? AND t.block_time>=?""",
                    (self.person_id,cutoff),
                ).fetchone()
                windows[label] = {
                    "indexed_signatures": int(sig["total"] or 0),
                    "active_trade_classifications": int(sig["active"] or 0),
                    "unknown_needs_review": int(sig["pending"] or 0),
                    "other_classifications": max(0,int(sig["total"] or 0)-int(sig["active"] or 0)-int(sig["pending"] or 0)),
                    "recognized_trades": int(trades["total"] or 0),
                    "recognized_buys": int(trades["buys"] or 0),
                    "recognized_sells": int(trades["sells"] or 0),
                }
            return {
                "status":"OK", "person_id":self.person_id,
                "scope":"LOCAL_INDEX_ONLY", "chain_completeness_verified":False,
                "earliest_indexed_block_time":start[0],
                "latest_indexed_block_time":start[1],
                "indexed_signatures_all_time":int(start[2] or 0),
                "windows":windows,
            }
        except sqlite3.Error:
            return {
                "status":"UNAVAILABLE", "scope":"LOCAL_INDEX_ONLY",
                "chain_completeness_verified":False,
                "reason":"SOURCE_LEDGER_COVERAGE_QUERY_FAILED", "windows":{},
            }
        finally:
            db.close()


class SignalViews:
    """Read-only joins of the Frank reader, control decisions and research feed."""

    def _control_query(self, sql: str, params=()):
        if not self.control_db.is_file():
            return []
        db = open_control_ro(self.control_db)
        try:
            return [dict(row) for row in db.execute(sql, params).fetchall()]
        except sqlite3.DatabaseError:
            return []
        finally:
            db.close()

    def runtime(self):
        return self.frank.runtime()

    def candidates(self):
        candidates = self.frank.candidates()
        # candidate_latest is one mutable row per person/mint/episode, refreshed on
        # every evaluation. Immutable decision_events remain transition-only.
        latest = self._control_query(
            "SELECT person_id,mint,episode_id,decision,evaluated_at,body FROM candidate_latest ORDER BY evaluated_at DESC"
        )
        by_key = {(x["person_id"], x["mint"], x["episode_id"]): x for x in latest}
        seen = set()
        for item in candidates:
            item.update(latest_buy_payment_evidence(item))
            key=(item["person_id"], item["mint"], item.get("episode_id"));seen.add(key)
            row = by_key.get(key)
            if row:
                body = json.loads(row["body"])
                item["decision"] = body["decision"]
                item["decision_created_at"] = row["evaluated_at"]
                item["metrics"] = body.get("metrics") or {}
                inputs = body.get("inputs") or {}
                item["decision_quote"] = inputs.get("quote") or {}
                item["reasons"] = body.get("reasons") or []
                item["missing"] = body.get("missing") or []
                item["invalidation"] = body.get("invalidation") or []
            else:
                item["decision"] = "UNASSESSED"
                item["metrics"] = {}
                item["decision_quote"] = {}
        # A SOL-normalized sidecar can legitimately create a follow candidate that
        # does not exist in the frozen production signal table. candidate_latest is
        # the canonical Mission Control view, so expose those rows without writing
        # anything back to Frank production.
        for key,row in by_key.items():
            if key in seen:
                continue
            body=json.loads(row["body"]);inputs=body.get("inputs") or {}
            item={k:inputs.get(k) for k in (
                "person_id","mint","episode_id","pattern","source_signal_id","source_signal_type","source_signal_at",
                "position_state","current_raw","buy_count","sell_count","latest_side","latest_signature","latest_at",
                "latest_buy_at","latest_buy_price_usdc","latest_buy_price_status","latest_buy_quote_asset",
                "latest_buy_quote_quantity","latest_buy_original_quote_asset","latest_buy_original_quote_quantity",
                "latest_buy_quote_was_normalized","latest_buy_usdc_equivalent","latest_buy_amount_predicate",
                "latest_buy_amount_predicate_reason","token_decimals"
            )}
            item.update({
                "decision":body["decision"],"decision_created_at":row["evaluated_at"],
                "metrics":body.get("metrics") or {},"decision_quote":inputs.get("quote") or {},
                "reasons":body.get("reasons") or [],"missing":body.get("missing") or [],
                "invalidation":body.get("invalidation") or [],"candidate_source":"MISSION_CONTROL_OVERLAY",
            })
            candidates.append(item)
        candidates.sort(key=lambda x:int(x.get("latest_at") or 0),reverse=True)
        return candidates

    def _source_snapshot(self, partition):
        try:
            now = time.time()
            candidates = self.candidates()
            runtime = self.frank.runtime()
            if not isinstance(runtime, dict):
                raise ValueError("F01_INVALID_RUNTIME")
            return partition(
                candidates, now=now, runtime_status=runtime.get("status"))
        except (OSError, ValueError, TypeError, KeyError, sqlite3.DatabaseError):
            return {
                "schema_version": 2,
                "scope": "FRANK_LOCAL_INDEX_SOURCE_ONLY_NO_EXECUTION_QUOTE",
                "status": "SOURCE_UNAVAILABLE", "source_recent": None,
                "source_recent_count": None, "not_followed": None,
                "excluded_count": None, "eligible": [],
                "eligible_count": 0, "full_chain_verified": False,
                "current_balance_verified": False,
                "execution_eligibility": "NOT_ASSESSED",
                "live_notification_authorized": False,
            }

    def frank_intelligence(self):
        """Source-only amount-free research observations. No price fetch/sender."""
        observed_at = time.time()
        try:
            # Reuse existing read-only Frank candidate facts, never the MC
            # execution overlay, Jupiter or the provider-backed CA job.
            candidates = self.frank.candidates()
            research = getattr(self, "research", None)
            markets = research.market_rows() if research is not None else {}
            from .market_observations import comparable_usdc_market
            comparable={}
            for candidate in candidates:
                if not isinstance(candidate,dict):raise ValueError("INVALID_CANDIDATE")
                value=comparable_usdc_market(candidate.get("mint"),markets,as_of=observed_at,max_age_seconds=60)
                if value is not None:comparable[candidate["mint"]]=value
            rows = analyze_rows(
                candidates, as_of=observed_at,
                max_market_age_seconds=60, market_observations=comparable,
            )
            for row in rows:
                reference = markets.get(row["mint"])
                if reference is not None:
                    row["market_reference"] = reference
                    # Display the original USD reference separately. Comparisons
                    # require the independently captured USDC/USD reference too.
                    row["price"]["reference_currency"] = reference.get("currency")
                    row["price"]["market_price_usd"] = reference.get("price_usd")
                    converted=comparable.get(row["mint"])
                    row["price"]["comparison_status"] = "SOURCED_REFERENCE_CONVERSION" if converted else "USD_USDC_CONVERSION_UNAVAILABLE"
                    row["price"]["conversion_evidence"] = converted.get("conversion_evidence") if converted else None
                    row["price"]["reference_observed_at"] = reference.get("observed_at")
                    row["price"]["reference_source"] = reference.get("source")
                    try:
                        age=observed_at-float(reference["observed_at"])
                        row["price"]["reference_status"] = "FRESH_CAPTURE" if 0<=age<=60 and reference.get("status")=="OK" else "STALE_OR_UNAVAILABLE"
                    except (KeyError,TypeError,ValueError):
                        row["price"]["reference_status"] = "UNAVAILABLE"
                    row["missing"] = [x for x in row["missing"] if x != "MARKET_REFERENCE_MISSING"]
                    if not converted:row["missing"].append("COMPARABLE_CURRENCY_CONVERSION_UNAVAILABLE")
        except (OSError, ValueError, TypeError, sqlite3.DatabaseError):
            return {
                "status": "SOURCE_UNAVAILABLE", "rows": [],
                "as_of": observed_at, "scope": "FRANK_INDEX_ONLY",
                "reason": "LOCAL_FRANK_SOURCE_UNAVAILABLE",
                "market_reference": "NOT_REQUESTED",
                "live_notification_authorized": False,
            }
        return {
            "status": "LOCAL_SOURCE_RESEARCH_ONLY",
            "as_of": observed_at,
            "scope": "FRANK_INDEX_ONLY_NOT_COMPLETE_CHAIN_OR_CURRENT_BALANCE",
            "source": "EXISTING_FRANK_READONLY_CANDIDATES",
            "market_reference": "CAPTURED_LOCAL_REFERENCES" if markets else "NOT_REQUESTED",
            "live_notification_authorized": False,
            "rows": rows,
        }

    def frank_activity_watch(self):
        """Report local signed activity, including old-mint sales not in candidates.

        Independent research lane: never emits signals or actual notifications.
        """
        observed_at = time.time()
        try:
            trades = self.frank.recent_trades(100)
            candidates = self.frank.candidates()
            return summarize_activity(trades, candidates, as_of=observed_at)
        except (OSError, ValueError, TypeError, sqlite3.DatabaseError):
            return {
                "status": "SOURCE_UNAVAILABLE",
                "scope": "LATEST_100_INDEXED_TRADES_NOT_COMPLETE_CHAIN",
                "captured_at": observed_at,
                "reason": "LOCAL_FRANK_ACTIVITY_SOURCE_UNAVAILABLE",
                "rows": [],
                "notification_authorized": False,
            }
