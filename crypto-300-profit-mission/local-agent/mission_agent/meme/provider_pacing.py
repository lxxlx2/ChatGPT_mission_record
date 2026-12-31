"""Read-only CA transport, shared host quotas and persistent request budgets."""
from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import time
import urllib.error
import urllib.request
from collections import defaultdict
from email.utils import parsedate_to_datetime
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

from .holder_ranks import (
    INDEXED_HOLDER_METHOD, MAX_RESPONSE_BYTES, valid_enumeration_query, valid_indexed_holder_query,
    valid_paged_enumeration_query,
)

DEFAULT_RPC = "https://api.mainnet.solana.com"
DEFAULT_RPC_FALLBACKS = (
    "https://solana-rpc.publicnode.com",
    "https://api.mainnet-beta.solana.com",
    "https://rpc.ankr.com/solana",
)
# CA research reads signatures only to settle tied launch slots.
CA_BLOCK_SIGNATURE_OPTIONS = {
    "commitment": "finalized",
    "encoding": "json",
    "transactionDetails": "signatures",
    "maxSupportedTransactionVersion": 0,
    "rewards": False,
}


def http_retry_after(value, *, wall_clock=time.time, default=60, minimum=1):
    """Parse delay-seconds or HTTP-date once, before setting a monotonic deadline."""
    if isinstance(value, str):
        value = value.strip()
        if re.fullmatch(r"[0-9]{1,12}", value):
            return max(minimum, int(value))
        try:
            when = parsedate_to_datetime(value)
            if when.tzinfo is not None:
                return max(minimum, when.timestamp() - wall_clock())
        except (TypeError, ValueError, OverflowError, OSError):
            pass
    return max(minimum, default)


class SharedProviderPacing:
    """Share request starts and backoff, never wait while holding the lock."""

    def __init__(self, *, monotonic=time.monotonic):
        self._clock = monotonic
        self._lock = Lock()
        self._last = {}
        self._cooldown = {}

    @staticmethod
    def _key(endpoint):
        # Different credentials/paths on the same host share the same quota.
        return urlsplit(endpoint).hostname

    def cooldown_until(self, endpoint):
        with self._lock:
            return self._cooldown.get(self._key(endpoint), 0.0)

    def cool_down(self, endpoint, seconds):
        key = self._key(endpoint)
        with self._lock:
            self._cooldown[key] = max(self._cooldown.get(key, 0.0), self._clock() + seconds)

    def reserve(self, endpoint, interval, *, sleep, check):
        key = self._key(endpoint)
        while True:
            check()
            with self._lock:
                now = self._clock()
                ready = max(self._last.get(key, -interval) + interval, self._cooldown.get(key, 0.0))
                if ready <= now:
                    self._last[key] = now
                    return
            sleep(ready - now)


def rpc_digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


class RPCError(RuntimeError):
    pass


class RPCJobBudgetExceeded(RPCError):
    """Job-level network-attempt/time budget exhausted; never downgrade to partial DONE."""


class _NoRPCRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Never follow a JSON-RPC redirect to another host/method behind one counted attempt."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RPCError("RPC_REDIRECT_FORBIDDEN")


class RpcCache:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.execute("CREATE TABLE IF NOT EXISTS rpc_cache(key TEXT PRIMARY KEY,method TEXT,created_at REAL,expires_at REAL,content_hash TEXT,body TEXT)")
    def close(self):
        self.db.close()
    def get(self, method, params, now):
        key=rpc_digest({"method":method,"params":params})
        row=self.db.execute("SELECT body,expires_at,content_hash FROM rpc_cache WHERE key=?",(key,)).fetchone()
        if not row or row[1] < now:return None
        try:value=json.loads(row[0])
        except (TypeError,ValueError):return None
        if row[2]!=rpc_digest(value):return None
        return value
    def put(self, method, params, body, ttl, now):
        key=rpc_digest({"method":method,"params":params})
        self.db.execute("INSERT OR REPLACE INTO rpc_cache VALUES(?,?,?,?,?,?)",(key,method,now,now+ttl,rpc_digest(body),json.dumps(body,sort_keys=True)))
        self.db.commit()


