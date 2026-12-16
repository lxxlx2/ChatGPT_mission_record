"""Exact-second payment-asset observations for local Frank buys."""
from collections import deque
from decimal import Decimal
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
    observe_usdc_window, usdc_window_urls,
)
from ..signals.reconciliation import _object
from .frank_usd_cross import cross_observation


_TIMEOUT = 5
_RETRY_SECONDS = 15
_MAX_PENDING = 30  # One buy page, including the currently active request.
_SOURCE_COOLDOWN_SECONDS = 60
_CONCLUSIVE_MISSES = {"NO_TRADE_IN_SECOND", "IN_SECOND_PRICES_DISAGREE", "SOURCE_WINDOW_SATURATED"}
_OBSERVED = "OBSERVED_SECOND_CONVERSION"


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

    def __init__(self, control_root, *, opener=None, clock=time.time, enable_supplements=False):
        self._root = Path(control_root) / "frank-buy-usd-cache-v1"
        self._opener = opener if opener is not None else build_opener(_NoRedirects()).open
        self._clock = clock
        self._automatic = enable_supplements
        self._venue_ready = {}
        self._failures = {}
        self._lock = Lock()
        self._queue = deque()
        self._pending = set()
        self._retry = {}
        self._source_retry_at = 0
        self._thread = None
        if self._automatic:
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
                delays = json.loads(file.read(1024))
            if not isinstance(delays, dict):
                return
            for venue in ("kraken", "binance_us", "bitfinex"):
                expiry = delays.get(venue)
                if type(expiry) in (int, float) and math.isfinite(expiry) and expiry > self._clock():
                    self._venue_ready[venue] = expiry
            self._source_retry_at = self._venue_ready.get("kraken", 0)
        except (ValueError, OverflowError, OSError, RecursionError):
            return

    def _save_limits(self):
        try:
            self._root.mkdir(mode=0o700, exist_ok=True)
            if self._root.is_symlink():
                return
            with tempfile.NamedTemporaryFile(dir=self._root, delete=False) as tmp:
                try:
                    tmp.write(json.dumps(self._venue_ready).encode())
                    tmp.close()
                    os.replace(tmp.name, self._root / ".market-retry.json")
                finally:
                    Path(tmp.name).unlink(missing_ok=True)
        except OSError:
            # Continue honoring the in-memory limits on read-only volumes.
            pass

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

    def _read_capture(self, key, url, *, venue=None):
        invalid = None if venue is None else {
            "status": "UNAVAILABLE", "reason": "CAPTURE_INVALID", "terminal": True,
        }
        try:
            if self._root.is_symlink():
                return invalid
            path = self._path(key)
            if venue:
                path = path.with_suffix(f".{venue.replace('/', '_')}.capture")
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
            expected_url = url.encode("ascii")
            with os.fdopen(fd, "rb") as file:
                if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                    return invalid
                payload = file.read(_MAX_CAPTURE + len(expected_url) + 67)
            stored_url, digest, raw = payload.split(b"\n", 2)
            if stored_url != expected_url or digest != hashlib.sha256(raw).hexdigest().encode("ascii"):
                return invalid
            observation = self._interpret(key, url, venue, raw)
        except FileNotFoundError:
            return None
        except (OSError, ValueError, RecursionError):
            return invalid
        if observation["status"] == _OBSERVED:
            if venue and "/" in venue:
                return observation
            return {field: observation[field] for field in
                    ("status", "usd_per_quote_unit", "source", "source_at", "source_sha256")}
        reason = observation.get("reason")
        if reason in _CONCLUSIVE_MISSES:
            result = {"status": "UNAVAILABLE", "reason": reason, "terminal": True}
            if venue:
                result["source_sha256"] = digest.decode("ascii")
            return result
        return invalid

    def _cached(self, key, url):
        primary = self._read_capture(key, url)
        if key[0] != "USDC" or not primary or primary.get("reason") != "NO_TRADE_IN_SECOND":
            return primary
        # A missing primary, a conflict and an empty second are distinct outcomes.
        # Do not publish a partial answer while a second venue might disagree.
        selected = None
        missing = False
        for venue, target in usdc_window_urls(key[1]).items():
            row = self._read_capture(key, target, venue=venue)
            if not row:
                missing = True
                continue
            if row.get("reason") == "NO_TRADE_IN_SECOND":
                continue
            if row["status"] != _OBSERVED:
                return row
            if selected and Decimal(row["usd_per_quote_unit"]) != Decimal(selected["usd_per_quote_unit"]):
                return {"status": "UNAVAILABLE", "reason": "IN_SECOND_PRICES_DISAGREE", "terminal": True}
            selected = row
        if missing:
            return None if self._automatic else selected or primary
        if selected:
            return selected
        cross = self._cross(key)
        if cross.get("next_pair"):
            return None if self._automatic else primary
        return cross

    def _cross(self, key):
        return cross_observation(key[1], lambda pair: self._read_capture(
            key, bridge_url(pair, key[1]), venue=pair))

    def _persist(self, key, url, raw, *, missing_only=False, venue=None):
        self._root.mkdir(mode=0o700, exist_ok=True)
        if self._root.is_symlink():
            raise OSError("USD_CACHE_DIRECTORY_REQUIRED")
        with tempfile.NamedTemporaryFile(dir=self._root, prefix=".capture-", delete=False) as file:
            temporary = Path(file.name)
            try:
                file.write(url.encode("ascii") + b"\n")
                file.write(hashlib.sha256(raw).hexdigest().encode("ascii") + b"\n")
                file.write(raw)
                file.flush()
                os.fsync(file.fileno())
                file.close()
                if missing_only:
                    path = self._path(key)
                    os.link(temporary, path.with_suffix(f".{venue.replace('/', '_')}.capture") if venue else path)
                else:
                    os.replace(temporary, self._path(key))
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
        results = {key: self._cached(key, url) for key, url in urls.items()}
        with self._lock:
            now = self._clock()
            self._retry = {key: value for key, value in self._retry.items() if value[0] > now}
            for key, result in results.items():
                if result is not None:
                    continue
                deadline, reason = self._retry.get(key, (0, None))
                if key in self._pending:
                    results[key] = {"status": "PENDING"}
                elif self._automatic and now < key[1] + 15:
                    # Allow the matched second to close and market data to arrive.
                    results[key] = {"status": "RETRYABLE", "reason": "MARKET_WINDOW_OPEN",
                                    "retry_after_seconds": math.ceil(key[1] + 15 - now)}
                elif now < max(deadline, self._source_retry_at):
                    results[key] = {
                        "status": "RETRYABLE",
                        "reason": "SOURCE_COOLDOWN" if now < self._source_retry_at else reason,
                        "retry_after_seconds": math.ceil(max(deadline, self._source_retry_at) - now),
                    }
                elif len(self._pending) >= _MAX_PENDING:
                    results[key] = {"status": "DEFERRED"}
                else:
                    self._pending.add(key)
                    self._queue.append((key, urls[key]))
                    results[key] = {"status": "PENDING"}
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
                            results[key] = {"status": "RETRYABLE", "reason": "WORKER_UNAVAILABLE",
                                            "retry_after_seconds": _RETRY_SECONDS}
                    self._pending.clear()
        return results

    def _fetch(self, key, url, *, venue=None):
        headers = {"Accept": "application/json"}
        if venue:
            headers["User-Agent"] = "Frank-market-audit/1.0"
        request = Request(url, headers=headers, method="GET")
        try:
            with self._opener(request, timeout=_TIMEOUT) as response:
                if response.status != 200:
                    return self._http_status(response.status, response.headers)
                raw = _read_response(response)
            observation = self._interpret(key, url, venue, raw)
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
            self._persist(key, url, raw, missing_only=bool(venue), venue=venue)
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

    def _kraken_request(self, key, url, *, pair=None):
        if self._clock() < self._venue_ready.get("kraken", 0):
            return "SOURCE_PACING", None
        reason, retry = self._fetch(key, url, venue=pair)
        self._venue_ready["kraken"] = max(self._clock() + 1.2, retry or 0)
        if retry is not None:
            self._save_limits()
        return reason, retry

    def _collect(self, key, url):
        """Only an empty Kraken USDC/USD second permits secondary spot requests."""
        if not self._automatic:
            return self._fetch(key, url)
        primary = self._read_capture(key, url)
        if primary is None:
            reason, retry = self._kraken_request(key, url)
            if reason:
                return reason, retry
            primary = self._read_capture(key, url)
        if (key[0] != "USDC" or not primary
                or primary.get("reason") != "NO_TRADE_IN_SECOND"):
            return None, None
        # Each supplement has its own rate limit. A failed read cannot be
        # recorded as an empty window or erase a previously captured venue.
        blocked = []
        for venue, target in usdc_window_urls(key[1]).items():
            if self._read_capture(key, target, venue=venue) is not None:
                continue
            if self._clock() < self._venue_ready.get(venue, 0):
                blocked.append(self._venue_ready[venue])
                continue
            reason, retry = self._fetch(key, target, venue=venue)
            now = self._clock()
            self._venue_ready[venue] = now + (4.2 if venue == "bitfinex" else 1.2)
            if reason:
                attempt = min(8, self._failures.get(venue, 0))
                self._failures[venue] = attempt + 1
                self._venue_ready[venue] = max(self._venue_ready[venue], retry or now + _RETRY_SECONDS * 2**attempt)
                self._save_limits()
                blocked.append(self._venue_ready[venue])
            else:
                self._failures.pop(venue, None)
        if blocked:
            return "SUPPLEMENT_PENDING", min(blocked)
        if self._cached(key, url) is not None:
            return None, None
        # With all three direct windows empty, fetch at most one missing
        # Kraken leg per pass. An empty first leg needs no USD counterpart.
        pair = self._cross(key).get("next_pair")
        if not pair:
            return None, None
        return self._kraken_request(key, bridge_url(pair, key[1]), pair=pair)

    def _run(self):
        while True:
            with self._lock:
                if not self._queue:
                    self._thread = None
                    return
                key, url = self._queue.popleft()
                cooling = self._clock() < self._source_retry_at
            reason, retry_at = None, None
            try:
                if not cooling and self._cached(key, url) is None:
                    reason, retry_at = self._collect(key, url)
            except Exception:
                # A transport or filesystem adapter failure must release the pending key.
                reason = "SOURCE_READ_INCOMPLETE"
            with self._lock:
                self._pending.remove(key)
                if reason == "SUPPLEMENT_PENDING":
                    self._retry[key] = (retry_at, reason)
                elif reason == "SOURCE_PACING":
                    self._retry[key] = (self._venue_ready["kraken"], reason)
                elif retry_at is not None:
                    self._source_retry_at = max(self._source_retry_at, retry_at)
                elif reason is not None:
                    attempt = min(8, self._failures.get(key, 0))
                    if self._automatic:
                        self._failures[key] = attempt + 1
                    self._retry[key] = (self._clock() + _RETRY_SECONDS * 2**attempt, reason)
                else:
                    self._failures.pop(key, None)
