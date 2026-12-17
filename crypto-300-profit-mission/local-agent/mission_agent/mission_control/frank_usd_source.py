"""Exact-second payment-asset observations for local Frank buys."""
from collections import deque
from dataclasses import dataclass
from decimal import Decimal
import fcntl
from email.utils import parsedate_to_datetime
import hashlib
import json
import math
from http.client import HTTPException
import os
from pathlib import Path
import stat
import tempfile
from threading import Lock, Thread
import time
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from ..signals.historical_usd_tick import (
    _MAX_CAPTURE, bridge_url, capture_url, observe_bridge_tick, observe_usd_tick,
    observe_usdc_window, usdc_window_urls, merge_slices, observe_slice, slice_url, window_bounds,
)
from ..signals.reconciliation import _object
from .frank_usd_cross import cross_observation


_TIMEOUT = 5
_RETRY_SECONDS = 15
_MAX_PENDING = 30  # One buy page, including the currently active request.
_SOURCE_COOLDOWN_SECONDS = 60
_CONCLUSIVE_MISSES = {"NO_TRADE_IN_SECOND", "IN_SECOND_PRICES_DISAGREE", "SOURCE_WINDOW_SATURATED"}
_OBSERVED = "OBSERVED_SECOND_CONVERSION"


@dataclass(frozen=True)
class _Request:
    url: str
    venue: str | None
    bounds: tuple | None = None
    damaged: tuple | None = None

    @property
    def window(self):
        return "window:" + hashlib.sha256(self.url.encode("ascii")).hexdigest()

    @property
    def source(self):
        return self.venue if self.venue in ("binance_us", "bitfinex") else "kraken"


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _capture_keys(keys):
    urls = {}
    for key in keys:
        if not isinstance(key, (tuple, list)) or len(key) != 2:
            continue
        asset, second = key
        try:
            urls[asset, second] = capture_url(asset, second)
        except (ValueError, OverflowError, OSError):
            continue
    return urls


def _read_response(response):
    length = response.headers.get("Content-Length")
    if length is not None:
        if not isinstance(length, str) or not length.isascii() or not length.isdecimal() or len(length) > 10:
            raise ValueError("CAPTURE_INVALID")
        length = int(length)
        if length > _MAX_CAPTURE:
            raise ValueError("CAPTURE_INVALID")
    deadline = time.monotonic() + _TIMEOUT
    read = getattr(response, "read1", None) or response.read
    raw = bytearray()
    while len(raw) <= _MAX_CAPTURE:
        if time.monotonic() >= deadline:
            raise TimeoutError
        chunk = read(min(64 * 1024, _MAX_CAPTURE + 1 - len(raw)))
        if not chunk:
            if length is not None and len(raw) != length:
                raise ValueError("CAPTURE_INVALID")
            return bytes(raw)
        raw.extend(chunk)
    raise ValueError("CAPTURE_INVALID")


def _retry_after(headers, now):
    value = headers.get("Retry-After") if headers is not None else None
    if isinstance(value, str) and value.isascii():
        value = value.strip()
        if value.isdecimal() and len(value) <= 10:
            return now + int(value)
        try:
            date = parsedate_to_datetime(value)
            if date.tzinfo is not None:
                return max(now, date.timestamp())
        except (ValueError, OverflowError, OSError):
            pass
    return now + _SOURCE_COOLDOWN_SECONDS


