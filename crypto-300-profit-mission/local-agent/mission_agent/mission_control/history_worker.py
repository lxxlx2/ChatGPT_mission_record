"""Incremental historical repair, isolated from the alerting ledger and cursor."""
from bisect import bisect_left, insort
from contextlib import closing
import re
import sqlite3
import gzip
import json
from pathlib import Path
import threading
import time

from ..db.connection import transaction
from ..signals.classifier import QUOTE_MINTS
from ..frank.archive import publish
from ..frank.rpc import SolanaRPC, RPC as PUBLIC
from ..signals.independent_recheck import distinct_from_public
from .archived_wallet_facts import _signature, read_archived_fact
from .history_recovery import RecoveryStore, encode, sha, bounds, recovery_error
from .wallet_activity import connect
from .history_witness import CheckedHistory
from .wallet_close_history import WalletCloseHistory

RESTORED = "frank-recovered-originals"


def indexed_row(record):
    return dict(wallet=record["wallet"], sig=record["signature"], slot=record["slot"],
                at=record["block_time"], raw_sha256=record["raw_hash"])


class Neighbours:
    """Index local mint mentions once, then only append new ledger rows.

    Candidate slots are not ownership evidence. Each match is checked against
    the archived original. Ordered insertion also covers late observations.
    """
    def __init__(self):
        self.last = 0
        self.by_key = {}

    def refresh(self, source, wallet):
        for n, slot, body in source.execute("""SELECT rowid,slot,body FROM signatures NOT INDEXED
                WHERE rowid>? AND wallet=? AND person_id='frank' ORDER BY rowid""",
                (self.last, wallet)):
            for key in set(re.findall(r'"([1-9A-HJ-NP-Za-km-z]{32,44})"', body or "")):
                insort(self.by_key.setdefault(key, []), (slot, n))
            self.last = n

    def sides(self, source, row, mint):
        rows = self.by_key.get(mint, ())
        start = bisect_left(rows, (row["slot"],))
        for direction in (range(start-1, -1, -1), range(start, len(rows))):
            yield (source.execute("""SELECT * FROM signatures WHERE rowid=? AND wallet=?
                    AND person_id='frank' AND signature<>?""",
                    (rows[i][1], row["wallet"], row["sig"])).fetchone() for i in direction)


