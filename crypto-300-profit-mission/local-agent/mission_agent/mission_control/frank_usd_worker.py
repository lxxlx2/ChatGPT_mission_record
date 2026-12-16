"""Discover verified Frank payments even when nobody has the buy page open."""
import logging
from threading import Event, Thread
from time import monotonic


_DISCOVERY_SECONDS = 60
_PENDING_SECONDS = 5
_READ_RETRY_SECONDS = 15


class FrankUSDWorker:
    """Drive the same verified projection and deduplicated source used by the UI.

    Rebuild from the ledger and private capture cache on each startup. A full
    sweep also picks up newly qualified older buys, including projected routes
    which have no trades row. Only pending pages need faster local polling.
    """

    def __init__(self, read_page, *, clock=monotonic):
        self._read_page = read_page
        self._clock = clock
        self._stop = Event()
        self._thread = Thread(target=self._run, name="frank-usd-discovery", daemon=True)
        self._discover_at = 0
        self._retries = {}

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join()

    def _read(self, cursor, retries):
        page = self._read_page(days="all", scope="verified", refresh_usd=True, cursor=cursor)
        if page["status"] != "LOCAL_EVIDENCE_ONLY":
            raise ValueError("BUY_PROJECTION_UNAVAILABLE")
        if page.get("usd_pending"):
            delay = page.get("usd_retry_after_seconds", _PENDING_SECONDS)
            retries[page["usd_refresh_cursor"]] = self._clock() + max(1, delay)
        return page["next_cursor"]

    def run_once(self):
        """Process due work and return the delay until the next wakeup."""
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