class SolanaReadOnlyRPC:
    ALLOWED={"getTokenSupply","getTokenLargestAccounts","getMultipleAccounts","getAccountInfo","getSignaturesForAddress","getTransaction","getProgramAccounts","getBlock","getTokenAccountsByOwner",INDEXED_HOLDER_METHOD}
    RETRYABLE_HTTP={403,429,500,502,503,504}

    def __init__(
        self,
        endpoint=DEFAULT_RPC,
        *,
        fallback_endpoints=None,
        open_url=None,
        sleep=time.sleep,
        min_interval=.45,
        cache:RpcCache|None=None,
        max_wire_attempts:int|None=None,
        max_elapsed_seconds:float|None=None,
        monotonic=time.monotonic,
        before_wire=None,
        transport_updated=None,
        transaction_batches=True,
        shared_pacing=None,
    ):
        endpoints=[endpoint]
        endpoints.extend(DEFAULT_RPC_FALLBACKS if fallback_endpoints is None else fallback_endpoints)
        self.endpoints=[]
        for value in endpoints:
            if not value:continue
            if not isinstance(value,str) or any(c.isspace() for c in value):
                raise ValueError("RPC_ENDPOINT_INVALID")
            parsed=urlsplit(value)
            if parsed.scheme!="https" or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
                raise ValueError("RPC_ENDPOINT_INVALID")
            if value not in self.endpoints:self.endpoints.append(value)
        self.endpoint=self.endpoints[0]
        self.supports_paged_holder_scan=(len(self.endpoints)==1
                                        and (urlsplit(self.endpoint).hostname or "").endswith(".alchemy.com"))
        self.supports_indexed_holder_snapshot=(len(self.endpoints)==1
            and urlsplit(self.endpoint).hostname=="solana-mainnet.g.alchemy.com")
        # The shipped transport must reject redirects before any second wire request.
        # Injected open_url is for controlled offline testing only.
        self.open_url=open_url if open_url is not None else urllib.request.build_opener(_NoRPCRedirectHandler()).open
        self.sleep=sleep
        self.min_interval=float(min_interval)
        self.cache=cache
        self.before_wire=before_wire
        self.transport_updated=transport_updated
        self.cache_hits=0
        self.calls=0
        if max_wire_attempts is not None and (type(max_wire_attempts) is not int or max_wire_attempts <= 0):
            raise ValueError("RPC_JOB_WIRE_BUDGET_INVALID")
        if max_elapsed_seconds is not None and (not math.isfinite(float(max_elapsed_seconds)) or float(max_elapsed_seconds) <= 0):
            raise ValueError("RPC_JOB_TIME_BUDGET_INVALID")
        self.max_wire_attempts=max_wire_attempts
        self.max_elapsed_seconds=float(max_elapsed_seconds) if max_elapsed_seconds is not None else None
        self._monotonic=monotonic
        self._budget_started_at=self._monotonic()
        self._budget_terminal_reason=None
        self._last_wire_succeeded=None
        self.last_wire_error_code=None
        self.endpoint_calls=defaultdict(int)
        self.endpoint_failures=defaultdict(int)
        self._last_by_endpoint=defaultdict(float)
        self._cooldown_until=defaultdict(float)
        self.shared_pacing=shared_pacing
        self.transaction_batches=transaction_batches is True
        self._transaction_batches_disabled=False;self._transaction_plan=[];self._transaction_prefetched={}
        self._transaction_plan_ttl=None
        self._transaction_batch_stats={'http_batch_attempts':0,'transaction_subrequests':0,'fallbacks':0}

    @property
    def supports_transaction_batches(self):
        return self.transaction_batches and not self._transaction_batches_disabled and self.max_wire_attempts is None and self.max_elapsed_seconds is None

    @property
    def transaction_batch_stats(self):return dict(self._transaction_batch_stats)

    def prefetch_transactions(self,signatures,*,ttl):
        from .transaction_batch import prepare
        prepare(self,signatures,ttl)

    def _effective_cooldown(self, endpoint):
        shared = self.shared_pacing.cooldown_until(endpoint) if self.shared_pacing is not None else 0.0
        return max(shared, self._cooldown_until[endpoint])

    def _reserve_shared(self, endpoint):
        if self.shared_pacing is not None:
            self.shared_pacing.reserve(endpoint, self.min_interval, sleep=self.sleep, check=self._check_job_budget)

    def _extend_cooldown(self, endpoint, seconds):
        self._cooldown_until[endpoint] = max(self._cooldown_until[endpoint], self._monotonic() + seconds)
        if self.shared_pacing is not None:
            self.shared_pacing.cool_down(endpoint, seconds)

    def _next_endpoint(self):
        if self.transport_updated is not None:self.transport_updated()
        now=self._monotonic()
        primary=self.endpoints[0]
        # Keep the official/configured primary as the normal source. Only move to
        # fallbacks while the primary is in an error cooldown window.
        primary_cooldown=self._effective_cooldown(primary)
        if primary_cooldown<=now:
            endpoint=primary
            ready=max(now,self._last_by_endpoint[endpoint]+self.min_interval)
        else:
            ranked=[]
            for priority,endpoint in enumerate(self.endpoints[1:],1):
                ready=max(
                    self._effective_cooldown(endpoint),
                    self._last_by_endpoint[endpoint]+self.min_interval,
                )
                ranked.append((ready,priority,endpoint))
            if ranked:
                ready,_,endpoint=min(ranked,key=lambda x:(x[0],x[1]))
            else:
                endpoint=primary;ready=max(primary_cooldown,self._last_by_endpoint[primary]+self.min_interval)
        delay=ready-now
        if delay>0:self.sleep(delay)
        self.endpoint=endpoint
        return endpoint

    @staticmethod
    def _retry_after(exc):
        try:return min(60.0,max(0.0,float(exc.headers.get("Retry-After","0"))))
        except (TypeError,ValueError,AttributeError):return 0.0

    @staticmethod
    def _rpc_rate_limited(error):
        if not isinstance(error,dict):return False
        code=error.get("code")
        message=str(error.get("message") or "").lower()
        return code in {-32005,-32429,429} or "rate limit" in message or "too many request" in message

    @staticmethod
    def _safe_wire_error_code(error):
        # Keep only fixed transport categories, never response text or URLs.
        code=str(error)
        if re.fullmatch(r'(?:HTTP_[0-9]{3}|RPC_-?[0-9]+|RPC_RATE_LIMITED|RPC_ENVELOPE_INVALID|RPC_BATCH_RESPONSE_LIMIT|RPC_POOL_RESPONSE_LIMIT|RPC_HOLDER_RANK_RESPONSE_LIMIT)',code):return code
        name=type(error).__name__
        if name=='RPCError':return 'RPC_ERROR'
        return name if name in {'URLError','TimeoutError','OSError','ValueError','JSONDecodeError'} else 'SOURCE_UNAVAILABLE'

    def _stop_job_budget(self, reason):
        self._budget_terminal_reason=reason
        raise RPCJobBudgetExceeded(reason)

    def _check_job_deadline(self):
        if self._budget_terminal_reason:
            raise RPCJobBudgetExceeded(self._budget_terminal_reason)
        if self.max_elapsed_seconds is not None and self._monotonic()-self._budget_started_at >= self.max_elapsed_seconds:
            self._stop_job_budget("RPC_JOB_TIME_BUDGET_EXHAUSTED")

    def _check_job_budget(self):
        self._check_job_deadline()
        if self.max_wire_attempts is not None and self.calls >= self.max_wire_attempts:
            self._stop_job_budget("RPC_JOB_WIRE_BUDGET_EXHAUSTED")

    def assert_can_publish(self):
        """No successful report after a failed final wire attempt or an expired deadline."""
        self._check_job_deadline()
        # Covers non-retryable RPC errors swallowed upstream by legacy best-effort
        # holder/funding handlers. Exhausting calls alone is allowed on success.
        if (self.max_wire_attempts is not None
                and self.calls >= self.max_wire_attempts
                and self._last_wire_succeeded is False):
            self._stop_job_budget("RPC_JOB_WIRE_BUDGET_EXHAUSTED")

    def reserve_request(self, body):
        """Every single or batched POST spends one attempt before transport.

        A durable checkpoint refusal must escape outside HTTP retry handling.
        Recheck budgets after waiting for the shared host quota.
        """
        self._check_job_budget()
        endpoint = self._next_endpoint()
        self._reserve_shared(endpoint)
        self._check_job_budget()
        timeout = 20.0
        if self.max_elapsed_seconds is not None:
            remaining = self.max_elapsed_seconds - (self._monotonic() - self._budget_started_at)
            if remaining <= 0:
                self._stop_job_budget("RPC_JOB_TIME_BUDGET_EXHAUSTED")
            timeout = min(timeout, remaining)
        request = urllib.request.Request(endpoint, data=body, headers={
            "Content-Type": "application/json", "User-Agent": "mission-meme-cluster/2",
        })
        if self.before_wire is not None:
            self.before_wire(endpoint)
        self._last_by_endpoint[endpoint] = self._monotonic()
        self.calls += 1
        self.endpoint_calls[endpoint] += 1
        self._last_wire_succeeded = False
        self.last_wire_error_code = None
        return endpoint, request, timeout

    def call(self, method, params, *, ttl=0):
        if method not in self.ALLOWED:raise ValueError("READ_ONLY_METHOD_ALLOWLIST")
        if method=="getBlock":
            if (not isinstance(params,list) or len(params)!=2 or type(params[0]) is not int
                    or not 0<=params[0]<2**64 or not isinstance(params[1],dict)
                    or params[1]!=CA_BLOCK_SIGNATURE_OPTIONS or params[1]["rewards"] is not False
                    or type(params[1]["maxSupportedTransactionVersion"]) is not int):
                raise ValueError("CA_FINALIZED_BLOCK_SIGNATURE_QUERY_INVALID")
        indexed_holder_scan=method==INDEXED_HOLDER_METHOD
        if indexed_holder_scan and (not self.supports_indexed_holder_snapshot or not valid_indexed_holder_query(params)):
            raise ValueError("INDEXED_HOLDER_QUERY_INVALID")
        pool_discovery_query=holder_scan=False
        if method=="getProgramAccounts":
            from .pool_discovery import valid_pool_discovery_query
            from .opening_pools import valid_query as valid_launch_query
            pool_discovery_query=valid_pool_discovery_query(params) or valid_launch_query(params)
            holder_scan=not pool_discovery_query
            if (holder_scan and not valid_enumeration_query(params)
                    and not (self.supports_paged_holder_scan and valid_paged_enumeration_query(params))):
                raise ValueError("HOLDER_ENUMERATION_QUERY_INVALID")
        self._check_job_budget()
        now=time.time()
        if ttl and self.cache:
            hit=self.cache.get(method,params,now)
            if hit is not None:self.cache_hits+=1;return hit

        from .transaction_batch import consume
        prefetched,result=consume(self,method,params,ttl)
        if prefetched:return result
        body=json.dumps({"jsonrpc":"2.0","id":1,"method":method,"params":params}).encode()
        last_error=None
        null_seen=0
        max_attempts=1 if indexed_holder_scan or (method=="getProgramAccounts" and getattr(self,"public_pool_reads",False)) else max(6,len(self.endpoints)*3)
        for attempt in range(max_attempts):
            endpoint, req, timeout = self.reserve_request(body)
            try:
                with self.open_url(req,timeout=timeout) as response:
                    if holder_scan or pool_discovery_query or indexed_holder_scan:
                        from .pool_vaults import MAX_RPC_BYTES
                        limit=MAX_RPC_BYTES if pool_discovery_query else MAX_RESPONSE_BYTES
                        payload=response.read(limit+1)
                        if len(payload)>limit:raise RPCError("RPC_POOL_RESPONSE_LIMIT" if pool_discovery_query else "RPC_HOLDER_RANK_RESPONSE_LIMIT")
                        value=json.loads(payload)
                    elif method in {"getAccountInfo","getMultipleAccounts"} and isinstance(params[-1],dict) and params[-1].get("encoding")=="base64":
                        from .pool_vaults import MAX_RPC_BYTES
                        payload=response.read(MAX_RPC_BYTES+1)
                        if len(payload)>MAX_RPC_BYTES:raise RPCError("RPC_POOL_RESPONSE_LIMIT")
                        value=json.loads(payload)
                    else:value=json.loads(response.read())
                self._check_job_deadline()
                if value.get("error"):
                    error=value.get("error") or {}
                    if self._rpc_rate_limited(error):
                        self.endpoint_failures[endpoint]+=1
                        last_error=RPCError("RPC_RATE_LIMITED")
                        self.last_wire_error_code="RPC_RATE_LIMITED"
                        backoff=1.5 if holder_scan else min(30.0,1.5*(2**min(attempt,4)))
                        self._extend_cooldown(endpoint,backoff)
                        self._check_job_budget()
                        if holder_scan and attempt>=1:raise last_error
                        continue
                    if error.get("code")==-32016 and method=="getSignaturesForAddress" and "minContextSlot" in params[-1] and attempt+1<max_attempts:
                        self.endpoint_failures[endpoint]+=1
                        self._extend_cooldown(endpoint, min(4.0, 0.5 * 2**attempt))
                        continue
                    failure=RPCError("RPC_"+str(error.get("code","ERROR")))
                    self.last_wire_error_code=self._safe_wire_error_code(failure)
                    raise failure
                if "result" not in value:
                    self.last_wire_error_code="RPC_ENVELOPE_INVALID"
                    raise RPCError("RPC_ENVELOPE_INVALID")
                result=value["result"]
                if method=="getTransaction" and result is None and len(self.endpoints)>1 and null_seen<1:
                    null_seen+=1
                    self._check_job_budget()
                    continue
                if ttl and self.cache and result is not None:
                    self.cache.put(method,params,result,ttl,time.time())
                self._last_wire_succeeded=True
                return result
            except urllib.error.HTTPError as exc:
                last_error=RPCError("HTTP_"+str(exc.code));self.endpoint_failures[endpoint]+=1
                self.last_wire_error_code=self._safe_wire_error_code(last_error)
                if exc.code not in self.RETRYABLE_HTTP:
                    self._check_job_budget()
                    raise last_error
                retry_after=self._retry_after(exc)
                holder_throttled=holder_scan and exc.code==429
                retry=max(retry_after,1.5 if holder_throttled else min(30.0,1.5*(2**min(attempt,4))))
                self._extend_cooldown(endpoint, retry)
                self._check_job_budget()
                if holder_throttled and (attempt>=1 or retry_after>1.5):raise last_error
            except (urllib.error.URLError,TimeoutError,OSError,ValueError) as exc:
                last_error=RPCError(type(exc).__name__);self.endpoint_failures[endpoint]+=1
                self.last_wire_error_code=self._safe_wire_error_code(exc)
                self._check_job_budget()
                self._extend_cooldown(endpoint, min(10.0,1.0*(2**min(attempt,3))))
        # The final permitted failed attempt must not escape as recoverable RPCError.
        self._check_job_budget()
        raise last_error or RPCError("RPC_FAILED")
