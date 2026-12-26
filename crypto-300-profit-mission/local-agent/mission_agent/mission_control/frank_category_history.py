"""Solana Frank history, isolated from Scanner, alert admission and delivery.

Only the background worker can populate this database. All joins start at
the *pending* buy projection (including legacy archive recovery). The only
public reads are the free directory and an unambiguous CoinGecko ID.
"""
from collections import Counter, defaultdict
from contextlib import closing
import hashlib
from http.client import HTTPException
import json
import logging
from pathlib import Path
import sqlite3
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request

from ..db.connection import connect, transaction
from ..signals.buy_admission import EXCLUDED_MINTS, exact_mint
from ..signals.category_capture import _open, _retry_after
from ..signals.category_evidence import _CONFLICT, _MAX_RESPONSE_BYTES, read_scanner_category_evidence
from ..signals.runtime_io import parse_unique_json
from .frank_category_index import DIRECTORY, HISTORY_NAME, detail_url, match_directory, parse_detail
from .wallet_activity import connect as read_only

_DAY = 86400
_LEASE = 120
_SCHEMA = """
CREATE TABLE IF NOT EXISTS history_queue(
 mint TEXT PRIMARY KEY, buys INTEGER NOT NULL, scope TEXT NOT NULL,
 active INTEGER NOT NULL, outcome TEXT, retry_at INTEGER NOT NULL,
 coin_id TEXT, directory_at INTEGER, failures INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS history_source(
 id INTEGER PRIMARY KEY CHECK(id=1), retry_at INTEGER NOT NULL DEFAULT 0,
 lease_until INTEGER NOT NULL DEFAULT 0, generation INTEGER NOT NULL DEFAULT 0,
 failures INTEGER NOT NULL DEFAULT 0, outcome TEXT
);
INSERT OR IGNORE INTO history_source(id) VALUES(1);
CREATE TABLE IF NOT EXISTS history_receipts(
 mint TEXT NOT NULL, observed_at INTEGER NOT NULL, digest TEXT NOT NULL, record TEXT NOT NULL,
 PRIMARY KEY(mint,digest)
);
CREATE TABLE IF NOT EXISTS current_directory(
 id INTEGER PRIMARY KEY CHECK(id=1), observed_at INTEGER NOT NULL, digest TEXT NOT NULL, body BLOB NOT NULL
);
"""


def _fetch(url):
    with _open(Request(url, headers={"Accept": "application/json"}), timeout=30) as response:
        if response.geturl() != url:
            raise ValueError("UNEXPECTED_CATEGORY_REDIRECT")
        limit = 32 * 1024 * 1024 if url == DIRECTORY else _MAX_RESPONSE_BYTES
        raw = response.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("CATEGORY_RESPONSE_TOO_LARGE")
        return raw


