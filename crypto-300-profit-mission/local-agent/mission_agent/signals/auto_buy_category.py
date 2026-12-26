"""Capture exact-Mint CoinGecko evidence in the Frank Scanner's ledger."""
from collections import Counter
import json
import re
import time

from ..db.connection import transaction
from .buy_admission import EXCLUDED_MINTS, exact_mint, prove_buy, proven_trade_leg, qualification, signed_swap_evidence
from .category_capture import _MAX_MINTS, capture
from .category_evidence import _CONFLICT, _parse, read_category_evidence, read_scanner_category_evidence
from .classifier import event_trades
from .policy import BUY_DELIVERY_MAX_AGE_SECONDS

_TERMINAL = {"VERIFIED_MEME", "EXCLUDED"}
_AUTH_FAULT = {"SOURCE_AUTH_REQUIRED", "SOURCE_FORBIDDEN", "SOURCE_REDIRECT_REFUSED"}
_RETRY = {
    "SOURCE_UNAVAILABLE", "SOURCE_HTTP_UNAVAILABLE", "SOURCE_RATE_LIMIT",
    "SOURCE_RECEIPT_UNUSABLE",
}
# Network failures must not spin through the backlog in one scanner cycle.
# A provider Retry-After can raise this interval.
_RETRY_SECONDS = 60
# A missing listing or missing category may resolve later. Rechecks update
# evidence only, after the original buy is too old for any V1 notification.
_RECHECK_DELAYS = (4 * 3600, 12 * 3600, 86400, 3 * 86400, 7 * 86400)
_KEYLESS_INTERVAL = 15
_KEYLESS_SOURCE = "coingecko-keyless"
_CATEGORY_SCHEMA = """
    CREATE TABLE IF NOT EXISTS buy_category_route_cursor(
      id INTEGER PRIMARY KEY CHECK(id=1), signature_rowid INTEGER NOT NULL
    );
    -- Older workers skipped isolated late trades when advancing the route
    -- cursor. Revisit only those signatures, once per queue. On first install
    -- both queues start at the existing head, just like the route cursor.
    CREATE TABLE IF NOT EXISTS buy_category_late_cursor(
      mode TEXT PRIMARY KEY, signature_rowid INTEGER NOT NULL
    );
    INSERT OR IGNORE INTO buy_category_late_cursor(mode,signature_rowid)
    SELECT mode, CASE WHEN EXISTS(SELECT 1 FROM buy_category_route_cursor WHERE id=1)
                      THEN 0 ELSE (SELECT coalesce(max(rowid),0) FROM signatures) END
    FROM (SELECT 'keyless' AS mode UNION ALL SELECT 'demo');
    INSERT OR IGNORE INTO buy_category_route_cursor(id,signature_rowid)
    SELECT 1,coalesce(max(rowid),0) FROM signatures;
    CREATE TABLE IF NOT EXISTS buy_category_auto(
      mint TEXT PRIMARY KEY, last_buy_slot INTEGER NOT NULL, attempted_buy_slot INTEGER,
      retry_at INTEGER, outcome TEXT, receipt TEXT
    );
    CREATE TABLE IF NOT EXISTS buy_category_source_state(
      key TEXT PRIMARY KEY, retry_at INTEGER NOT NULL
    );
"""


def _retry_schedule(outcome, ended, wait, recheck_round):
    if outcome in ("SOURCE_NO_RECORD", "PENDING"):
        delay = _RECHECK_DELAYS[min(recheck_round, len(_RECHECK_DELAYS) - 1)]
        delay = max(delay, wait or 0, max(BUY_DELIVERY_MAX_AGE_SECONDS.values()) + 1)
        return ended + delay, min(recheck_round + 1, len(_RECHECK_DELAYS))
    if outcome in _RETRY:
        return ended + max(_RETRY_SECONDS, wait or 0), recheck_round
    if outcome in ("CAPTURE_DEADLINE", "REQUEST_RESERVED"):
        return None, recheck_round
    return None, 0


def _manual_qualification(path, at):
    if path is None:
        return {}
    try:
        return qualification(path, at)
    except FileNotFoundError:
        return {}


def _already_qualified(mint, manual, local, discovered):
    if mint in manual:
        return True
    return any(asset is not None and (asset.status in _TERMINAL or asset.source == _CONFLICT)
               for asset in (local.get(mint), discovered.get(mint)))