class HistoryWorker:
    """One read-only source, one writer to its own private sidecar.

    Start at a local row boundary. Inspect only new originals and local
    neighbours on the same Mint. No remote bootstrap of old wallet activity.
    """
    def __init__(self, root, wallet, rpc, *, legacy=None, windows=None, targets=None, independent=None, neighbours=None):
        self.root = Path(root).resolve()
        self.wallet, self.rpc, self.legacy = wallet, rpc, legacy
        # Sparse offline exports omit transactions *between* requested
        # windows. Never submit an artificial cross-window gap.
        self.targets = None if targets is None else frozenset(targets)
        self.windows = None if windows is None else {
            (g["wallet"],g["account"],g["mint"],g["left"],g["right"]): g for g in windows}
        self.independent = independent
        self.neighbours = neighbours or Neighbours()
        self.store = RecoveryStore(self.root)
        self.db = self.store.db
        self.restored = self.root / RESTORED
        self.restored.mkdir(exist_ok=True, mode=0o700)
        if self.restored.is_symlink():
            raise ValueError("UNSAFE_REPAIR_DIRECTORY")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS watermark(wallet TEXT PRIMARY KEY, row_number INTEGER, anchor TEXT);
            CREATE TABLE IF NOT EXISTS repairs(wallet TEXT, sig TEXT, expected TEXT, state TEXT,
                due INTEGER DEFAULT 0, failures INTEGER DEFAULT 0, PRIMARY KEY(wallet,sig));
        """)

    def start(self, source):
        head = source.execute("""SELECT rowid,signature FROM signatures WHERE person_id='frank'
                                 AND wallet=? ORDER BY rowid DESC LIMIT 1""", (self.wallet,)).fetchone()
        with transaction(self.db):
            self.db.execute("INSERT OR IGNORE INTO watermark VALUES(?,?,?)",
                            (self.wallet, *(tuple(head) if head else (0, None))))

    def _read(self, row):
        item = read_archived_fact(self.root / "raw", row, legacy_archive_root=self.legacy)
        if item["reason"] == "ARCHIVE_NOT_FOUND":
            item = read_archived_fact(self.restored, row)
        return item

    def _queue(self, row):
        if not _signature(row["sig"]):
            raise ValueError("INVALID_RECOVERY_SIGNATURE")
        with transaction(self.db):
            self.db.execute("INSERT OR IGNORE INTO repairs(wallet,sig,expected,state) VALUES(?,?,?,'PENDING')",
                            (self.wallet, row["sig"], encode(row)))

    def _inspect(self, source, row):
        event = self._read(row)
        if event["status"] != "VERIFIED":
            self._queue(row)
            return
        fact = event["fact"]
        if fact["execution_status"] != "SUCCEEDED":
            return
        for token in fact["token_account_balances"] or []:
            if token["mint"] in QUOTE_MINTS or not token.get("account") or not token.get("program_id"):
                continue
            if self.targets is not None and (token["account"], token["mint"]) not in self.targets:
                continue
            history = WalletCloseHistory([token["mint"]])
            history.add(event)
            self.neighbours.refresh(source, self.wallet)
            for neighbours in self.neighbours.sides(source, row, token["mint"]):
                found = None
                for record in neighbours:
                    if record is None:
                        continue
                    if found is not None and record["slot"] != found:
                        break
                    neighbour = indexed_row(record)
                    item = self._read(neighbour)
                    if item["status"] != "VERIFIED":
                        self._queue(neighbour)
                        break
                    other = item["fact"]
                    if other["execution_status"] == "SUCCEEDED" and any(
                            t["account"] == token["account"] and t["mint"] == token["mint"]
                            for t in other["token_account_balances"] or []):
                        history.add(item)
                        # Same-slot neighbours may precede or follow this
                        # transaction. Include the nearest distinct slot too.
                        if record["slot"] != row["slot"]:
                            found = record["slot"]
            for gap in history.gaps(include_flat=True):
                if gap["account"] == token["account"] and row["sig"] in (gap["left"], gap["right"]):
                    if self.windows is not None:
                        exact = self.windows.get((self.wallet, token["account"],token["mint"],gap["left"],gap["right"]))
                        if exact is None:
                            continue
                        if bounds(exact) != bounds(gap):
                            raise ValueError("HISTORY_WINDOW_MISMATCH")
                        gap = exact
                    self.store.enqueue(gap)

    def discover(self, source, batch=64):
        self.start(source)
        last, anchor = self.db.execute("SELECT row_number,anchor FROM watermark WHERE wallet=?",
                                       (self.wallet,)).fetchone()
        if last and not source.execute("""SELECT 1 FROM signatures WHERE rowid=? AND wallet=?
                                         AND signature=? AND person_id='frank'""",
                                       (last, self.wallet, anchor)).fetchone():
            raise ValueError("HISTORY_LEDGER_REPLACED")
        for record in source.execute("""SELECT rowid,* FROM signatures WHERE rowid>? AND wallet=?
                         AND person_id='frank' ORDER BY rowid LIMIT ?""", (last, self.wallet, batch)):
            self._inspect(source, indexed_row(record))
            with transaction(self.db):
                self.db.execute("UPDATE watermark SET row_number=?,anchor=? WHERE wallet=?",
                                (record["rowid"], record["signature"], self.wallet))
        # Missing from both ledger tables cannot be discovered by their union.
        if self.targets is not None or self.windows is not None:
            # A bounded export cannot authorize other wallet-level repairs.
            return
        if source.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='frank_reference'").fetchone():
            for sig, slot, at, err in source.execute("""SELECT signature,slot,block_time,tx_err FROM frank_reference
                    WHERE wallet=? AND issue IN ('missing_both','missing_ledger')""", (self.wallet,)):
                self._queue(dict(wallet=self.wallet, sig=sig, slot=slot, at=at, err=json.loads(err)))

    def _repair(self, source, task, now, rpc):
        expected = json.loads(task["expected"])
        sig = expected["sig"]
        try:
            local = source.execute("SELECT * FROM signatures WHERE wallet=? AND signature=? AND person_id='frank'",
                                   (self.wallet, sig)).fetchone()
            row = indexed_row(local) if local else expected
            if (row["slot"], row["at"]) != (expected["slot"], expected["at"]):
                raise ValueError("REFERENCE_CHANGED")
            if "raw_sha256" not in row or self._read(row)["status"] != "VERIFIED":
                paired = self.store.require_witness("repair:" + sig, rpc)
                params = [sig, {"commitment":"finalized", "encoding":"jsonParsed",
                                "maxSupportedTransactionVersion":1}]
                tx = rpc.call("getTransaction", params)
                if (not isinstance(tx, dict) or tx["transaction"]["signatures"][0] != sig
                        or type(tx["slot"]) is not int or tx["slot"] != row["slot"] or tx["blockTime"] != row["at"]
                        or "err" not in tx["meta"] or "err" in expected and encode(tx["meta"]["err"]) != encode(expected["err"])
                        or self.wallet not in [k["pubkey"] for k in tx["transaction"]["message"]["accountKeys"]]
                        or row.get("raw_sha256", sha(tx)) != sha(tx)):
                    if paired and tx is not None:
                        rpc.reject("getTransaction", params)
                    raise ValueError("ORIGINAL_NOT_BOUND")
                row["raw_sha256"] = sha(tx)
                path = self.restored / (sig + ".json.gz")
                if not path.exists():
                    publish(path, gzip.compress(encode(tx).encode(), mtime=0))
                if self._read(row)["status"] != "VERIFIED":
                    raise ValueError("REPLAY_FAILED")
                with transaction(self.db):
                    self.db.execute("INSERT OR IGNORE INTO originals VALUES(?,?,?,?)",
                                    (sig, encode(tx).encode(), sha(tx), "dual-rpc" if self.independent is not None else "solana-public"))
            row.pop("last_error", None)
            self._inspect(source, row)
        except (ValueError, RuntimeError, OSError, TypeError, KeyError, IndexError) as exc:
            expected["last_error"] = recovery_error(exc)
            with transaction(self.db):
                self.db.execute("UPDATE repairs SET expected=?,due=?,failures=failures+1 WHERE wallet=? AND sig=?",
                                (encode(expected), now+min(3600, 60*2**min(task["failures"],6)), self.wallet, sig))
            return
        with transaction(self.db):
            self.db.execute("UPDATE repairs SET state='RECOVERED',expected=? WHERE wallet=? AND sig=?",
                            (encode(row), self.wallet, sig))

    def cycle(self, now):
        rpc = (CheckedHistory(self.db, self.rpc, self.independent, now)
               if self.independent is not None else self.rpc)
        with closing(connect(self.root / "forward.sqlite")) as source:
            self.discover(source)
            queued = source.execute("""SELECT count(*) FROM signatures WHERE wallet=? AND person_id='frank'
                                      AND rowid>?""", (self.wallet, self.db.execute(
                                          "SELECT row_number FROM watermark WHERE wallet=?", (self.wallet,)
                                      ).fetchone()[0])).fetchone()[0]
            task = self.db.execute("""SELECT * FROM repairs WHERE wallet=? AND state='PENDING'
                                      AND due<=? ORDER BY due,rowid LIMIT 1""", (self.wallet, now)).fetchone()
            if task:
                self._repair(source, task, now, rpc)
            else:
                self.store.tick(rpc, now, source="dual-rpc" if self.independent is not None else "solana-public")
        counts = dict(self.db.execute("SELECT state,count(*) FROM jobs GROUP BY state"))
        repairs = dict(self.db.execute("SELECT state,count(*) FROM repairs WHERE wallet=? GROUP BY state", (self.wallet,)))
        pending = queued + sum(counts.get(k,0) for k in ("BODY","PAGE","UNRESOLVED")) + repairs.get("PENDING",0)
        checks = (dict(self.db.execute("SELECT status,count(*) FROM witness_checks GROUP BY status"))
                  if self.independent is not None else None)
        deferred = self.db.execute("SELECT COUNT(*) FROM jobs WHERE state='EMPTY_INDEX' AND reason='EMPTY_RECHECK'").fetchone()[0]
        failed = self.db.execute("""SELECT expected FROM repairs WHERE wallet=? AND state='PENDING'
                                    AND failures>0 ORDER BY due DESC LIMIT 1""", (self.wallet,)).fetchone()
        reason = self.db.execute("""SELECT reason FROM jobs WHERE failures>0 AND reason IS NOT NULL
                                    ORDER BY due DESC LIMIT 1""").fetchone()
        last_error = json.loads(failed[0]).get("last_error") if failed else None
        return dict(last_error=last_error or (reason[0] if reason else None), witness=checks,
                    deferred_empty_checks=deferred, status="PENDING" if pending else "IDLE",
                    outstanding=pending, uninspected=queued, windows=counts, originals=repairs,
                    full_chain_verified=False, checked_at=now)


def retry_summary(exc):
    reason = ("SQLite:" + getattr(exc, "sqlite_errorname", "ERROR")
              if isinstance(exc, sqlite3.Error) else recovery_error(exc))
    return dict(status="RETRY_PENDING", last_error=reason, full_chain_verified=False)


class BackgroundHistory:
    """Opt-in only. No remote reads or sidecar on the default Scanner path."""
    def __init__(self, root, wallet, endpoint=None):
        self.secondary = endpoint if endpoint and distinct_from_public(endpoint) else None
        self.root, self.wallet = root, wallet
        self.thread = None
        self.neighbours = Neighbours()
        self.stop = threading.Event()
        self.summary = {"status":"STARTING"}
        worker = HistoryWorker(root, wallet, None)
        with closing(worker.db), closing(connect(worker.root / "forward.sqlite")) as source:
            worker.start(source)

    def _sleep(self, delay):
        if self.stop.wait(delay):
            raise InterruptedError

    def _cycle(self):
        try:
            secondary = SolanaRPC(endpoint=self.secondary, sleep=self._sleep) if self.secondary else None
            worker = HistoryWorker(self.root, self.wallet, SolanaRPC(endpoint=PUBLIC, sleep=self._sleep),
                                   independent=secondary, neighbours=self.neighbours)
            with closing(worker.db):
                self.summary = worker.cycle(int(time.time()))
        except Exception as exc:
            self.summary = retry_summary(exc)

    def tick(self):
        if not self.stop.is_set() and (self.thread is None or not self.thread.is_alive()):
            self.thread = threading.Thread(target=self._cycle, name="frank-history")
            self.thread.start()
        return dict(self.summary, source_count=2 if self.secondary else 1)

    def close(self):
        self.stop.set()
        if self.thread is not None:
            self.thread.join()
        return dict(self.summary, source_count=2 if self.secondary else 1)