def _scanner(database, now, *, completing_mint=None):
    """Observe, never reserve, live work. Untimed legacy misses can migrate."""
    owned, priority, cooldown = set(), False, 0
    with closing(read_only(database)) as db:
        db.execute("BEGIN")
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        # In keyless mode buy_category_auto is the receipt store, NOT another
        # runnable queue. A historical Demo deadline there can be stale forever.
        keyless = "buy_category_keyless_pending" in tables
        table = "buy_category_keyless_pending" if keyless else "buy_category_auto"
        if table in tables:
            fields = {r[1] for r in db.execute(f"PRAGMA table_info({table})")}
            retry = "retry_at" if "retry_at" in fields else "NULL"
            # Mirror the active Scanner's selection. Terminal outcomes without
            # usable proof cannot claim an address still visible on #pending.
            eligible = "outcome IS NULL OR outcome='REQUEST_RESERVED'"
            if not keyless and {"attempted_buy_slot", "last_buy_slot"} <= fields:
                eligible = ("attempted_buy_slot IS NULL OR (" + retry + " IS NULL AND "
                            "(attempted_buy_slot<last_buy_slot OR outcome='SOURCE_RECEIPT_UNUSABLE'))")
            for mint, due, ready in db.execute(f"SELECT mint,{retry},({eligible}) FROM {table}"):
                scheduled = type(due) is int and due >= 0
                if ready or scheduled:
                    owned.add(mint)
                    priority |= bool(ready or due <= now)
        # A new buy can finish while the independent history request is in
        # flight. Only a validated result can supersede it after the live job
        # has already left the runnable queue.
        if completing_mint and "buy_category_auto" in tables:
            current = read_scanner_category_evidence(db, now, mint=completing_mint).get(completing_mint)
            if current and (current.status != "PENDING" or current.source == _CONFLICT):
                owned.add(completing_mint)
        for cursor, column, data in (
                ("buy_category_keyless_cursor", "trade_rowid", "trades"),
                ("buy_category_route_cursor", "signature_rowid", "signatures")):
            if cursor in tables and db.execute(
                    f"SELECT 1 FROM {data} WHERE rowid>(SELECT {column} FROM {cursor} WHERE id=1) LIMIT 1"
            ).fetchone():
                priority = True
        # During an upgrade, the old route cursor may already be at the
        # head before Scanner has queued isolated late buys. Do not race its
        # first pass. The inactive category mode must not block history.
        if "buy_category_late_cursor" in tables and db.execute("""
                SELECT 1 FROM signatures
                WHERE rowid>(SELECT max(signature_rowid) FROM buy_category_late_cursor)
                  AND person_id='frank' AND alert_reason='LATE_ACTIVE_TRADE_REVIEW' LIMIT 1
        """).fetchone():
            priority = True
        if "buy_category_source_state" in tables:
            cooldown = db.execute(
                "SELECT coalesce(max(retry_at),0) FROM buy_category_source_state WHERE key='coingecko-keyless'"
            ).fetchone()[0]
    return owned, priority, cooldown


def _map_directory(db, raw, observed_at, now):
    """One complete directory serves every due Mint. Keep existing retry deadlines."""
    pending = [r[0] for r in db.execute("""
        SELECT mint FROM history_queue WHERE active AND retry_at<=?
        AND (coin_id IS NULL OR directory_at<=? OR directory_at>?)""", (now, now - _DAY, now))]
    matches = match_directory(parse_unique_json(raw, require_dict=False, duplicate_error=(ValueError, "duplicate JSON key")), pending)
    for mint in pending:
        db.execute("""UPDATE history_queue SET coin_id=?,directory_at=?,outcome=?,
                      retry_at=CASE WHEN ? THEN retry_at ELSE ? END WHERE mint=?""",
                   (matches.get(mint), observed_at, "MATCHED" if mint in matches else "NO_UNIQUE_MATCH",
                    mint in matches, observed_at + _DAY, mint))


def _use_cached_directory(db, now):
    if not db.execute("""SELECT 1 FROM history_queue WHERE active AND retry_at<=?
                         AND (coin_id IS NULL OR directory_at<=? OR directory_at>?) LIMIT 1""",
                      (now, now - _DAY, now)).fetchone():
        return
    saved = db.execute("SELECT * FROM current_directory WHERE observed_at>? AND observed_at<=?",
                       (now - _DAY, now)).fetchone()
    if saved and isinstance(saved["body"], bytes) and hashlib.sha256(saved["body"]).hexdigest() == saved["digest"]:
        try:
            _map_directory(db, saved["body"], saved["observed_at"], now)
        except (ValueError, RecursionError):
            # A bad cache cannot prove absence. Refresh using the public directory.
            pass