def _late_mints(event, row):
    """Recover only classification candidates, never restore the ledger trade."""
    original = event.get("late_trade_evidence")
    if (not isinstance(original, dict) or row["alert_reason"] != "LATE_ACTIVE_TRADE_REVIEW"
            or event.get("person_id") != row["person_id"]):
        return
    # Copy only fields explicitly isolated by Scanner._capture. An embedded
    # event cannot override signer, transaction identity or balance evidence.
    restored = {**event, **{k: original.get(k) for k in
                            ("classification", "classification_reason", "trade", "trade_legs")}}
    identity = {key: row[key] for key in ("wallet", "signature", "slot", "block_time", "raw_hash")}
    if not signed_swap_evidence(restored, **identity):
        return
    balances = event["evidence"].get("token_balance_deltas")
    if not isinstance(balances, list):
        return
    # Bind the restored target to the original wallet change too. Sum by
    # Mint before comparing because one transaction can buy it several times.
    changes, bought, sold = Counter(), Counter(), Counter()
    for balance in balances:
        if isinstance(balance, dict) and balance.get("wallet_owned") is True:
            delta = balance.get("delta")
            if (not isinstance(delta, str) or not re.fullmatch(r"-?[0-9]{1,30}", delta)
                    or not exact_mint(balance.get("mint")) or type(balance.get("decimals")) is not int):
                return
            changes[balance["mint"], balance["decimals"]] += int(delta)
    for leg in event_trades(restored):
        if not isinstance(leg, dict) or not exact_mint(leg.get("mint")):
            return
        mint, index = leg["mint"], leg.get("leg_index")
        if leg.get("direction") == "SELL":
            # A sale can reduce the net change of a proven purchase in the
            # same transaction. Never use an unbound amount to offset a buy.
            sale = proven_trade_leg(restored, mint, index, "SELL")
            if sale is None:
                return
            sold[mint, sale["token_decimals"]] += int(sale["token_amount_raw"])
        elif prove_buy(restored, mint=mint, leg_index=index, allow_unpriced=True, **identity):
            bought[mint, leg["token_decimals"]] += int(leg["token_amount_raw"])
    for key, amount in bought.items():
        if key in changes and amount - sold[key] == changes[key]:
            yield key[0]


def _signature_buys(db, mode):
    """Advance each cursor in the transaction that queues the proven buys."""
    route, late, latest = db.execute("""
        SELECT r.signature_rowid,l.signature_rowid,(SELECT coalesce(max(rowid),0) FROM signatures)
        FROM buy_category_route_cursor r, buy_category_late_cursor l WHERE r.id=1 AND l.mode=?
    """, (mode,)).fetchone()
    if latest <= min(route, late):
        return
    rows = db.execute("""
        SELECT rowid,wallet,signature,slot,block_time,raw_hash,body,alert_reason,person_id FROM signatures
        WHERE rowid>? AND rowid<=? AND person_id='frank'
          AND ((rowid>? AND alert_reason='LATE_ACTIVE_TRADE_REVIEW') OR
               (rowid>? AND instr(body,'research_buy')))
        ORDER BY rowid
    """, (min(route, late), latest, late, route))
    for row in rows:
        try:
            event = json.loads(row["body"])
        except (TypeError, ValueError):
            continue
        if not isinstance(event, dict):
            continue
        evidence = event.get("evidence")
        if (event.get("classification") != "UNKNOWN_NEEDS_REVIEW" or event.get("trade") or event.get("trade_legs")
                or event.get("frank_is_signer") is not True or not isinstance(evidence, dict)
                or evidence.get("wallet_is_signer") is not True or evidence.get("tx_err", False) is not None
                or evidence.get("raw_transaction_sha256") != row["raw_hash"]
                or any(s.get(key) != row[key] for s in (event, evidence)
                       for key in ("wallet", "signature", "slot", "block_time"))):
            continue
        if event.get("classification_reason") == "LATE_ACTIVE_TRADE_REVIEW":
            if row["rowid"] > late:
                for mint in _late_mints(event, row):
                    yield mint, row["slot"], row["block_time"], True
            continue
        if row["rowid"] <= route:
            continue
        fact = event.get("research_buy")
        if (isinstance(fact, dict) and exact_mint(fact.get("mint")) and fact["mint"] not in EXCLUDED_MINTS
                and fact.get("signature") == row["signature"] and fact.get("slot") == row["slot"]
                and fact.get("at") == row["block_time"]):
            yield fact["mint"], row["slot"], row["block_time"], False
    db.execute("UPDATE buy_category_route_cursor SET signature_rowid=? WHERE id=1", (latest,))
    db.execute("UPDATE buy_category_late_cursor SET signature_rowid=? WHERE mode=?", (latest, mode))


