"""Preserve proven payments independently of classification and browser activity."""
from contextlib import closing
import logging
from threading import Event, Thread
from time import monotonic, time

from ..signals.runtime_io import atomic_json, parse_unique_json, read_regular_file_bytes
from .frank_buys import payment_windows
from .wallet_activity import connect
from .wallet_activity_paging import _source


_DISCOVERY_SECONDS = 60
_PENDING_SECONDS = 5
_READ_RETRY_SECONDS = 15


class NewPayments:
    """Only signatures appended after first activation, including late arrivals.

    Keep a fixed lower fence. Restart reconstructs outstanding work against
    validated captures and persisted throttles, never a stored list of URLs.
    """
    def __init__(self, state, source, public, *, clock=time):
        self.database, self.control = state.frank.database, state.control_root
        self.archive = state.evidence_manifests
        self.source, self.public, self.clock = source, public, clock
        self.after = self.binding = None
        self.retry_ids, self.pending = {}, {}

    def _start(self, binding, high):
        path = self.control / "frank-usd-start-v1.json"
        try:
            saved = parse_unique_json(read_regular_file_bytes(path, max_bytes=512))
        except FileNotFoundError:
            saved = {"source": binding, "after": high}
            atomic_json(path, saved)
        floor = saved.get("after")
        if saved.get("source") != binding or type(floor) is not int or not 0 <= floor <= high:
            raise ValueError("INVALID_PAYMENT_FENCE")
        self.binding, self.after = binding, floor

    def _discover(self, now):
        binding = _source(self.database)
        with closing(connect(self.database)) as db:
            db.execute("BEGIN")
            high = db.execute("SELECT coalesce(max(rowid),0) FROM signatures").fetchone()[0]
            if _source(self.database) != binding:
                raise ValueError("PAYMENT_SOURCE_CHANGED")
            if self.after is None:
                self._start(binding, high)
            if self.binding != binding or self.after > high:
                raise ValueError("PAYMENT_SOURCE_CHANGED")
            ids = []
            for i, second in db.execute(
                    "SELECT rowid,block_time FROM signatures NOT INDEXED "
                    "WHERE rowid>? AND person_id='frank' ORDER BY rowid DESC",
                    (self.after,)):
                if type(second) is int and second > now:
                    self.retry_ids[i] = second
                else:
                    ids.append(i)
            ids.extend(i for i, due in self.retry_ids.items() if due <= now)
            retry = set()
            keys = payment_windows(db, ids, self.archive.archive_root, self.archive.legacy_archive_root,
                                   self.control / "frank-buy-usd-evidence.json", now, retry) if ids else ()
        for i in ids:
            self.retry_ids.pop(i, None)
        self.retry_ids.update(dict.fromkeys(retry, now + _READ_RETRY_SECONDS))
        self.after = high
        # A fresh acquisition goes first even if its original block time is old.
        self.pending = {**{key: key[1] + 15 for key in keys}, **self.pending}

    def poll(self):
        now = int(self.clock())
        self._discover(now)
        due = [key for key, deadline in self.pending.items() if deadline <= now]
        if due:
            states = self.source.lookup_or_queue(due, priority=True)
            for key, state in states.items():
                if (key[0] == "USDC" and self.pending[key] == key[1] + 15
                        and state["status"] != "OBSERVED_SECOND_CONVERSION"
                        and state.get("reason") != "IN_SECOND_PRICES_DISAGREE"):
                    self.public.preserve(key[1])
                if state["status"] in {"PENDING", "DEFERRED", "RETRYABLE"} or state.get("repair_pending"):
                    self.pending[key] = now + max(1, state.get("retry_after_seconds", _PENDING_SECONDS))
                else:
                    del self.pending[key]


class FrankUSDWorker:
    """Drive the same verified projection and deduplicated source used by the UI.

    Rebuild from the ledger and private capture cache on each startup. A full
    sweep also picks up newly qualified older buys, including projected routes
    which have no trades row. Only pending pages need faster local polling.
    """

    def __init__(self, read_page, *, clock=monotonic, payments=None):
        self._read_page = read_page
        self._payments, self._next_poll_at = payments, 0
        self._clock = clock
        self._stop = Event()
        self._thread = Thread(target=self._run, name="frank-usd-discovery", daemon=True)
        self._discover_at = 0
        self._retries = {}

    def __enter__(self):
        self._poll_payments()  # Pin the initial signature fence before serving requests.
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join()

    def _read(self, cursor, retries):
        self._poll_payments()  # A long verified sweep must not monopolize discovery.
        page = self._read_page(days="all", scope="verified", refresh_usd=True, cursor=cursor)
        if page["status"] != "LOCAL_EVIDENCE_ONLY":
            raise ValueError("BUY_PROJECTION_UNAVAILABLE")
        if page.get("usd_pending"):
            delay = page.get("usd_retry_after_seconds", _PENDING_SECONDS)
            retries[page["usd_refresh_cursor"]] = self._clock() + max(1, delay)
        return page["next_cursor"]

    def _poll_payments(self):
        if self._payments is None or self._clock() < self._next_poll_at:
            return
        self._next_poll_at = self._clock() + 2
        try:
            self._payments.poll()
        except Exception as exc:
            logging.getLogger(__name__).warning("Frank payment discovery retry (%s)", type(exc).__name__)

    def run_once(self):
        """Process due work and return the delay until the next wakeup."""
        self._poll_payments()
        delay = self._verified()
        return delay if self._payments is None else min(delay, max(0, self._next_poll_at - self._clock()))

    def _verified(self):
        now = self._clock()
        try:
            if now >= self._discover_at:
                retries = {}
                cursor = None
                while not self._stop.is_set():
                    cursor = self._read(cursor, retries)
                    if not cursor:
                        break
                self._retries = retries
                self._discover_at = self._clock() + _DISCOVERY_SECONDS
            else:
                for cursor, deadline in list(self._retries.items()):
                    if deadline <= now and not self._stop.is_set():
                        del self._retries[cursor]
                        self._read(cursor, self._retries)
        except Exception as exc:
            # A concurrent change of ledger or qualification can invalidate
            # pagination. Rebuild from page one without killing the worker.
            logging.getLogger(__name__).warning("Frank USD discovery retry (%s)", type(exc).__name__)
            self._discover_at = self._clock() + _READ_RETRY_SECONDS
            return _READ_RETRY_SECONDS
        deadline = min(self._discover_at, min(self._retries.values(), default=self._discover_at))
        return max(0, deadline - self._clock())

    def _run(self):
        while not self._stop.is_set():
            self._stop.wait(self.run_once())