class FrankCategoryHistory:
    def __init__(self, buys, database, control_root, *, fetch_url=_fetch, clock=time.time, interval=60):
        self.buys, self.database = buys, Path(database)
        self.path = Path(control_root) / HISTORY_NAME
        self.fetch_url, self.clock, self.interval = fetch_url, clock, max(15, int(interval))
        self._stop = threading.Event()
        self._discover_at = 0

    def _connect(self):
        if (self.path.is_symlink() or self.path.exists() and
                (not self.path.is_file() or self.path.stat().st_nlink != 1 or self.path.samefile(self.database))):
            raise ValueError("INVALID_HISTORY_DATABASE")
        db = connect(self.path)
        try:
            db.executescript(_SCHEMA)
            return db
        except BaseException:
            db.close()
            raise

    def discover(self):
        """Commit a complete projection or nothing. Never retire on a failed page."""
        cursor, seen = None, set()
        events, scopes = defaultdict(set), {}
        while True:
            page = self.buys(days="all", scope="pending", cursor=cursor, history_projection=True)
            if page.get("status") != "LOCAL_EVIDENCE_ONLY" or page.get("scope") != "pending":
                raise ValueError("INCOMPLETE_PENDING_PROJECTION")
            for row in page["rows"]:
                mint, scope = row["mint"], row["_history_scope"]
                if (not exact_mint(mint) or mint in EXCLUDED_MINTS or
                        scopes.setdefault(mint, scope) != scope or
                        scope not in ("LOOKUP", "RECHECK", "MANUAL", "CONFLICT")):
                    raise ValueError("INCONSISTENT_HISTORY_PROJECTION")
                events[mint].add(row["_event_key"])
            cursor = page["next_cursor"]
            if cursor is None:
                break
            if not cursor or cursor in seen:
                raise ValueError("INVALID_HISTORY_CURSOR")
            seen.add(cursor)

        now = int(self.clock())
        live, _, _ = _scanner(self.database, now)
        counts = Counter(dict.fromkeys(("mints", "buys", "live_mints", "live_buys",
                                         "blocked_mints", "blocked_buys", "lookup_mints", "lookup_buys",
                                         "recheck_mints", "recheck_buys"), 0))
        with closing(self._connect()) as db, transaction(db):
            db.execute("UPDATE history_queue SET active=0 WHERE active=1")
            for mint, keys in events.items():
                scope = scopes[mint]
                group = ("blocked" if scope in ("MANUAL", "CONFLICT") else
                         "live" if mint in live else scope.lower())
                counts[group + "_mints"] += 1
                counts[group + "_buys"] += len(keys)
                if group in ("live", "blocked"):
                    continue
                counts["mints"] += 1
                counts["buys"] += len(keys)
                db.execute("""
                    INSERT INTO history_queue(mint,buys,scope,active,retry_at) VALUES(?,?,?,1,?)
                    ON CONFLICT(mint) DO UPDATE SET buys=excluded.buys,scope=excluded.scope,active=1
                """, (mint, len(keys), scope, now))
        self._discover_at = now + 900
        return dict(counts)

    def _reserve(self, db, now):
        with transaction(db):
            source = db.execute("SELECT * FROM history_source").fetchone()
            if max(source["lease_until"], source["retry_at"]) > now:
                return "SOURCE_BACKOFF"
            _use_cached_directory(db, now)
            row = db.execute("""SELECT * FROM history_queue WHERE active AND retry_at<=?
                                ORDER BY retry_at, mint LIMIT 1""", (now,)).fetchone()
            if not row:
                return "IDLE"
            owned, priority, cooldown = _scanner(self.database, now)
            if priority or cooldown > now or row["mint"] in owned:
                return "LIVE_PRIORITY"
            use_id = row["coin_id"] and now - _DAY < row["directory_at"] <= now
            url = detail_url(row["coin_id"]) if use_id else DIRECTORY
            if not url:
                raise ValueError("INVALID_HISTORY_ID")
            db.execute("UPDATE history_source SET generation=generation+1, lease_until=?", (now + _LEASE,))
            return row, url, source["generation"] + 1

    def _finish(self, db, row, url, generation, raw, error, wait):
        now = int(self.clock())
        mint = row["mint"]
        with transaction(db):
            source = db.execute("SELECT * FROM history_source").fetchone()
            if source["generation"] != generation:
                return "LEASE_LOST"
            if error:
                specific = url != DIRECTORY and error in ("NO_RECORD", "INVALID_RESPONSE")
                failures = 0 if specific else source["failures"] + 1
                delay = max(wait, self.interval, min(3600, 60 * 2 ** min(6, failures - 1)) if failures else 0)
                db.execute("""UPDATE history_source SET lease_until=0,outcome=?,failures=?,retry_at=?""",
                           (error, failures, now + delay))
                if url != DIRECTORY:
                    # An unlisted ID or mismatched Mint must not starve unrelated IDs.
                    item_delay = max(delay, (_DAY if error == "NO_RECORD" else 4 * 3600) if specific else 0)
                    db.execute("""UPDATE history_queue SET outcome=?,retry_at=?,failures=failures+1
                                  WHERE mint=?""", (error, now + item_delay, mint))
                return error

            if url == DIRECTORY:
                _map_directory(db, raw, now, now)
                db.execute("INSERT OR REPLACE INTO current_directory VALUES(1,?,?,?)",
                           (now, hashlib.sha256(raw).hexdigest(), raw))
                status = "DIRECTORY"
            else:
                record = dict(mint=mint, id=row["coin_id"], url=url, observed_at=now,
                              sha256=hashlib.sha256(raw).hexdigest(), body=raw.decode())
                pair = parse_detail(record, now)
                if pair is None:
                    raise ValueError("INVALID_HISTORY_RECEIPT")
                asset = pair[1]
                owned, _, _ = _scanner(self.database, now, completing_mint=mint)
                active = db.execute("SELECT active FROM history_queue WHERE mint=?", (mint,)).fetchone()[0]
                if mint in owned or not active:
                    status = "SUPERSEDED"
                else:
                    status = "CONFLICT" if asset.source == _CONFLICT else asset.status
                    db.execute("INSERT OR IGNORE INTO history_receipts VALUES(?,?,?,?)",
                               (mint, now, record["sha256"], json.dumps(record, ensure_ascii=False)))
                db.execute("""UPDATE history_queue SET outcome=?,retry_at=?,failures=0,active=? WHERE mint=?""",
                           (status, now + _DAY, int(status == "PENDING"), mint))
            db.execute("""UPDATE history_source SET lease_until=0,retry_at=?,failures=0,outcome=?""",
                       (now + self.interval, status))
            return status

    def run_once(self):
        now = int(self.clock())
        with closing(self._connect()) as db:
            source = db.execute("SELECT * FROM history_source").fetchone()
            if max(source["lease_until"], source["retry_at"]) > now:
                # Provider backoff must not pause local queue migration.
                if now >= self._discover_at:
                    self.discover()
                return dict(status="SOURCE_BACKOFF", requests=0)
            if (now >= self._discover_at or db.execute(
                    "SELECT 1 FROM history_queue WHERE active AND retry_at<=? LIMIT 1", (now,)).fetchone()):
                self.discover()
            ticket = self._reserve(db, int(self.clock()))
            if isinstance(ticket, str) or self._stop.is_set():
                return dict(status=ticket if isinstance(ticket, str) else "STOPPED", requests=0)
            row, url, generation = ticket
            try:
                raw = self.fetch_url(url)
                status = self._finish(db, row, url, generation, raw, None, 0)
            except HTTPError as exc:
                error = ("RATE_LIMITED" if exc.code == 429 else
                         "NO_RECORD" if exc.code == 404 and url != DIRECTORY else "SOURCE_ERROR")
                wait = _retry_after(exc.headers, self.clock) or 0
                exc.close()
                status = self._finish(db, row, url, generation, None, error, wait)
            except (HTTPException, OSError, ValueError, RecursionError) as exc:
                error = "INVALID_RESPONSE" if isinstance(exc, (ValueError, RecursionError)) else "SOURCE_ERROR"
                status = self._finish(db, row, url, generation, None, error, 0)
            return dict(status=status, requests=1)

    def _run(self):
        while not self._stop.is_set():
            try:
                self.run_once()
            except (ValueError, OSError, sqlite3.Error, KeyError, TypeError) as exc:
                logging.warning("Frank history discovery deferred (%s)", type(exc).__name__)
            self._stop.wait(self.interval)

    def __enter__(self):
        self._thread = threading.Thread(target=self._run, name="frank-category-history", daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *args):
        self._stop.set()
        self._thread.join(timeout=35)