class AutoBuyCategory:
    """Discover candidates from durable BUY rows, with a single Scanner-owned writer."""

    def __init__(self, db, *, api_key, manual_path=None, receipt_path=None, collect=capture, clock=time.time):
        self.db = db
        self.api_key = api_key
        self.manual_path = manual_path
        self.receipt_path = receipt_path
        self.collect = collect
        self.clock = clock
        self.source_fault = None
        db.executescript(_CATEGORY_SCHEMA)
        with transaction(db):
            if not any(row[1] == "recheck_round" for row in db.execute("PRAGMA table_info(buy_category_auto)")):
                db.execute("ALTER TABLE buy_category_auto ADD COLUMN recheck_round INTEGER NOT NULL DEFAULT 0")

    def refresh(self):
        at = int(self.clock())
        if self.source_fault is not None:
            return {"status": self.source_fault, "requests": 0}
        local = read_category_evidence(self.receipt_path, at)
        manual = _manual_qualification(self.manual_path, at)
        # An additional buy can expedite an unlisted Mint, never a rate limit.
        candidates = self.db.execute("""
            SELECT t.mint, max(s.slot) FROM trades t
            JOIN signatures s USING(wallet,signature)
            WHERE s.person_id='frank' AND t.side IN ('BUY','ADD','REENTRY')
              AND s.block_time BETWEEN 1 AND ? AND s.slot>=0 GROUP BY t.mint
        """, (at,)).fetchall()
        with transaction(self.db):
            for mint, slot, _, late in _signature_buys(self.db, "demo"):
                candidates.append((mint, slot))
                if late:
                    # A delayed signature can be older than the last attempt.
                    # Wake a legacy, unscheduled 404 only for this proven Mint.
                    self.db.execute("""
                        UPDATE buy_category_auto SET retry_at=0 WHERE mint=?
                          AND retry_at IS NULL AND outcome IN ('SOURCE_NO_RECORD','PENDING')
                    """, (mint,))
            self.db.executemany("""
                INSERT INTO buy_category_auto(mint,last_buy_slot) VALUES(?,?)
                ON CONFLICT(mint) DO UPDATE SET last_buy_slot=excluded.last_buy_slot, recheck_round=0,
                    retry_at=CASE WHEN outcome IN ('SOURCE_NO_RECORD','PENDING') THEN NULL ELSE retry_at END
                WHERE excluded.last_buy_slot>buy_category_auto.last_buy_slot
            """, [(mint, stamp) for mint, stamp in candidates if exact_mint(mint) and mint not in EXCLUDED_MINTS])

        backoff = self.db.execute(
            "SELECT retry_at FROM buy_category_source_state WHERE key='coingecko-demo'"
        ).fetchone()
        if backoff and backoff[0] > at:
            return {"status": "SOURCE_BACKOFF", "requests": 0}
        discovered = read_scanner_category_evidence(self.db, at)
        # Older ledgers stored unusable receipts without a retry deadline.
        waiting = self.db.execute("""
            SELECT mint,last_buy_slot,recheck_round FROM buy_category_auto
            WHERE attempted_buy_slot IS NULL OR retry_at<=?
               OR (retry_at IS NULL AND (
                   attempted_buy_slot<last_buy_slot OR outcome='SOURCE_RECEIPT_UNUSABLE'
               ))
            ORDER BY coalesce(attempted_buy_slot,0), last_buy_slot DESC, mint
        """, (at,))
        selected = {}
        for mint, stamp, recheck_round in waiting:
            if _already_qualified(mint, manual, local, discovered):
                continue
            selected[mint] = (stamp, recheck_round)
            if len(selected) == _MAX_MINTS:
                break
        waiting.close()
        if not selected:
            return {"status": "CURRENT", "requests": 0}

        outcomes = {}
        bundle, _ = self.collect(list(selected), api_key=self.api_key, clock=self.clock,
                                 on_result=lambda mint, status, delay: outcomes.update({mint: (status, delay)}))
        ended = int(self.clock())
        receipts = {}
        for row in bundle["records"]:
            parsed = _parse(row, ended)
            if parsed and parsed[0] in selected:
                receipts[parsed[0]] = json.dumps(row, ensure_ascii=False, separators=(",", ":"))
        attempts = 0
        status = "CURRENT"
        with transaction(self.db):
            for mint, (outcome, wait) in outcomes.items():
                if mint not in selected or outcome == "CAPTURE_DEADLINE":
                    continue
                attempts += 1
                stamp, prior_round = selected[mint]
                retry_at, next_round = _retry_schedule(outcome, ended, wait, prior_round)
                self.db.execute("""
                    UPDATE buy_category_auto SET attempted_buy_slot=?, retry_at=?, outcome=?,
                        receipt=coalesce(?,receipt), recheck_round=? WHERE mint=?
                """, (stamp, retry_at, outcome, receipts.get(mint), next_round, mint))
                if outcome == "SOURCE_RATE_LIMIT":
                    status = outcome
                    self.db.execute("""
                        INSERT INTO buy_category_source_state(key,retry_at) VALUES('coingecko-demo',?)
                        ON CONFLICT(key) DO UPDATE SET retry_at=excluded.retry_at
                    """, (retry_at,))
                if outcome in _AUTH_FAULT:
                    self.source_fault = outcome
                    status = outcome
                    # A repaired key or configuration can retry on service restart.
                    self.db.execute("UPDATE buy_category_auto SET attempted_buy_slot=NULL WHERE mint=?", (mint,))
        return {"status": status, "requests": attempts, "receipts": len(receipts)}