class FrankUSDSource:
    """Read private captures or enqueue new requests from the Dashboard."""

    def __init__(self, control_root, *, opener=None, clock=time.time, enable_supplements=False,
                 verify_supplements=False):
        self.public_root = Path(control_root) / "frank-public-coverage-v1"
        self._root = Path(control_root) / "frank-buy-usd-cache-v1"
        self._opener = opener if opener is not None else build_opener(_NoRedirects()).open
        self._clock = clock
        self._automatic = enable_supplements
        # Pinned verification still requires the original complete evidence set.
        # Automatic collection can publish an independently verified quote while
        # repairing another window. Both modes validate any capped window.
        self._strict = verify_supplements or enable_supplements
        self._venue_ready = {}
        self._failures = {}
        self._lock = Lock()
        self._queue = deque()
        self._pending = set()
        self._retry = {}
        self._source_retry_at = 0
        self._thread = None
        if self._strict:
            self._restore_limits()

    def _restore_limits(self):
        """Rate limits survive a local restart. Never persist wallet or trade identifiers."""
        try:
            if self._root.is_symlink():
                return
            path = self._root / ".market-retry.json"
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
            with os.fdopen(fd, "rb") as file:
                if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                    return
                delays = json.loads(file.read(_MAX_CAPTURE))
            if not isinstance(delays, dict):
                return
            for venue, expiry in delays.items():
                if (venue not in ("kraken", "binance_us", "bitfinex")
                        and not (venue.startswith("window:") and len(venue) == 71)):
                    continue
                if type(expiry) in (int, float) and math.isfinite(expiry) and expiry > self._clock():
                    self._venue_ready[venue] = max(self._venue_ready.get(venue, 0), expiry)
            self._source_retry_at = self._venue_ready.get("kraken", 0)
        except (ValueError, OverflowError, OSError, RecursionError):
            return

    def _save_limits(self):
        try:
            self._root.mkdir(mode=0o700, exist_ok=True)
            if self._root.is_symlink():
                return
            fd = os.open(self._root / ".market-retry.lock",
                         os.O_RDWR | os.O_CREAT | os.O_NONBLOCK | os.O_NOFOLLOW, 0o600)
            try:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    return
                fcntl.flock(fd, fcntl.LOCK_EX)
                self._restore_limits()
                with tempfile.NamedTemporaryFile(dir=self._root, delete=False) as tmp:
                    try:
                        now = self._clock()
                        tmp.write(json.dumps({k: v for k, v in self._venue_ready.items() if v > now}).encode())
                        tmp.flush()
                        os.fsync(tmp.fileno())
                        tmp.close()
                        os.replace(tmp.name, self._root / ".market-retry.json")
                    finally:
                        Path(tmp.name).unlink(missing_ok=True)
            finally:
                os.close(fd)
        except OSError:
            # Continue honoring the in-memory limits on read-only volumes.
            pass

    def _ready_at(self, job):
        return max(self._venue_ready.get(job.source, 0), self._venue_ready.get(job.window, 0))

    def _path(self, key):
        asset, second = key
        return self._root / f"{asset}-{second}.capture"

    @staticmethod
    def _interpret(key, url, venue, raw):
        if venue is None:
            return observe_usd_tick(*key, url=url, raw=raw)
        if "/" in venue:
            return observe_bridge_tick(venue, key[1], url=url, raw=raw)
        return observe_usdc_window(key[1], url=url, raw=raw)

    def _capture_path(self, key, venue, bounds):
        path = self._path(key)
        if venue:
            path = path.with_suffix(f".{venue.replace('/', '_')}.capture")
        if bounds is not None:
            path = path.with_suffix(f".{bounds[0]}-{bounds[1]}.capture")
        return path

    @staticmethod
    def _version(info):
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)

    def _read_window(self, key, url, venue, work, bounds=None):
        path = self._capture_path(key, venue, bounds)
        expected_url = url.encode("ascii")
        try:
            if self._root.is_symlink():
                raise OSError("USD_CACHE_DIRECTORY_REQUIRED")
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
            except FileNotFoundError:
                if work is not None:
                    work.append(_Request(url, venue, bounds))
                return None
            with os.fdopen(fd, "rb") as file:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_CAPTURE + len(expected_url) + 66:
                    raise OSError("USD_CACHE_FILE_REQUIRED")
                payload = file.read(info.st_size)
                if len(payload) != info.st_size or self._version(info) != self._version(os.fstat(fd)):
                    raise OSError("USD_CACHE_READ_INCOMPLETE")
        except OSError:
            return {"status": "RETRYABLE", "reason": "CACHE_READ_FAILED",
                    "retry_after_seconds": _RETRY_SECONDS}
        try:
            stored_url, digest, raw = payload.split(b"\n", 2)
            if stored_url != expected_url or digest != hashlib.sha256(raw).hexdigest().encode("ascii"):
                raise ValueError
            row = (self._interpret(key, url, venue, raw) if bounds is None
                   else observe_slice(key, venue, bounds, url=url, raw=raw))
            if row["status"] != _OBSERVED and row.get("reason") not in _CONCLUSIVE_MISSES:
                raise ValueError
        except (ValueError, RecursionError):
            # No writes or recovery on a cache-only read. An explicit refresh
            # must compare this exact failed version after validating its replacement.
            if venue and not self._automatic:
                return {"status": "UNAVAILABLE", "reason": "CAPTURE_INVALID", "terminal": True}
            if work is not None:
                damaged = (self._version(info), hashlib.sha256(payload).hexdigest())
                work.append(_Request(url, venue, bounds, damaged))
            return None

        row["source_sha256"] = digest.decode("ascii")
        if row["status"] == _OBSERVED:
            return row
        row["terminal"] = True
        if row["reason"] != "SOURCE_WINDOW_SATURATED" or not self._strict:
            return row
        # A capped parent cannot be replaced or treated as an empty window.
        # Keep its bytes, persist disjoint child windows and resume from disk.
        lo, hi = bounds or window_bounds(venue)
        if bounds is None:
            row = observe_slice(key, venue, (lo, hi), url=url, raw=raw)
        if not row.get("_rows") or lo == hi:
            return {"status": "UNAVAILABLE", "reason": "SOURCE_WINDOW_SATURATED", "terminal": True}
        mid = (lo + hi) // 2
        children = []
        for half in ((lo, mid), (mid + 1, hi)):
            child = self._read_window(key, slice_url(key, venue, half), venue, work, half)
            if child is None or child.get("status") == "RETRYABLE":
                return child
            children.append(child)
        return merge_slices(row, children)

    def _read_capture(self, key, url, *, venue=None, work=None):
        row = self._read_window(key, url, venue, work)
        if row is None or row["status"] == "RETRYABLE":
            return row
        row.pop("_rows", None)
        if row["status"] == _OBSERVED:
            if venue and "/" in venue:
                return row
            return {field: row[field] for field in
                    ("status", "usd_per_quote_unit", "source", "source_at", "source_sha256")}
        if not venue:
            row.pop("source_sha256", None)
        return row

    def _automatic_usdc(self, key, url, work):
        """Keep quote eligibility separate from outstanding collection work."""
        jobs = []
        primary = self._read_capture(key, url, work=jobs)
        rows = [primary]
        direct = primary and primary["status"] == _OBSERVED
        # Normally try Kraken first. If it is unavailable, complete both
        # independent windows. If it later recovers, still check the receipts
        # already collected during the outage for contradicting prices.
        for venue, target in usdc_window_urls(key[1]).items():
            extra = []
            rows.append(self._read_capture(key, target, venue=venue, work=extra))
            jobs.extend(j for j in extra if not direct or j.damaged or j.bounds)
        quotes = [r for r in rows if r and r["status"] == _OBSERVED]
        conflicts = any(r and r.get("reason") == "IN_SECOND_PRICES_DISAGREE" for r in rows)
        if conflicts or len({Decimal(r["usd_per_quote_unit"]) for r in quotes}) > 1:
            return {"status": "UNAVAILABLE", "reason": "IN_SECOND_PRICES_DISAGREE", "terminal": True}
        blocked = next((r for r in rows if r and r["status"] != _OBSERVED
                        and r.get("reason") != "NO_TRADE_IN_SECOND"), None)
        if quotes:
            result = quotes[0]
        else:
            # A split window may need many retries. It must not block the
            # independent cross routes. Prefer a fresh direct request first.
            bridge_jobs = []
            cross = self._cross(key, bridge_jobs)
            if cross.get("reason") == "IN_SECOND_PRICES_DISAGREE":
                if work is not None:
                    work.extend(bridge_jobs)
                return cross
            if not jobs or all(j.bounds or j.damaged or self._ready_at(j) > self._clock()
                               for j in jobs):
                jobs.extend(bridge_jobs)
            result = cross if cross["status"] == _OBSERVED else None
            if not result and not jobs:
                return blocked or cross
        if work is not None:
            work.extend(jobs)
        if result is None:
            return None
        if blocked:
            result = dict(result, reason=blocked.get("reason"))
            if blocked["status"] == "RETRYABLE":
                result.update(repair_pending=True, retry_after_seconds=_RETRY_SECONDS)
        return result

    def _cached(self, key, url, work=None):
        if key[0] == "USDC" and self._automatic:
            return self._automatic_usdc(key, url, work)
        primary = self._read_capture(key, url, work=work)
        if key[0] != "USDC" or not primary or primary.get("reason") != "NO_TRADE_IN_SECOND":
            return primary
        # A missing primary, a conflict and an empty second are distinct outcomes.
        # Do not publish a partial answer while a second venue might disagree.
        selected = blocked = None
        missing = False
        for venue, target in usdc_window_urls(key[1]).items():
            row = self._read_capture(key, target, venue=venue, work=work)
            if not row:
                missing = True
                continue
            if row.get("reason") == "NO_TRADE_IN_SECOND":
                continue
            if row["status"] != _OBSERVED:
                # A terminal or temporarily unreadable market cannot provide
                # a price, but the independent receipt should still be kept.
                blocked = row
                continue
            if selected and Decimal(row["usd_per_quote_unit"]) != Decimal(selected["usd_per_quote_unit"]):
                return {"status": "UNAVAILABLE", "reason": "IN_SECOND_PRICES_DISAGREE", "terminal": True}
            selected = row
        if blocked:
            return blocked
        if missing:
            if self._strict:
                return {"status": "UNAVAILABLE", "reason": "SUPPLEMENT_INCOMPLETE"}
            return selected or primary
        if selected:
            return selected
        cross = self._cross(key, work)
        if cross.get("next_pair"):
            if self._strict:
                return {"status": "UNAVAILABLE", "reason": "CROSS_INCOMPLETE"}
            return primary
        return cross

    def _cross(self, key, work=None):
        def read(pair):
            row = self._read_capture(key, bridge_url(pair, key[1]), venue=pair, work=work)
            # During automatic recovery an absent bridge that has not been
            # checked is different from a broken/saturated one under repair.
            if (row is None and self._automatic and work
                    and (work[-1].damaged or work[-1].bounds or work[-1].window in self._venue_ready)):
                return {"status": "RETRYABLE", "reason": "BRIDGE_UNDER_REPAIR"}
            return row
        return cross_observation(key[1], read, independent=self._automatic)

    def _install_repair(self, path, temporary, damaged):
        version, digest = damaged
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as original:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise OSError("USD_CACHE_FILE_REQUIRED")
            # Writers that observed the same damaged inode serialize on that
            # inode. A newly published valid receipt is always link-only.
            fcntl.flock(fd, fcntl.LOCK_EX)
            if (self._version(os.fstat(fd)) != version
                    or hashlib.sha256(original.read(version[2])).hexdigest() != digest
                    or self._version(path.lstat()) != version):
                raise FileExistsError
            backup = path.with_name(f"{path.name}.corrupt-{digest}-{version[1]}")
            try:
                os.link(path, backup, follow_symlinks=False)
            except FileExistsError:
                if not os.path.samestat(backup.lstat(), os.fstat(fd)):
                    raise
            if (not os.path.samestat(path.lstat(), os.fstat(fd))
                    or not os.path.samestat(backup.lstat(), os.fstat(fd))
                    or hashlib.sha256(os.pread(fd, version[2], 0)).hexdigest() != digest):
                raise FileExistsError
            os.replace(temporary, path)

    def _persist(self, key, url, raw, *, missing_only=True, venue=None, bounds=None, damaged=None):
        self._root.mkdir(mode=0o700, exist_ok=True)
        if self._root.is_symlink():
            raise OSError("USD_CACHE_DIRECTORY_REQUIRED")
        path = self._capture_path(key, venue, bounds)
        with tempfile.NamedTemporaryFile(dir=self._root, prefix=".capture-", delete=False) as file:
            temporary = Path(file.name)
            try:
                file.write(url.encode("ascii") + b"\n")
                file.write(hashlib.sha256(raw).hexdigest().encode("ascii") + b"\n")
                file.write(raw)
                file.flush()
                os.fsync(file.fileno())
                file.close()
                if damaged is None:
                    os.link(temporary, path)
                else:
                    self._install_repair(path, temporary, damaged)
            finally:
                temporary.unlink(missing_ok=True)

    def import_capture(self, asset, second, *, url, raw, sha256):
        """Install one pinned exact-second backfill, without contacting Kraken or overwriting data."""
        key = (asset, second)
        if (url != capture_url(asset, second) or not isinstance(raw, bytes)
                or hashlib.sha256(raw).hexdigest() != sha256):
            raise ValueError("USD_CAPTURE_IDENTITY_MISMATCH")
        observed = observe_usd_tick(asset, second, url=url, raw=raw)
        if observed["status"] != _OBSERVED and observed.get("reason") != "NO_TRADE_IN_SECOND":
            raise ValueError("USD_CAPTURE_NOT_DEFINITIVE")
        try:
            self._persist(key, url, raw, missing_only=True)
        except FileExistsError:
            existing = self._read_capture(key, url)
            if existing and ((existing["status"] == _OBSERVED and existing["source_sha256"] == sha256)
                             or existing.get("reason") == observed.get("reason") == "NO_TRADE_IN_SECOND"):
                return "ALREADY_PRESENT"
            raise ValueError("USD_CAPTURE_CONFLICT") from None
        return observed.get("reason", observed["status"])

    def import_usdc_supplement(self, second, *, url, raw, sha256):
        """Attach a pinned market response only to a previously verified empty Kraken second."""
        key = ("USDC", second)
        original = self._read_capture(key, capture_url(*key))
        if not original or original.get("reason") != "NO_TRADE_IN_SECOND":
            raise ValueError("VERIFIED_EMPTY_SECOND_REQUIRED")
        venue = next((k for k, v in usdc_window_urls(second).items() if v == url), None)
        if not venue or not isinstance(raw, bytes) or hashlib.sha256(raw).hexdigest() != sha256:
            raise ValueError("USD_CAPTURE_IDENTITY_MISMATCH")
        observed = observe_usdc_window(second, url=url, raw=raw)
        if observed["status"] != _OBSERVED and observed.get("reason") not in _CONCLUSIVE_MISSES:
            raise ValueError("USD_CAPTURE_NOT_DEFINITIVE")
        try:
            self._persist(key, url, raw, missing_only=True, venue=venue)
        except FileExistsError:
            row = self._read_capture(key, url, venue=venue)
            if row and row.get("source_sha256") == sha256:
                return "ALREADY_PRESENT"
            raise ValueError("USD_CAPTURE_CONFLICT") from None
        return observed.get("reason", observed["status"])

    def cached_observations(self, keys):
        return {key: self._cached(key, url) for key, url in _capture_keys(keys).items()}

    def cached_rates(self, keys):
        """Return cached rates only, without starting a worker or touching the source."""
        rates = {}
        for key, url in _capture_keys(keys).items():
            row = self._cached(key, url)
            if row and row["status"] == _OBSERVED:
                rates[key] = Decimal(row["usd_per_quote_unit"])
        return rates

    def lookup_or_queue(self, keys):
        """Return current status and enqueue missing pairs on refresh or background discovery."""
        urls = _capture_keys(keys)
        plans = {key: [] for key in urls}
        results = {key: self._cached(key, url, plans[key]) for key, url in urls.items()}
        with self._lock:
            now = self._clock()
            self._retry = {key: value for key, value in self._retry.items() if value[0] > now}
            for key, result in results.items():
                if result is not None and (not self._automatic or not plans[key]):
                    continue
                deadline, reason = self._retry.get(key, (0, None))
                source_due = (min((self._ready_at(job) for job in plans[key]), default=0)
                              if self._automatic else self._source_retry_at)
                if key in self._pending:
                    results[key] = {"status": "PENDING"}
                elif self._automatic and now < key[1] + 15:
                    # Allow the matched second to close and market data to arrive.
                    results[key] = {"status": "RETRYABLE", "reason": "MARKET_WINDOW_OPEN",
                                    "retry_after_seconds": math.ceil(key[1] + 15 - now)}
                elif now < max(deadline, source_due):
                    results[key] = {
                        "status": "RETRYABLE",
                        "reason": "SOURCE_COOLDOWN" if now < source_due else reason,
                        "retry_after_seconds": math.ceil(max(deadline, source_due) - now),
                    }
                elif len(self._pending) >= _MAX_PENDING:
                    results[key] = {"status": "DEFERRED"}
                else:
                    self._pending.add(key)
                    self._queue.append((key, urls[key]))
                    results[key] = {"status": "PENDING"}
                if self._automatic and results[key]["status"] == "PENDING":
                    # Let the worker wake for the next paced Kraken bridge
                    # rather than waiting for the generic five-second poll.
                    results[key]["retry_after_seconds"] = 2
                if result is not None:
                    results[key] = {**results[key], **result, "repair_pending": True}
            if self._queue and self._thread is None:
                self._thread = Thread(target=self._run, daemon=True, name="frank-usd-observations")
                try:
                    self._thread.start()
                except RuntimeError:
                    self._thread = None
                    self._queue.clear()
                    for key in self._pending:
                        self._retry[key] = (now + _RETRY_SECONDS, "WORKER_UNAVAILABLE")
                        if key in results:
                            if results[key]["status"] != _OBSERVED:
                                results[key] = {"status": "RETRYABLE"}
                            results[key].update(reason="WORKER_UNAVAILABLE",
                                                retry_after_seconds=_RETRY_SECONDS)
                    self._pending.clear()
        return results

    def _fetch(self, key, job):
        url, venue = job.url, job.venue
        headers = {"Accept": "application/json"}
        if venue:
            headers["User-Agent"] = "Frank-market-audit/1.0"
        request = Request(url, headers=headers, method="GET")
        try:
            with self._opener(request, timeout=_TIMEOUT) as response:
                if response.status != 200:
                    return self._http_status(response.status, response.headers)
                raw = _read_response(response)
            observation = (self._interpret(key, url, venue, raw) if job.bounds is None
                           else observe_slice(key, venue, job.bounds, url=url, raw=raw))
            if (self._strict and job.bounds is None
                    and observation.get("reason") == "SOURCE_WINDOW_SATURATED"):
                # The original decoder reports a cap before inspecting all
                # rows. A malformed cap must never replace a damaged receipt.
                observation = observe_slice(key, venue, window_bounds(venue), url=url, raw=raw)
        except HTTPError as error:
            try:
                return self._http_status(error.code, error.headers)
            finally:
                error.close()
        except (OSError, HTTPException, ValueError, RecursionError):
            return "SOURCE_READ_INCOMPLETE", None
        if observation["status"] != _OBSERVED and observation.get("reason") not in _CONCLUSIVE_MISSES:
            if observation.get("reason") == "SOURCE_RESULT_INVALID":
                payload = _object(raw)
                errors = payload.get("error") if isinstance(payload, dict) else None
                if isinstance(errors, list) and "EAPI:Rate limit exceeded" in errors:
                    return "SOURCE_RATE_LIMITED", self._clock() + _SOURCE_COOLDOWN_SECONDS
            return "SOURCE_RESPONSE_INVALID", None
        try:
            self._persist(key, url, raw, venue=venue, bounds=job.bounds, damaged=job.damaged)
        except FileExistsError:
            # A concurrently installed receipt must be re-read, never overwritten.
            return "CACHE_CHANGED", None
        except OSError:
            return "CACHE_WRITE_FAILED", None
        return None, None

    def _http_status(self, code, headers):
        if code == 429 or code == 503:
            return "SOURCE_HTTP_UNAVAILABLE", _retry_after(headers, self._clock())
        return "SOURCE_HTTP_UNAVAILABLE", None

    def _collect(self, key, url):
        # Re-plan after every write so a new primary can open the secondary
        # windows in this pass. A Kraken bridge shares primary Kraken pacing.
        attempted = set()
        while True:
            work = []
            result = self._cached(key, url, work)
            if not work or (result is not None and not self._automatic):
                return None, None
            if not self._strict:
                return self._fetch(key, work[0])
            if not self._automatic and work[0].venue is not None:
                return None, None
            self._restore_limits()
            now = self._clock()
            job = next((j for j in work if j.source not in attempted
                        and self._ready_at(j) <= now), None)
            if job is None:
                return None, None
            source = job.source
            attempted.add(source)
            reason, retry = self._fetch(key, job)
            now = self._clock()
            deadline = now + (4.2 if source == "bitfinex" else 1.2)
            if reason and reason != "CACHE_CHANGED":
                # A provider throttle applies to all pairs. A malformed
                # response or timeout belongs to this exact request only.
                if retry is not None or not self._automatic:
                    deadline = max(deadline, retry or now + _RETRY_SECONDS)
                else:
                    attempt = min(8, self._failures.get(job.window, 0))
                    self._failures[job.window] = attempt + 1
                    self._venue_ready[job.window] = now + _RETRY_SECONDS * 2**attempt
            else:
                self._failures.pop(job.window, None)
                self._venue_ready.pop(job.window, None)
            self._venue_ready[source] = deadline
            if source == "kraken":
                self._source_retry_at = deadline
            if reason and reason != "CACHE_CHANGED":
                self._save_limits()

    def _run(self):
        while True:
            with self._lock:
                if not self._queue:
                    self._thread = None
                    return
                key, url = self._queue.popleft()
                cooling = not self._automatic and self._clock() < self._source_retry_at
            reason, retry_at = None, None
            try:
                if not cooling:
                    reason, retry_at = self._collect(key, url)
            except Exception:
                # A transport or filesystem adapter failure must release the pending key.
                reason = "SOURCE_READ_INCOMPLETE"
            with self._lock:
                self._pending.remove(key)
                if retry_at is not None:
                    self._source_retry_at = max(self._source_retry_at, retry_at)
                elif reason is not None:
                    attempt = min(8, self._failures.get(key, 0))
                    if self._automatic:
                        self._failures[key] = attempt + 1
                    self._retry[key] = (self._clock() + _RETRY_SECONDS * 2**attempt, reason)
                else:
                    self._failures.pop(key, None)