class KeylessBuyCategory:
    """Look up unknown Mints only after a new, scanner-proven Frank buy."""

    def __init__(self, db, *, manual_path=None, receipt_path=None, collect=capture, clock=time.time):
        self.db = db
        self.manual_path = manual_path
        self.receipt_path = receipt_path
        self.collect = collect
        self.clock = clock
        db.executescript(_CATEGORY_SCHEMA + """
            CREATE TABLE IF NOT EXISTS buy_category_keyless_cursor(
              id INTEGER PRIMARY KEY CHECK(id=1), trade_rowid INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS buy_category_keyless_pending(
              mint TEXT PRIMARY KEY, trade_rowid INTEGER NOT NULL, buy_slot INTEGER NOT NULL,
              block_time INTEGER NOT NULL, outcome TEXT, retry_at INTEGER
            );
            INSERT OR IGNORE INTO buy_category_keyless_cursor(id,trade_rowid)
            SELECT 1,coalesce(max(rowid),0) FROM trades;
        """)
        with transaction(db):
            columns = {row[1] for row in db.execute("PRAGMA table_info(buy_category_keyless_pending)")}
            if "retry_at" not in columns:
                db.execute("ALTER TABLE buy_category_keyless_pending ADD COLUMN retry_at INTEGER")
            if "recheck_round" not in columns:
                # Only new responses schedule rechecks. Old 404s stay local.
                db.execute("ALTER TABLE buy_category_keyless_pending ADD COLUMN recheck_round INTEGER NOT NULL DEFAULT 0")
            # Old versions saved the error without a deadline. The shared source
            # cooldown still applies before the original buy can be retried.
            db.executemany("""UPDATE buy_category_keyless_pending SET retry_at=0
                              WHERE retry_at IS NULL AND outcome=?""", [(status,) for status in _RETRY])

    def _discover_routes(self):
        if not self.db.execute("""
            SELECT 1 FROM signatures
            WHERE rowid>(SELECT min(r.signature_rowid,l.signature_rowid)
                         FROM buy_category_route_cursor r,buy_category_late_cursor l
                         WHERE r.id=1 AND l.mode='keyless') LIMIT 1
        """).fetchone():
            return
        with transaction(self.db):
            for mint, slot, block_time, late in _signature_buys(self.db, "keyless"):
                self.db.execute("""
                    INSERT INTO buy_category_keyless_pending(mint,trade_rowid,buy_slot,block_time)
                    VALUES(?,0,?,?) ON CONFLICT(mint) DO UPDATE SET
                    buy_slot=excluded.buy_slot, block_time=excluded.block_time, trade_rowid=0,
                    outcome=NULL, retry_at=NULL, recheck_round=0
                    WHERE outcome IN ('SOURCE_NO_RECORD','PENDING')
                      AND (excluded.buy_slot>buy_slot OR (? AND retry_at IS NULL))
                """, (mint, slot, block_time, late))

    def _discover(self):
        self._discover_routes()
        # A concurrent commit after this read is picked up by the next cycle.
        if self.db.execute("""
            SELECT 1 FROM trades
            WHERE rowid>(SELECT trade_rowid FROM buy_category_keyless_cursor WHERE id=1) LIMIT 1
        """).fetchone() is None:
            return
        with transaction(self.db):
            floor = self.db.execute("SELECT trade_rowid FROM buy_category_keyless_cursor WHERE id=1").fetchone()[0]
            latest = self.db.execute("SELECT coalesce(max(rowid),0) FROM trades").fetchone()[0]
            if latest <= floor:
                return
            rows = self.db.execute("""
                SELECT t.rowid AS trade_rowid, t.mint, t.body AS leg, s.body AS event,
                       s.wallet,s.signature,s.slot,s.block_time,s.raw_hash
                FROM trades t JOIN signatures s USING(wallet,signature)
                WHERE t.rowid>? AND s.person_id='frank' AND t.side IN ('BUY','ADD','REENTRY')
                  AND t.block_time=s.block_time
                ORDER BY t.rowid
            """, (floor,))
            for row in rows:
                try:
                    event, leg = json.loads(row["event"]), json.loads(row["leg"])
                except (TypeError, ValueError):
                    continue
                if not isinstance(leg, dict) or leg.get("mint") != row["mint"] or leg.get("direction") != "BUY":
                    continue
                index = leg.get("leg_index")
                if index is not None and type(index) is not int:
                    continue
                identity = {key: row[key] for key in ("wallet", "signature", "slot", "block_time", "raw_hash", "mint")}
                if prove_buy(event, **identity, allow_unpriced=True, leg_index=index) is None:
                    continue
                self.db.execute("""
                    INSERT INTO buy_category_keyless_pending(mint,trade_rowid,buy_slot,block_time) VALUES(?,?,?,?)
                    ON CONFLICT(mint) DO UPDATE SET trade_rowid=excluded.trade_rowid,
                      buy_slot=excluded.buy_slot, block_time=excluded.block_time,
                      outcome=CASE WHEN retry_at IS NOT NULL AND outcome NOT IN ('SOURCE_NO_RECORD','PENDING')
                                   THEN outcome ELSE NULL END,
                      retry_at=CASE WHEN outcome IN ('SOURCE_NO_RECORD','PENDING') THEN NULL ELSE retry_at END,
                      recheck_round=0
                    WHERE excluded.trade_rowid>buy_category_keyless_pending.trade_rowid
                """, (row["mint"], row["trade_rowid"], row["slot"], row["block_time"]))
            self.db.execute("UPDATE buy_category_keyless_cursor SET trade_rowid=? WHERE id=1", (latest,))

    def refresh(self):
        self._discover()
        at = int(self.clock())
        waiting = self.db.execute("""
            SELECT mint,buy_slot,recheck_round FROM buy_category_keyless_pending
            WHERE (outcome IS NULL OR outcome='REQUEST_RESERVED' OR retry_at<=?) AND block_time<=?
            ORDER BY recheck_round>0, coalesce(retry_at,block_time), trade_rowid
        """, (at, at)).fetchall()
        backoff = self.db.execute(
            "SELECT retry_at FROM buy_category_source_state WHERE key=?", (_KEYLESS_SOURCE,)
        ).fetchone()
        # A single rate-limited mint isn't due yet. Still report the source
        # cooldown across restarts, without reporting routine pacing as a 429.
        if backoff and backoff[0] > at and (waiting or self.db.execute("""
            SELECT 1 FROM buy_category_keyless_pending
            WHERE outcome='SOURCE_RATE_LIMIT' AND retry_at>? LIMIT 1
        """, (at,)).fetchone()):
            return {"status": "SOURCE_BACKOFF", "requests": 0}
        if not waiting:
            return {"status": "CURRENT", "requests": 0}
        local = read_category_evidence(self.receipt_path, at)
        manual = _manual_qualification(self.manual_path, at)
        for mint, slot, recheck_round in waiting:
            if _already_qualified(mint, manual, local, read_scanner_category_evidence(self.db, at, mint=mint)):
                self.db.execute("""UPDATE buy_category_keyless_pending
                                   SET outcome='ALREADY_CLASSIFIED', retry_at=NULL, recheck_round=0
                                   WHERE mint=?""", (mint,))
                continue
            return self._capture_pending(mint, slot, at, recheck_round)
        return {"status": "CURRENT", "requests": 0}

    def notification_status(self, signal):
        """Bind a waiting notification to the exact new Frank buy being classified."""
        if signal["person_id"] != "frank":
            return None
        row = self.db.execute("""
            SELECT p.outcome FROM buy_category_keyless_pending p
            JOIN trades t ON t.rowid=p.trade_rowid AND t.mint=p.mint
            JOIN signatures s ON s.wallet=t.wallet AND s.signature=t.signature
            WHERE p.mint=? AND p.trade_rowid>0 AND s.signature=? AND s.person_id='frank'
        """, (signal["mint"], signal["triggering_signature"])).fetchone()
        if row is None:
            return None
        outcome = row["outcome"]
        return "WAITING" if outcome in (None, "REQUEST_RESERVED") or outcome in _RETRY else outcome

    def _capture_pending(self, mint, slot, at, recheck_round):
        # The source cooldown survives a crash. Until the outcome and receipt commit
        # together, this read-only GET can resume for the same recorded buy.
        with transaction(self.db):
            self.db.execute("UPDATE buy_category_keyless_pending SET outcome='REQUEST_RESERVED', retry_at=NULL WHERE mint=?", (mint,))
            self.db.execute("""
                INSERT INTO buy_category_source_state(key,retry_at) VALUES(?,?)
                ON CONFLICT(key) DO UPDATE SET retry_at=excluded.retry_at
            """, (_KEYLESS_SOURCE, at + _KEYLESS_INTERVAL))
        outcomes = {}
        bundle, _ = self.collect([mint], api_key=None, keyless=True, clock=self.clock,
                                 on_result=lambda key, status, wait: outcomes.update({key: (status, wait)}))
        ended = int(self.clock())
        outcome, wait = outcomes.get(mint, ("REQUEST_RESERVED", None))
        receipt = None
        for row in bundle["records"]:
            parsed = _parse(row, ended)
            if parsed and parsed[0] == mint:
                receipt = json.dumps(row, ensure_ascii=False, separators=(",", ":"))
                break
        deadline = ended + max(_RETRY_SECONDS, wait or 0)
        retry_at, next_round = _retry_schedule(outcome, ended, wait, recheck_round)
        with transaction(self.db):
            self.db.execute("UPDATE buy_category_keyless_pending SET outcome=?, retry_at=?, recheck_round=? WHERE mint=?",
                            (None if outcome == "CAPTURE_DEADLINE" else outcome,
                             retry_at, next_round, mint))
            if outcome == "SOURCE_RATE_LIMIT" or outcome in _AUTH_FAULT or (outcome in _RETRY and wait is not None):
                self.db.execute("UPDATE buy_category_source_state SET retry_at=? WHERE key=?",
                                (deadline, _KEYLESS_SOURCE))
            if receipt is not None:
                self.db.execute("""
                    INSERT INTO buy_category_auto(mint,last_buy_slot,attempted_buy_slot,outcome,receipt)
                    VALUES(?,?,?,?,?) ON CONFLICT(mint) DO UPDATE SET
                      receipt=excluded.receipt, outcome=excluded.outcome,
                      last_buy_slot=max(last_buy_slot, excluded.last_buy_slot),
                      attempted_buy_slot=excluded.attempted_buy_slot
                """, (mint, slot, slot, outcome, receipt))
        status = outcome if outcome.startswith("SOURCE_") or outcome in ("CAPTURE_DEADLINE", "REQUEST_RESERVED") else "CURRENT"
        return {"status": status, "requests": int(outcome != "CAPTURE_DEADLINE"), "receipts": int(receipt is not None)}
