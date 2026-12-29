"""Localhost-only Mission Meme V1 dashboard server."""
from __future__ import annotations

from collections import OrderedDict
from copy import deepcopy
import ipaddress
import hashlib
import json
import mimetypes
import math
import os
import re
import socket
import sqlite3
import threading
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from ..meme.public_pool_reads import enable
from ..meme.cluster import RpcCache, RPCJobBudgetExceeded, SolanaReadOnlyRPC, WalletClusterAnalyzer, load_registry, markdown, report_completeness, saved_report_permissions
from ..meme.job_checkpoint import JobCheckpoint, CheckpointRPC, CheckpointClient, CheckpointError, canonical, digest
from ..meme.market import DexScreenerMarketClient
from ..meme.market_parity import GeckoTerminalMarketClient, GeckoTerminalRequestBudget
from ..meme.provider_pacing import SharedProviderPacing
from ..meme.narrative import PublicNarrativeClient, ipfs_candidates, metadata_image_url
from ..meme.public_html import canonical_url, read_public_json
from .db import open_control_ro
from .delivery_review import summarize_manual_reviews
from .frank import FrankReader
from ..signals.scan_health import collection_gap
from .intelligence_preview import analyze_rows
from .frank_activity_watch import summarize_activity
from .f01_source_view import partition_source_only
from .payment_evidence import latest_buy_payment_evidence
from .wallet_watch import from_sqlite as read_frank_watchlist, annotate_known_ata_gaps
from .wallet_inventory import InventoryEvidenceError, reconcile_watchlist
from .wallet_d2_ingress import D2IngressError, query_d2
from ..meme.ca_market_series import CAMarketSeries, report_pool
from ..meme.token_avatar import DEX_IMAGE_HOST, TOKEN_AVATAR_IMAGE_POLICY, report_token_avatar, token_image_url
from ..signals.buy_admission import qualification_path
from .frank_buys import read_buys
from .wallet_activity import activity as read_signed_activity
from .wallet_activity_paging import activity_page, KINDS as ACTIVITY_KINDS, CURSOR_ERRORS
from .evidence_sync import EvidenceSpool, GitEvidencePublisher
from .jupiter import JupiterQuoteClient
from .research_data import ResearchData, digest as research_digest
from .wallet_refresh import OwnerRPC
from .wallet_owner_at_slot import FRANK_WALLET
from .watch_metadata import WatchMetadataStore, WatchMetadataError
from .evidence_manifests import EvidenceManifests, ManifestError
from .wallet_coverage import CoverageError, coverage_for_wallet
from .wallet_cost_store import WalletCostStore, CostStoreError
from .frank_risk_inputs import build_risk_inputs
from .frank_risk_runs import FrankRiskRuns, RiskRunError
from .frank_quote import ExplicitJupiterQuoteClient, FrankQuoteService, QuoteError
from .frank_notification_audit import FrankNotificationAudit, NotificationAuditError


def _host_is_loopback(host: str, port: int) -> bool:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return False
    if not infos:
        return False
    for _, _, _, _, sockaddr in infos:
        address = str(sockaddr[0]).split("%", 1)[0]
        try:
            if not ipaddress.ip_address(address).is_loopback:
                return False
        except ValueError:
            return False
    return True


def _host_header_is_loopback(value: str | None) -> bool:
    value = (value or "").strip().lower()
    if not value:
        return False
    if value.startswith("["):
        end = value.find("]")
        host = value[1:end] if end >= 0 else value
    else:
        host = value.rsplit(":", 1)[0] if ":" in value else value
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _origin_is_loopback(value: str | None) -> bool:
    if not value:
        return True
    try:
        parsed=urlparse(value)
    except ValueError:
        return False
    if parsed.scheme not in {"http","https"} or not parsed.hostname:
        return False
    host=parsed.hostname.lower()
    if host=="localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _foreign_browser_request(headers):
    if headers.get("Sec-Fetch-Site", "same-origin") not in {"same-origin", "none"}:
        return True
    origin, host = headers.get("Origin"), headers.get("Host")
    return origin is not None and host is not None and origin != "http://" + host


def _content_type_is_json(value: str | None) -> bool:
    return (value or "").split(";",1)[0].strip().lower()=="application/json"


def _decode_json_object(raw: bytes) -> dict:
    from ..signals.runtime_io import parse_unique_json
    try:
        value = parse_unique_json(raw, require_dict=False, reject_nonfinite=True)
    except ValueError as exc:
        raise ValueError("INVALID_JSON") from exc
    if not isinstance(value, dict):
        raise ValueError("JSON_OBJECT_REQUIRED")
    return value


def _atomic_write_text(path: Path, text_value: str):
    path = Path(path)
    tmp = path.with_name(path.name + f".tmp-{os.getpid()}-{uuid.uuid4().hex}")
    try:
        tmp.write_text(text_value)
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass


SOLANA_PUBKEY_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")
CA_QUERY_FIELDS = ("query_scope", "focus_owner", "base_job_id", "base_report_sha256", "wallet_pnl_version", "opening_pool")
# Bump when the CA analyzer can no longer replay responses from the previous version.
CA_CHECKPOINT_REPLAY_VERSION = 1


def _ca_primary_identity(endpoint):
    """Separate the direct Alchemy Solana Mainnet source from its path credential."""
    if re.fullmatch(r"https://solana-mainnet\.g\.alchemy\.com/v2/[A-Za-z0-9_-]+", endpoint):
        return {"provider": "alchemy", "network": "solana-mainnet"}
    return endpoint


def _ca_query_fields(record):
    return {key: record[key] for key in CA_QUERY_FIELDS if key in record}
# The manual standard query has no aggregate request/time quota, per the user's
# explicit free-source authorization. Transport timeouts, cooldowns, durable
# accounting and source-failure handling still apply. Finite legacy presets stay
# available for callers that explicitly select them.
CLUSTER_RPC_JOB_BUDGETS = {
    "quick": {"max_wire_attempts": 300, "max_elapsed_seconds": 600},
    "standard": {"max_wire_attempts": None, "max_elapsed_seconds": None},
    "deep": {"max_wire_attempts": 2500, "max_elapsed_seconds": 3600},
}

CLUSTER_PRESETS = {
    "quick": {
        "deep_holders": 6, "history_per_holder": 8, "funding_lookback": 4,
        "adaptive_history_per_holder": None, "adaptive_funding_lookback": None,
    },
    "standard": {
        "deep_holders": 20, "history_per_holder": 12, "funding_lookback": 8,
        "adaptive_history_per_holder": 30, "adaptive_funding_lookback": 12,
        "adaptive_history_max_pages": 8, "adaptive_funding_max_pages": 8,
        "exhaust_history": True,
        # Only the full source-end token-account stream uses this width.
        "source_end_holder_page_size": 100,
        "enumerate_holder_ranks": True, "compare_market_sources": True, "collect_narrative": True, "read_pool_vaults": True, "audit_holder_binary": True, "read_launch_identity": True,
    },
    "deep": {
        "deep_holders": 20, "history_per_holder": 100, "funding_lookback": 50,
        "adaptive_history_per_holder": None, "adaptive_funding_lookback": None,
    },
}


class ClusterJobManager:
    def __init__(self, control_root: Path, production_root: Path | None = None, *, parallel_ca_scopes: bool = False):
        self.control_root = Path(control_root)
        self.report_root = self.control_root / "cluster-reports"
        self.report_root.mkdir(parents=True, exist_ok=True)
        self.checkpoint_root = self.report_root / "_checkpoints"
        from .ca_history import TaskDirectory
        self.history = TaskDirectory()
        self.registry_path = Path(__file__).resolve().parents[2] / "config" / "meme_special_addresses.json"
        configured=os.environ.get("SOLANA_RPC_URLS")
        if configured:
            self.rpc_endpoints=[x.strip() for x in configured.split(",") if x.strip()]
            # Keyed providers may throttle heavy GPA by compute units/s (HTTP 429).
            # Keep the configured provider primary; the official public mainnet
            # endpoint is used only while the primary is in an error cooldown.
            if os.environ.get("SOLANA_RPC_PUBLIC_FALLBACK","1")!="0":
                self.rpc_endpoints.append("https://api.mainnet-beta.solana.com")
        else:
            primary=os.environ.get("SOLANA_RPC_URL","https://api.mainnet.solana.com")
            self.rpc_endpoints=[
                primary,
                "https://solana-rpc.publicnode.com",
                "https://api.mainnet-beta.solana.com",
                "https://rpc.ankr.com/solana",
            ]
        self.rpc_endpoints=list(dict.fromkeys(self.rpc_endpoints))
        self.rpc_endpoint=self.rpc_endpoints[0]
        # The public fallback has its own journal and never touches the primary cache.
        primary = _ca_primary_identity(self.rpc_endpoint)
        primary_id = digest(primary if isinstance(primary, str) else canonical(primary))
        self.cache_path = self.control_root / f"wallet-cluster-primary-{primary_id}.sqlite"
        self.market_client=DexScreenerMarketClient()
        # CA trade history and report market reads share the same provider allowance.
        gecko_budget = GeckoTerminalRequestBudget()
        self.ca_market_series=CAMarketSeries(request_budget=gecko_budget)
        self.independent_market_client=GeckoTerminalMarketClient(request_budget=gecko_budget)
        self._shared_rpc_pacing = SharedProviderPacing() if parallel_ca_scopes else None
        self.narrative_client=PublicNarrativeClient()
        self._avatar_cache = OrderedDict()
        self._avatar_inflight = {}
        self._avatar_lock = threading.Lock()
        self.jupiter=JupiterQuoteClient(os.environ.get("JUPITER_API_KEY"))
        self.frank=FrankReader(production_root) if production_root is not None else None
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="meme-cluster")
        self._scope_executors = {
            scope: ThreadPoolExecutor(max_workers=1, thread_name_prefix="meme-ca-" + scope)
            for scope in ("overview", "wallet", "opening", "holders")
        } if parallel_ca_scopes else {}
        self.lock = threading.Lock()
        self.jobs: dict[str, dict] = {}
        self.max_retained_jobs = 64
        # Explicit opt-in, isolated from the existing CA report worker.
        self.evidence_enabled = os.environ.get("MISSION_EVIDENCE_EXPORT_ENABLED") == "1"
        self.evidence_spool = EvidenceSpool(self.control_root) if self.evidence_enabled else None
        self.evidence_executor = (
            ThreadPoolExecutor(max_workers=1, thread_name_prefix="meme-evidence")
            if self.evidence_enabled else None
        )

    @staticmethod
    def validate_mint(mint: str) -> str:
        value = mint.strip() if isinstance(mint, str) else ""
        if not SOLANA_PUBKEY_RE.fullmatch(value):
            raise ValueError("INVALID_SOLANA_CA")
        return value

    def _public_job(self, job: dict) -> dict:
        public = {k: v for k, v in job.items() if k not in {"future"}}
        preview = job.get("preview")
        if isinstance(preview, dict):
            # Old quote snapshots were made for a non-user-authorized preset.
            # Do not resurface them as current executable prices.
            public["preview"] = {k: v for k, v in preview.items()
                                 if k != "execution_quote_30_usdc"}
        return public

    def _queue_job_locked(self, job):
        scope = job.get("query_scope", "full")
        executor = getattr(self, "_scope_executors", {}).get(scope, self.executor)
        job["future"] = executor.submit(self._run, job["job_id"])

    def shutdown(self):
        for executor in (self.executor, *self._scope_executors.values()):
            executor.shutdown()
        if self.evidence_executor is not None:
            self.evidence_executor.shutdown()

    def _rpc_pacing_kwargs(self):
        pacing = getattr(self, "_shared_rpc_pacing", None)
        return {"shared_pacing": pacing} if pacing is not None else {}
    def _prune_jobs_locked(self):
        finished=[
            job for job in self.jobs.values()
            if job["status"] in {"DONE","ERROR"}
        ]
        finished.sort(key=lambda x: x.get("finished_at") or x.get("created_at") or 0, reverse=True)
        keep={x["job_id"] for x in finished[:self.max_retained_jobs]}
        active={x["job_id"] for x in self.jobs.values()
                if x["status"] in {"QUEUED","RUNNING"}
                or (x.get("future") is not None and not x["future"].done())}
        for job_id in list(self.jobs):
            if job_id not in keep and job_id not in active:
                self.jobs.pop(job_id,None)

    def _checkpoint_binding(self, preset, query=None, *, registry=None):
        def client_kind(value):
            return None if value is None else type(value).__module__ + "." + type(value).__qualname__
        if registry is None:
            registry = load_registry(self.registry_path)
        return digest(canonical({
            "replay_version": CA_CHECKPOINT_REPLAY_VERSION, "preset": preset, "options": CLUSTER_PRESETS[preset],
            **({"query": query} if query else {}),
            "budget": CLUSTER_RPC_JOB_BUDGETS[preset],
            "registry": digest(canonical(registry)),
            "endpoints": digest(canonical([_ca_primary_identity(self.rpc_endpoint)])),
            "clients": [client_kind(getattr(self, name, None)) for name in
                        ("market_client", "independent_market_client", "narrative_client")],
        }))

    def _paused_job(self, job_id):
        if not self._valid_job_id(job_id) or not getattr(self, "checkpoint_root", None):
            return None
        checkpoint = None
        try:
            checkpoint = JobCheckpoint(self.checkpoint_root, job_id, readonly=True)
            self.validate_mint(checkpoint.meta["mint"])
            preset = checkpoint.meta["preset"]
            if preset not in CLUSTER_PRESETS:return None
            public = checkpoint.public_job()
            query = _ca_query_fields(checkpoint.meta)
            public.update(query)
            try:
                checkpoint.check_binding(self._checkpoint_binding(preset, query), CLUSTER_RPC_JOB_BUDGETS[preset])
                if "base_job_id" in query:
                    self._query_base(public)
            except CheckpointError as exc:
                public.update(resume_available=False, resume_unavailable_reason=str(exc))
            return public
        except (OSError, ValueError, KeyError, TypeError, sqlite3.Error, CheckpointError):
            return None
        finally:
            if checkpoint is not None:checkpoint.close()

    def resume(self, job_id, mint):
        mint = self.validate_mint(mint)
        if not self._valid_job_id(job_id):raise ValueError("INVALID_CA_JOB_ID")
        with self.lock:
            return self._resume_locked(job_id, mint)

    def _resume_locked(self, job_id, mint, paused=None):
        current = self.jobs.get(job_id)
        if current and current["mint"] == mint and current["status"] in {"QUEUED", "RUNNING"}:
            return self._public_job(current)
        if self._saved_job_report(job_id) is not None:
            raise ValueError("CA_JOB_ALREADY_DONE")
        if current and current.get("future") is not None and not current["future"].done():
            raise ValueError("CA_JOB_NOT_RESUMABLE")
        paused = paused or self._paused_job(job_id)
        if paused is None or paused["mint"] != mint or not paused["resume_available"]:
            raise ValueError("CA_JOB_NOT_RESUMABLE")
        job = {**paused, "status": "QUEUED", "resume_available": False,
               "progress": {"stage": "QUEUED", "updated_at": time.time()}}
        self.jobs[job_id] = job
        self._queue_job_locked(job)
        return self._public_job(job)

    def _query_base(self, query):
        from .ca_latest import valid_parent
        saved = self._saved_job_report_with_digest(query["base_job_id"])
        if (saved is None or saved[1] != query["base_report_sha256"] or saved[0]["mint"] != query["mint"]
                or not valid_parent(self, saved[0], query.get("query_scope", "full"))):
            raise CheckpointError("CA_BASE_REPORT_CHANGED")
        if query.get("query_scope") == "holders" and saved[0].get("query_scope") != "overview":
            from .ca_holder_retry import recovery_plan
            plan = recovery_plan(self, saved[0])
            if not plan:
                raise CheckpointError("CA_BASE_REPORT_CHANGED")
            return {**saved[0], "_holder_retry": plan}
        return saved[0]

    def _opening_for_overview(self, overview, digest):
        from .ca_latest import opening_for_overview
        return opening_for_overview(self, overview, digest)

    def submit(self, mint: str, preset: str = "standard", *, scope=None, owner=None, base_job_id=None,
               base_report_sha256=None, full_job_id=None, opening_pool=None) -> dict:
        mint = self.validate_mint(mint)
        if not isinstance(preset, str) or preset not in CLUSTER_PRESETS:
            raise ValueError("INVALID_CLUSTER_PRESET")
        query = {} if scope is None else {"query_scope": scope}
        scope = "full" if scope is None else scope
        if scope not in ("full", "overview", "wallet", "opening", "holders") or (scope != "full" and preset != "standard"):
            raise ValueError("INVALID_CA_QUERY_SCOPE")
        if opening_pool is not None:
            if scope != "opening" or opening_pool == mint:raise ValueError("INVALID_CA_BASE_SCOPE")
            query["opening_pool"] = self.validate_mint(opening_pool)
        bound_full = scope == "full" and base_job_id is not None
        recover = scope == "holders" and base_job_id is not None and base_report_sha256 is not None
        if not bound_full and (not recover and base_report_sha256 is not None or full_job_id is not None):
            raise ValueError("INVALID_CA_BASE_SCOPE")
        if scope in {"wallet", "opening", "holders"} or base_job_id is not None:
            if scope == "overview" or (scope != "wallet" and owner is not None):
                raise ValueError("INVALID_CA_BASE_SCOPE")
            saved = self._saved_job_report_with_digest(base_job_id)
            from .ca_latest import reusable_child, saved_wallet, valid_parent
            if not saved or saved[0]["mint"] != mint or not valid_parent(self, saved[0], scope):
                raise ValueError("INVALID_CA_WALLET_BASE" if scope == "wallet" else "INVALID_CA_OVERVIEW_BASE")
            base, base_sha = saved
            if scope == "holders" and (base.get("query_scope") != "overview") != recover:
                raise ValueError("INVALID_CA_BASE_SCOPE")
            if base_report_sha256 is not None and base_sha != base_report_sha256:
                raise ValueError("CA_BASE_REPORT_CHANGED")
            query.update(query_scope=scope, base_job_id=base_job_id, base_report_sha256=base_sha)
            if scope == "wallet":
                owner = self.validate_mint(owner)
                ranked = (base.get("holder_rankings") or {}).get("owners") or []
                holders = base.get("holders") or []
                if not any(isinstance(row, dict) and row.get("owner") == owner for row in (*holders, *ranked)):
                    raise ValueError("CA_WALLET_NOT_IN_BASE_REPORT")
                query.update(focus_owner=owner, wallet_pnl_version=3)
        elif owner is not None:
            raise ValueError("UNEXPECTED_CA_WALLET_QUERY_FIELDS")
        with self.lock:
            self._prune_jobs_locked()
            if recover:
                from .ca_holder_retry import existing_child, pointer, recovery_plan
                if not recovery_plan(self, base):raise ValueError("INVALID_CA_BASE_SCOPE")
                if prior_job := existing_child(self, query, mint):return prior_job
            if bound_full:
                from .ca_full import resolve, remember
                existing = resolve(self, base, query, preset, full_job_id)
                if existing:
                    if existing["status"] == "PAUSED":
                        return self._resume_locked(existing["job_id"], mint, existing)
                    return existing
            for job in self.jobs.values():
                if (job["mint"] == mint and job["preset"] == preset and _ca_query_fields(job) == query
                        and job["status"] in {"QUEUED", "RUNNING"}):
                    return self._public_job(job)
            # Recheck committed results under the publication lock. A stale
            # in-memory DONE flag cannot substitute for the saved job bytes.
            if scope in {"holders", "opening"}:
                from .ca_latest import scoped_child
                existing = scoped_child(self, base, base_sha, scope, query.get("opening_pool"))
                if existing and reusable_child(existing[0]):
                    return self._restored_job(existing[0])
            elif scope == "wallet":
                wallet = saved_wallet(self, base, base_sha, owner)
                if wallet and _ca_query_fields(wallet[0]) == query:
                    return self._restored_job(wallet[0])
            job_id = uuid.uuid4().hex
            job = {
                "job_id": job_id,
                "mint": mint,
                "preset": preset,
                **query,
                "status": "QUEUED",
                "created_at": time.time(),
                "started_at": None,
                "finished_at": None,
                "error": None,
                "progress": {"stage":"QUEUED","updated_at":time.time()},
            }
            # Persist before acknowledging the POST or queuing any source work.
            if getattr(self, "checkpoint_root", None):
                job["checkpoint_version"] = 1
                from .ca_latest import opening_snapshot
                prior = opening_snapshot(self, base, base_sha) if bound_full else None
                JobCheckpoint.create(self.checkpoint_root, job, self._checkpoint_binding(preset, query),
                                     CLUSTER_RPC_JOB_BUDGETS[preset], opening_prior=prior)
                if recover:_atomic_write_text(self.checkpoint_root / pointer(base_job_id), job_id)
                if bound_full:
                    remember(self, _atomic_write_text, job)
            self.jobs[job_id] = job
            self._queue_job_locked(job)
            return self._public_job(job)

    def _frank_snapshot(self, mint: str) -> dict:
        if self.frank is None:
            return {"status":"UNAVAILABLE","reason":"PRODUCTION_ROOT_NOT_CONFIGURED","mint":mint}
        try:
            return self.frank.mint_snapshot(mint)
        except (OSError,ValueError,sqlite3.Error) as exc:
            # CA research must remain usable when the optional production
            # Frank read-only database is temporarily unavailable.
            return {
                "status":"UNAVAILABLE","reason":"FRANK_READ_ERROR","mint":mint,
                "error_class":type(exc).__name__,
            }

    def _set_progress(self, job_id: str, stage: str, details: dict | None = None):
        details=details or {}
        progress={"stage":stage,"updated_at":time.time()}
        if stage=="BASE_READY":
            profile=details.get("token_profile") or {}
            market=details.get("market") or {}
            pair=market.get("main_pair") or {}
            progress.update({
                "token_program":profile.get("token_program"),
                "mint_authority":profile.get("mint_authority"),
                "freeze_authority":profile.get("freeze_authority"),
                "market_status":market.get("status"),
                "name":market.get("name"),
                "symbol":market.get("symbol"),
                "market_cap_usd":market.get("market_cap_usd"),
                "liquidity_usd":pair.get("liquidity_usd"),
            })
        else:
            for key in ("top_accounts_resolved","scanned","target","completed","total","owner","mode","deep_holders_scanned","adaptive_deepened","phase","pages","signature_count","stop_reason"):
                if key in details:progress[key]=details.get(key)
            if details.get("owners"):progress["owners"]=list(details.get("owners") or [])[:10]
        with self.lock:
            job=self.jobs.get(job_id)
            if job is not None and job.get("status") in {"QUEUED","RUNNING"}:
                job["progress"]=progress
                if stage=="BASE_READY":
                    profile=details.get("token_profile") or {}
                    market=details.get("market") or {}
                    pair=market.get("main_pair") or {}
                    reverse=market.get("reverse_market") or {}
                    pair_address=pair.get("pair_address") or reverse.get("pool_address")
                    market_bound=bool(report_pool(job["mint"],profile,market,pair_address) and (
                        (market.get("status")=="OK" and pair.get("base_address")==job["mint"])
                        or (reverse.get("status")=="OK" and reverse.get("mint")==job["mint"]
                            and reverse.get("pool_address")==pair_address)))
                    job["preview"]={
                        "market_bound":market_bound,
                        "token_avatar":report_token_avatar(job["mint"],profile,market),
                        "stage":"BASE_READY", "observed_at":time.time(),
                        "name":market.get("name") if market.get("mint")==job["mint"] else None, "symbol":market.get("symbol") if market.get("mint")==job["mint"] else None,
                        "market_status":market.get("status"),
                        "price_usd":market.get("price_usd") if pair else reverse.get("price_usd"),
                        "market_cap_usd":market.get("market_cap_usd"),
                        "fdv_usd":market.get("fdv_usd"),
                        "liquidity_usd":pair.get("liquidity_usd") if pair else reverse.get("pool_liquidity_usd"),
                        "pair_address":pair_address,
                        "volume_h24_usd":(pair.get("volume") or {}).get("h24"),
                        "market_source":reverse.get("source") if reverse else market.get("source"),
                        "market_observed_at":reverse.get("observed_at") if reverse else market.get("observed_at"),
                        "launch_identity":deepcopy(details.get("launch_identity")),
                        "token_status":profile.get("status"),
                        "token_program":profile.get("token_program"),
                        "chain_permission_status":profile.get("chain_permission_status", "UNRESOLVED"),
                        "mint_authority":profile.get("mint_authority"),
                        "freeze_authority":profile.get("freeze_authority"),
                        "active_extension_risks":profile.get("active_extension_risks") or [],
                        "unresolved_extension_risks":profile.get("unresolved_sensitive_extensions") or [],
                        "raw_top10_resolved_pct":None,
                        "top_accounts_resolved":None,
                    }
                elif isinstance(job.get("preview"), dict):
                    preview_fields = {
                        "NARRATIVE_READY": ("narrative","token_avatar"),
                        "HOLDERS_READY": ("raw_top10_resolved_pct", "top_accounts_resolved", "adjusted_top10_pct", "holder_count"),
                        "LAUNCH_FLOW_READY": ("launch_flow", "quick_check"),
                    }
                    for key in preview_fields.get(stage, ()):
                        if key in details:
                            job["preview"][key] = deepcopy(details[key])
    @staticmethod
    def _extension_semantic_config(value):
        accounting_only={"withheldamount"}
        if isinstance(value,dict):
            return {
                key:ClusterJobManager._extension_semantic_config(child)
                for key,child in value.items()
                if str(key).lower().replace("_","").replace("-","") not in accounting_only
            }
        if isinstance(value,list):
            return [ClusterJobManager._extension_semantic_config(child) for child in value]
        return value

    @staticmethod
    def _assessment_snapshot(report: dict) -> dict:
        assessment=report.get("assessment") or {}
        metrics=report.get("metrics") or {}
        profile=report.get("token_profile") or {}
        narrative=assessment.get("narrative_status")
        structure=assessment.get("trading_status") or "UNRESOLVED"
        investment="PENDING_NARRATIVE" if narrative=="NOT_AUTOMATICALLY_VERIFIED" else structure
        # History compares semantic permission/risk state only. Raw extension
        # config can contain accounting counters (for example withheldAmount)
        # that are useful audit evidence but are not new permissions or risks.
        extension_details=[
            {
                "name":row.get("name"),"status":row.get("status"),"reason":row.get("reason"),
                "semantic_config":ClusterJobManager._extension_semantic_config(row.get("config")),
            }
            for row in (profile.get("sensitive_extension_details") or [])
            if isinstance(row,dict)
        ]
        extension_details.sort(key=lambda row:(
            str(row.get("name")),str(row.get("status")),str(row.get("reason")),
            json.dumps(row.get("semantic_config"),sort_keys=True,default=str),
        ))
        active_extension_risks=[
            {
                "name":row.get("name"),"status":row.get("status"),"reason":row.get("reason"),
                "semantic_config":ClusterJobManager._extension_semantic_config(row.get("config")),
            }
            for row in (assessment.get("active_extension_risks") or [])
            if isinstance(row,dict)
        ]
        active_extension_risks.sort(key=lambda row:(
            str(row.get("name")),str(row.get("status")),str(row.get("reason")),
            json.dumps(row.get("semantic_config"),sort_keys=True,default=str),
        ))
        unresolved_extension_risks=[
            {
                "name":row.get("name"),"status":row.get("status"),"reason":row.get("reason"),
                "semantic_config":ClusterJobManager._extension_semantic_config(row.get("config")),
            }
            for row in (assessment.get("unresolved_extension_risks") or [])
            if isinstance(row,dict)
        ]
        unresolved_extension_risks.sort(key=lambda row:(
            str(row.get("name")),str(row.get("status")),str(row.get("reason")),
            json.dumps(row.get("semantic_config"),sort_keys=True,default=str),
        ))
        return {
            "structure_rating":structure,
            "investment_rating":investment,
            "chain_permission_status":assessment.get("chain_permission_status"),
            "cluster_status":assessment.get("cluster_status"),
            "largest_control_cluster_pct":metrics.get("LARGEST_PROBABLE_CONTROL_CLUSTER_PCT"),
            "unresolved_material_holder_pct":metrics.get("UNRESOLVED_MATERIAL_HOLDER_PCT"),
            "mint_authority":profile.get("mint_authority"),
            "freeze_authority":profile.get("freeze_authority"),
            "sensitive_extension_details":extension_details,
            "active_extension_risks":active_extension_risks,
            "unresolved_extension_risks":unresolved_extension_risks,
            "narrative_status":narrative,
        }

    @staticmethod
    def _extension_audit_snapshot(report: dict) -> list[dict]:
        profile=report.get("token_profile") or {}
        details=[
            {
                "name":row.get("name"),"status":row.get("status"),"reason":row.get("reason"),
                "config":row.get("config"),
            }
            for row in (profile.get("sensitive_extension_details") or [])
            if isinstance(row,dict)
        ]
        details.sort(key=lambda row:(
            str(row.get("name")),str(row.get("status")),str(row.get("reason")),
            json.dumps(row.get("config"),sort_keys=True,default=str),
        ))
        return details

    @staticmethod
    def _coverage_snapshot(report: dict, preset: str) -> dict:
        coverage=report.get("coverage") or {}
        return {
            "preset":preset,
            "scan_mode":coverage.get("scan_mode"),
            "top_accounts_resolved":coverage.get("top_accounts_resolved"),
            "deep_holders_scanned":coverage.get("deep_holders_scanned"),
            "adaptive_deepened_owners":sorted(coverage.get("adaptive_deepened_owners") or []),
            "history_per_holder":coverage.get("history_per_holder"),
            "funding_lookback":coverage.get("funding_lookback"),
        }

    @staticmethod
    def _changed_fields(before: dict, after: dict) -> list[str]:
        return [key for key in sorted(set(before)|set(after)) if before.get(key)!=after.get(key)]

    def _attach_assessment_history(self, out: Path, report: dict, preset: str):
        history_path=out/"assessment-history.json"
        try:
            history=json.loads(history_path.read_text()) if history_path.is_file() else []
            if not isinstance(history,list):history=[]
        except (OSError,ValueError):
            history=[]
        snapshot=self._assessment_snapshot(report)
        extension_audit_snapshot=self._extension_audit_snapshot(report)
        coverage_snapshot=self._coverage_snapshot(report,preset)
        previous=(history[-1].get("snapshot") or {}) if history else {}
        previous_coverage=(history[-1].get("coverage_snapshot") or {}) if history else {}
        changed=self._changed_fields(previous,snapshot)
        coverage_changed=self._changed_fields(previous_coverage,coverage_snapshot)
        if not history or changed:
            new_risk=[];removed_uncertainty=[]
            before_active={json.dumps(x,sort_keys=True,default=str) for x in (previous.get("active_extension_risks") or [])}
            after_active={json.dumps(x,sort_keys=True,default=str) for x in (snapshot.get("active_extension_risks") or [])}
            if snapshot.get("chain_permission_status")=="RISK" and previous.get("chain_permission_status")!="RISK":
                new_risk.append("CHAIN_PERMISSION_RISK")
            if after_active-before_active:
                new_risk.extend("TOKEN2022_ACTIVE_EXTENSION:"+x for x in sorted(after_active-before_active))
            if snapshot.get("cluster_status")=="PROBABLE_CONTROL_CLUSTER_PRESENT" and previous.get("cluster_status")!="PROBABLE_CONTROL_CLUSTER_PRESENT":
                new_risk.append("PROBABLE_CONTROL_CLUSTER_PRESENT")
            if previous.get("cluster_status")=="WALLET_CLUSTER_UNRESOLVED" and snapshot.get("cluster_status")!="WALLET_CLUSTER_UNRESOLVED":
                removed_uncertainty.append("WALLET_CLUSTER_UNRESOLVED")
            if previous.get("chain_permission_status")=="UNRESOLVED" and snapshot.get("chain_permission_status") in {"PASS","RISK"}:
                removed_uncertainty.append("CHAIN_PERMISSION_UNRESOLVED")
            if not history:
                category="INITIAL_OBSERVATION"
            elif any(key in changed for key in ("mint_authority","freeze_authority","sensitive_extension_details","active_extension_risks","unresolved_extension_risks","chain_permission_status")):
                category="CHAIN_PERMISSION_CHANGE"
            elif coverage_changed:
                category="ASSESSMENT_CHANGE_WITH_COVERAGE_CHANGE"
            else:
                category="ASSESSMENT_CHANGE"
            evidence_changes=[
                {"field":key,"before":previous.get(key),"after":snapshot.get(key)}
                for key in changed
            ] if history else [{"field":"INITIAL_OBSERVATION","before":None,"after":snapshot}]
            entry={
                "observed_at":report.get("observed_at") or time.time(),
                "preset":preset,
                "structure_rating":snapshot["structure_rating"],
                "investment_rating":snapshot["investment_rating"],
                "change_category":category,
                "changed_fields":changed if history else list(snapshot),
                "coverage_changed_fields":coverage_changed,
                "new_evidence":evidence_changes,
                "removed_uncertainty":removed_uncertainty,
                "new_risk":new_risk,
                "reason":"首次观测" if not history else category+"：" + ", ".join(changed),
                "snapshot":snapshot,
                "extension_audit_snapshot":extension_audit_snapshot,
                "coverage_snapshot":coverage_snapshot,
            }
            history.append(entry)
            history=history[-100:]
            _atomic_write_text(history_path,json.dumps(history,ensure_ascii=False,indent=2,sort_keys=True,default=str))
        report["assessment_history"]=[
            {k:v for k,v in row.items() if k not in {"snapshot","coverage_snapshot","extension_audit_snapshot"}} for row in history[-20:]
        ]
        report["assessment_history_context"]={
            "current_preset":preset,
            "coverage_changed_since_previous_observation":bool(coverage_changed),
            "coverage_snapshot":coverage_snapshot,
            "current_extension_audit_details":extension_audit_snapshot,
        }

    @classmethod
    def _valid_completed_report(cls, report: dict, job_id: str, mint: str) -> bool:
        # Required structure of an analyzer report, not a completeness verdict.
        if not isinstance(report, dict) or not cls._valid_job_id(job_id):
            return False
        if report.get("ca_job_id") != job_id or report.get("mint") != mint:
            return False
        if report.get("schema_version") != 2 or report.get("source") != "SOLANA_FINALIZED_JSON_RPC":
            return False
        observed = report.get("observed_at")
        if isinstance(observed, bool) or not isinstance(observed, (int, float)) or not math.isfinite(observed) or observed <= 0:
            return False
        return (isinstance(report.get("coverage"), dict)
                and isinstance(report.get("holders"), list)
                and isinstance(report.get("metrics"), dict)
                and isinstance(report.get("assessment"), dict)
                and isinstance(report.get("token_profile"), dict)
                and isinstance(report.get("limitations"), list))

    def _run(self, job_id: str):
        with self.lock:
            job = self.jobs[job_id]
            job["status"] = "RUNNING"
            job["started_at"] = job.get("started_at") or time.time()
            mint = job["mint"]
            preset = job["preset"]
            query = _ca_query_fields(job)
            scope = query.get("query_scope", "full")
            checkpoint_enabled = job.get("checkpoint_version") == 1
        cache = checkpoint = None
        try:
            cache = RpcCache(self.cache_path)
            opts = CLUSTER_PRESETS[preset]
            wire_budget = CLUSTER_RPC_JOB_BUDGETS[preset]
            registry = load_registry(self.registry_path)
            binding = self._checkpoint_binding(preset, query, registry=registry) if checkpoint_enabled else None
            base_report = self._query_base(job) if "base_job_id" in query else None
            active_budget = wire_budget
            if checkpoint_enabled:
                checkpoint = JobCheckpoint(self.checkpoint_root, job_id)
                checkpoint.begin(binding, wire_budget)
                active_budget = checkpoint.transport_budget()
            rpc = SolanaReadOnlyRPC(
                self.rpc_endpoint,
                fallback_endpoints=[],
                cache=cache,
                **active_budget,
                **self._rpc_pacing_kwargs(),
            )
            if checkpoint is not None:
                rpc = enable(CheckpointRPC(checkpoint, rpc), getattr(self, "rpc_endpoints", ()))
            def source_client(name, enabled=True):
                client = getattr(self, name, None) if enabled else None
                return CheckpointClient(checkpoint, client, name) if checkpoint is not None and client is not None else client
            report = WalletClusterAnalyzer(
                mint,
                rpc=rpc,
                special_registry=registry,
                deep_holders=opts["deep_holders"],
                history_per_holder=opts["history_per_holder"],
                funding_lookback=opts["funding_lookback"],
                adaptive_history_per_holder=opts.get("adaptive_history_per_holder"),
                adaptive_funding_lookback=opts.get("adaptive_funding_lookback"),
                enumerate_holder_ranks=opts.get("enumerate_holder_ranks",False),
                adaptive_history_max_pages=opts.get("adaptive_history_max_pages",1),
                adaptive_funding_max_pages=opts.get("adaptive_funding_max_pages",1),
                exhaust_history=opts.get("exhaust_history",False),
                source_end_holder_page_size=opts.get("source_end_holder_page_size"),
                market_client=source_client("market_client"),
                independent_market_client=source_client("independent_market_client", scope!="wallet"),
                compare_market_sources=opts.get("compare_market_sources",False),
                narrative_client=source_client("narrative_client", opts.get("collect_narrative")),
                collect_narrative=opts.get("collect_narrative",False),
                read_pool_vaults=opts.get("read_pool_vaults",False),
                audit_holder_binary=opts.get("audit_holder_binary",False),
                read_launch_identity=opts.get("read_launch_identity",False),
                progress_callback=lambda stage,details:self._set_progress(job_id,stage,details),
                **({"query_scope": scope, "focus_owner": query.get("focus_owner"),
                    "wallet_base": base_report if scope == "wallet" else None,
                    "collect_wallet_pnl": query.get("wallet_pnl_version") in {1, 2, 3},
                    "wallet_pnl_version": query.get("wallet_pnl_version", 1),
                    "read_launch_flow": scope == "full",
                    **({"opening_base": {**base_report, "_opening_pool": query.get("opening_pool")}} if scope in {"opening","holders"} else {})}
                   if query else {}),
            ).analyze()
            if query:
                report.update(query)
            if scope == "full" and base_report is not None:
                # An earlier checkpoint without a pinned opening must never
                # pick up a newer sibling that appeared during the interruption.
                from .ca_latest import opening_fields
                snapshot = (checkpoint.opening_prior if checkpoint and "opening_prior_sha256" in checkpoint.meta
                            else opening_fields(base_report))
                if snapshot is not None:
                    report["overview_opening"] = snapshot
            if checkpoint is not None:
                checkpoint.check_binding(self._checkpoint_binding(preset, query), wire_budget)
                if base_report is not None:
                    self._query_base(job)
                checkpoint.assert_can_publish()
                report["collection_checkpoint"] = checkpoint.provenance()
                report.setdefault("coverage", {})["rpc_call_count_scope"] = "JOB_RESERVED_ATTEMPTS_INCLUDING_UNCERTAIN_CRASH_OUTCOMES"
                if checkpoint.meta["resume_count"]:
                    report["completed_at"] = time.time()
                    report["observed_at"] = checkpoint.meta["started_at"]
            # Recompute for every newly produced report; legacy GETs remain unchanged.
            report["analysis_completeness"] = report_completeness(report)
            # Do not persist/publish a successful job after an exhausted RPC deadline
            # or a terminal failed attempt, even if a future analyzer catches an error.
            rpc.assert_can_publish()
            # Bind a successful saved CA report to the actual submitted job.
            # Historical reports without this field remain unverified by job ID.
            report["ca_job_id"] = job_id
            if not self._valid_completed_report(report, job_id, mint):
                raise ValueError("CA_COMPLETED_REPORT_SCHEMA_INVALID")
            self._set_progress(job_id,"REPORT_PERSISTING",{"deep_holders_scanned":(report.get("coverage") or {}).get("deep_holders_scanned"),"adaptive_deepened":len((report.get("coverage") or {}).get("adaptive_deepened_owners") or [])})
            stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + job_id
            out = self.report_root / mint
            out.mkdir(parents=True, exist_ok=True)
            if scope == "full":
                self._attach_assessment_history(out,report,preset)
            payload = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
            if scope == "full":
                _atomic_write_text(out / f"{stamp}.json", payload)
                _atomic_write_text(out / f"{stamp}.md", markdown(report))
            by_job = self.report_root / "_jobs"
            by_job.mkdir(parents=True, exist_ok=True)
            _atomic_write_text(by_job / f"{job_id}.json", payload)
            from .ca_latest import should_publish
            # Completion is independent of winning a mutable pointer. Serialize
            # comparison and replacement with other scoped workers.
            marker = {
                "version": 1, "status": "DONE", "ca_job_id": job_id,
                "mint": mint, "job_created_at": job.get("created_at"),
                "report_sha256": hashlib.sha256(payload.encode("utf-8")).hexdigest(),
            }
            with self.lock:
                self._prune_jobs_locked()
                publish = should_publish(self, report, marker["job_created_at"], base_report)
                from .ca_saved import commit_report
                commit_report(_atomic_write_text, out, by_job, job_id, marker,
                              payload if publish and scope == "full" else None)
                if publish and scope == "overview":
                    _atomic_write_text(out / "latest-overview-job.txt", job_id)
                elif publish and scope in {"opening","holders"}:
                    from .ca_latest import child_pointer
                    _atomic_write_text(out / child_pointer(scope, report["base_job_id"], report.get("opening_pool")), job_id)
                elif publish and scope == "wallet":
                    _atomic_write_text(out / f"wallet-{report['base_job_id']}-{report['focus_owner']}.txt", job_id)
            if checkpoint is not None:checkpoint.finish("DONE")
            # Marker is the irreversible success boundary. No later failure
            # may turn a committed result into a persisted ERROR.
            with self.lock:
                job = self.jobs[job_id]
                job["status"] = "DONE"
                job["finished_at"] = time.time()
                job["progress"] = {"stage":"DONE","updated_at":job["finished_at"]}
            if self.evidence_enabled and scope == "full":
                try:
                    self.evidence_spool.ca_done(mint=mint, job_id=job_id, report=report)
                    self.evidence_executor.submit(GitEvidencePublisher(self.evidence_spool).sync)
                except Exception:
                    # This optional export cannot revoke the DONE commit.
                    pass
        except CheckpointError as exc:
            if checkpoint is not None and str(exc) in {
                    "CA_CHECKPOINT_HOLDER_PAGE_INTERRUPTED", "CA_CHECKPOINT_SOURCE_INTERRUPTED"}:
                # Release the lease before exposing the resume button. begin()
                # replays committed reads and retries the failed request.
                checkpoint.finish("PAUSED")
                checkpoint.close()
                checkpoint = None
                paused = self._paused_job(job_id)
                if paused is not None:
                    with self.lock:
                        self.jobs[job_id].update(paused)
                    return
            if self._saved_job_report(job_id) is not None:
                with self.lock:
                    job = self.jobs[job_id]
                    job.update(status="DONE", error=None, finished_at=time.time())
                    job["progress"] = {"stage": "DONE", "updated_at": job["finished_at"]}
                return
            with self.lock:
                job = self.jobs[job_id]
                job.update(status="ERROR", finished_at=time.time(),
                           error={"type": "CA_CHECKPOINT_UNAVAILABLE", "reason": str(exc),
                                  "message": "CLUSTER_ANALYSIS_CHECKPOINT_UNAVAILABLE"})
                job["progress"] = {"stage": "ERROR", "updated_at": job["finished_at"]}
        except RPCJobBudgetExceeded as exc:
            if self._saved_job_report(job_id) is not None:
                with self.lock:
                    job = self.jobs[job_id]
                    job["status"] = "DONE"
                    job["error"] = None
                    job["finished_at"] = job.get("finished_at") or time.time()
                    job["progress"] = {"stage": "DONE", "updated_at": job["finished_at"]}
                return
            # A budget stop is not a successful report. Preserve existing latest.json;
            # neither persist a partial report nor publish a DONE notification.
            with self.lock:
                job = self.jobs[job_id]
                job["status"] = "ERROR"
                job["finished_at"] = time.time()
                job["error"] = {
                    "type": "RPC_JOB_BUDGET_EXHAUSTED",
                    "reason": str(exc),  # Only our fixed non-sensitive error codes.
                    "message": "CLUSTER_ANALYSIS_INCOMPLETE_BUDGET_EXHAUSTED",
                }
                job["progress"] = {
                    "stage": "RPC_BUDGET_EXHAUSTED",
                    "updated_at": job["finished_at"],
                    "wire_attempts": rpc.calls,
                    "wire_attempt_limit": wire_budget["max_wire_attempts"],
                    "elapsed_seconds_limit": wire_budget["max_elapsed_seconds"],
                }
                self._prune_jobs_locked()
        except Exception as exc:
            if self._saved_job_report(job_id) is not None:
                with self.lock:
                    job = self.jobs[job_id]
                    job["status"] = "DONE"
                    job["error"] = None
                    job["finished_at"] = job.get("finished_at") or time.time()
                    job["progress"] = {"stage": "DONE", "updated_at": job["finished_at"]}
                return
            with self.lock:
                job = self.jobs[job_id]
                job["status"] = "ERROR"
                job["finished_at"] = time.time()
                # Never surface exception messages: a network/lib error may
                # interpolate authenticated RPC URLs or request headers.
                job["error"] = {
                    "type": type(exc).__name__,
                    "message": "CLUSTER_ANALYSIS_UNAVAILABLE",
                }
                job["progress"] = {"stage":"ERROR","updated_at":job["finished_at"]}
                self._prune_jobs_locked()
        finally:
            try:
                if cache is not None:cache.close()
            finally:
                if checkpoint is not None:
                    try:
                        if checkpoint.lock_fd is not None and self.jobs[job_id]["status"] != "DONE":
                            checkpoint.finish("ERROR")
                    finally:checkpoint.close()
            if self.jobs[job_id]["status"] == "ERROR":
                paused = self._paused_job(job_id)
                with self.lock:
                    self.jobs[job_id]["resume_available"] = bool(paused and paused["resume_available"])

    @staticmethod
    def _valid_job_id(job_id: str) -> bool:
        return isinstance(job_id, str) and re.fullmatch(r"[0-9a-f]{32}", job_id) is not None

    def _saved_job_report_with_digest(self, job_id: str) -> tuple[dict, str] | None:
        from .ca_saved import read_committed_report
        return read_committed_report(self, job_id)

    def _saved_job_report(self, job_id: str) -> dict | None:
        saved = self._saved_job_report_with_digest(job_id)
        return saved[0] if saved is not None else None

    @staticmethod
    def _saved_avatar_metadata(report, mint):
        launch = report.get("launch_identity")
        metadata = launch.get("metadata") if isinstance(launch, dict) else None
        if not isinstance(metadata, dict) or metadata.get("status") != "VERIFIED_CHAIN_STATE" or metadata.get("mint") != mint:
            return None
        narrative = report.get("narrative")
        origin = narrative.get("origin") if isinstance(narrative, dict) else None
        creator = origin.get("creator_metadata") if isinstance(origin, dict) else None
        if not isinstance(creator, dict):
            return None
        url, sha = creator.get("uri"), creator.get("response_sha256")
        if (not token_image_url(url) or urlparse(url).hostname == DEX_IMAGE_HOST
                or not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha)):
            return None
        # The older report records both the chain URI and the exact gateway that was read.
        try:
            if url not in {canonical_url(candidate) for candidate in ipfs_candidates(metadata.get("uri"))}:
                return None
        except ValueError:
            return None
        reads = origin.get("reads")
        if not isinstance(reads, list) or not any(
            isinstance(read, dict) and read.get("kind") == "CREATOR_METADATA_JSON"
            and read.get("status") == "OK" and read.get("requested") is True
            and read.get("url") == url and read.get("response_sha256") == sha
            for read in reads
        ):
            return None
        return url, sha

    def _recover_avatar(self, url, sha):
        key = (url, sha)
        with self._avatar_lock:
            cached = self._avatar_cache.get(key)
            if cached is not None and time.monotonic() < cached[0]:
                self._avatar_cache.move_to_end(key)
                return cached[1]
            pending = self._avatar_inflight.get(key)
            if pending is None:
                if len(self._avatar_inflight) >= 8:
                    return None
                self._avatar_inflight[key] = Future()
        if pending is not None:
            try:
                return pending.result(timeout=16)
            except TimeoutError:
                return None
        image = None
        try:
            read = read_public_json(url)
            if isinstance(read, dict) and read.get("status") == "OK" and read.get("response_sha256") == sha:
                document = read.get("json")
                if isinstance(document, dict):
                    image = metadata_image_url(document.get("image"), url, preferred_gateway="ipfs.filebase.io")
            return image
        except (OSError, ValueError, TypeError, RecursionError):
            return None
        finally:
            with self._avatar_lock:
                self._avatar_cache[key] = (time.monotonic() + (3600 if image else 30), image)
                self._avatar_cache.move_to_end(key)
                if len(self._avatar_cache) > 128:
                    self._avatar_cache.popitem(last=False)
                self._avatar_inflight.pop(key).set_result(image)

    def token_avatar(self, mint: str, job_id: str) -> dict | None:
        mint = self.validate_mint(mint)
        if not self._valid_job_id(job_id):
            raise ValueError("INVALID_CA_JOB_ID")
        report = self._saved_job_report(job_id)
        if report is None or report["mint"] != mint:
            return None
        result = {"mint": mint, "job_id": job_id, "token_avatar": None}
        profile = report["token_profile"]
        if profile.get("status") != "OK" or profile.get("is_initialized") is not True:
            return result
        saved = report.get("token_avatar")
        if (isinstance(saved, dict) and saved.get("mint") == mint
                and saved.get("source") in ("DEXSCREENER_API", "CHAIN_METADATA_URI")
                and token_image_url(saved.get("url"))):
            result["token_avatar"] = {"mint": mint, "url": saved["url"], "source": saved["source"]}
        else:
            metadata = self._saved_avatar_metadata(report, mint)
            image = self._recover_avatar(*metadata) if metadata else None
            if image:
                result["token_avatar"] = {"mint": mint, "url": image, "source": "CHAIN_METADATA_URI"}
        return result

    def narrative_supplement(self, mint: str, job_id: str) -> dict | None:
        mint = self.validate_mint(mint)
        if not self._valid_job_id(job_id):
            raise ValueError('INVALID_CA_JOB_ID')
        saved = self._saved_job_report_with_digest(job_id)
        if saved is None or saved[0]['mint'] != mint:
            return None
        from .narrative_supplement import read_narrative_supplement
        return read_narrative_supplement(self.control_root, saved[0], saved[1])

    def get(self, job_id: str) -> dict | None:
        error_job = None
        with self.lock:
            job = self.jobs.get(job_id)
            # A paused job's parent chain, lease or deadline can change while
            # this worker is still alive. Revalidate it just as on restart.
            if job is not None and job.get("status") != "PAUSED":
                if job.get("status") != "ERROR":return self._public_job(job)
                error_job = self._public_job(job)
                future = job.get("future")
                if future is not None and future.running():
                    # The worker is still releasing its checkpoint lease. Do
                    # not let a poll drop the user's pending task in this gap.
                    error_job.update(status="RUNNING", finished_at=None, error=None,
                                     progress={"stage":"RUNNING"}, resume_available=False)
                    return error_job
        # Only a previously completed, durable exact-ID report can restore DONE.
        report = self._saved_job_report(job_id)
        if report is not None:
            return self._restored_job(report)
        paused = self._paused_job(job_id)
        if error_job is None:
            return paused
        error_job["resume_available"] = bool(paused and paused["resume_available"])
        if paused and "resume_unavailable_reason" in paused:
            error_job["resume_unavailable_reason"] = paused["resume_unavailable_reason"]
        else:
            error_job.pop("resume_unavailable_reason", None)
        return error_job

    @staticmethod
    def _restored_job(report: dict) -> dict:
        return {
            "job_id": report["ca_job_id"], "mint": report["mint"], "status": "DONE",
            "created_at": None, "started_at": None, "finished_at": None,
            "error": None,
            "progress": {"stage": "DONE", "source": "SAVED_CA_REPORT"},
            "restored_from_saved_report": True,
            **_ca_query_fields(report),
        }

    def _market_pool_peer(self, mint, job_id, pool):
        report = self.latest(mint, job_id=job_id)
        if (not report or report.get("ca_job_id") != job_id or report.get("mint") != mint
                or report.get("query_scope") not in {"overview","full","opening","holders"}):
            return None
        return report_pool(mint,report.get("token_profile") or {},report.get("market") or {},pool)

    def market_trades(self, mint, job_id, pool, refresh=None):
        if not self._valid_job_id(job_id) or refresh not in (None, "1"):
            raise ValueError("INVALID_CA_MARKET_QUERY")
        peer = self._market_pool_peer(mint,job_id,pool)
        if not peer:
            return None
        return {"job_id":job_id,**self.ca_market_series.read_trades(mint,pool,peer,refresh=refresh=="1")}

    def latest(self, mint: str, job_id: str | None = None) -> dict | None:
        from .ca_latest import select_report
        mint = self.validate_mint(mint)
        if job_id is not None:
            if not self._valid_job_id(job_id):
                raise ValueError("INVALID_CA_JOB_ID")
            saved = self._saved_job_report(job_id)
            return saved if saved is not None and saved["mint"] == mint else None
        with self.lock:
            return select_report(self, mint)

class DashboardState:
    def __init__(self, production_root: Path, control_root: Path, *, usd_source=None, allow_usd_refresh=True):
        self.frank = FrankReader(production_root)
        self.control_root = Path(control_root)
        self.frank_buy_usd_source = usd_source
        self.allow_usd_refresh = allow_usd_refresh
        self.watch_metadata = WatchMetadataStore(self.control_root)
        self.control_db = self.control_root / "mission-control.sqlite"
        self.notification_audit = FrankNotificationAudit(self.frank.database, self.control_db, self.control_root)
        self.control_health = self.control_root / "mission-control-health.json"
        self.cluster_jobs = ClusterJobManager(self.control_root, production_root, parallel_ca_scopes=True)
        code_sha = os.environ.get("FRANK_DASHBOARD_SOURCE_SHA", "UNPINNED")
        if not re.fullmatch(r"[a-f0-9]{40}", code_sha):
            code_sha = "UNPINNED"
        self.evidence_manifests = EvidenceManifests(self.control_root, self.frank.database,
                                                   archive_root=self.frank.root / "raw",
                                                   legacy_archive_root=os.environ.get("FRANK_DASHBOARD_LEGACY_ARCHIVE_DIR") or None,
                                                   code_sha=code_sha)
        # Reuse the already configured source; do not create a new provider/key.
        endpoints = self.cluster_jobs.rpc_endpoints
        self.research = ResearchData(
            self.control_root, wallet=FRANK_WALLET,
            rpc_factory=lambda: OwnerRPC(endpoints), market_client=self.cluster_jobs.market_client,
            observed_mints=lambda: [r["mint"] for r in read_frank_watchlist(
                self.frank.database, person_id=self.frank.person_id)["rows"]],
            model_positions=lambda: {r["mint"]:r.get("position_state","UNKNOWN") for r in self.frank.candidates()},
            signal_mints=lambda: [r["mint"] for r in self.frank.candidates()],
            binding=research_digest({"wallet":FRANK_WALLET,
                "endpoints":[_ca_primary_identity(endpoint) for endpoint in endpoints],
                "versions":{name:hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
                    for name in ("wallet_refresh.py","source_evidence.py","market_observations.py","research_data.py")},
                "market_adapter":hashlib.sha256(Path(__file__).resolve().parents[1].joinpath("meme/market.py").read_bytes()).hexdigest()}),
            code_sha=code_sha,
        )
        self.wallet_cost = WalletCostStore(self.control_root, self.evidence_manifests,
                                          self.research.market_rows, code_sha=code_sha)
        self.risk_runs = FrankRiskRuns(self.control_root, code_sha=code_sha)
        self.frank_quote = FrankQuoteService(ExplicitJupiterQuoteClient(None))

    def risk_input(self, manifest_id, request_key):
        if manifest_id is None:
            key = "frank-risk:" + hashlib.sha256(request_key.encode()).hexdigest()
            manifest_id = self.evidence_manifests.create("facts", key)["manifest_id"]
        metadata, rows = self.evidence_manifests.cost_input(manifest_id)
        balances = self.research.latest("balance")
        if (not balances or balances.get("status") != "COMPLETE_WITHIN_SCOPE"
                or balances.get("wallet") != self.research.wallet
                or balances.get("source_binding") != self.research.binding):
            balances = None
        return build_risk_inputs(metadata, rows, position_snapshot=balances,
                                 market=self.research.market_rows(), as_of=time.time())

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

    def mission_control_health(self):
        if not self.control_health.is_file():
            return {"status": "UNKNOWN", "reason": "MISSION_CONTROL_HEARTBEAT_MISSING"}
        try:
            health = json.loads(self.control_health.read_text())
        except (OSError, ValueError):
            return {"status": "UNKNOWN", "reason": "MISSION_CONTROL_HEARTBEAT_UNREADABLE"}
        if not isinstance(health, dict):
            return {"status": "UNKNOWN", "reason": "MISSION_CONTROL_HEARTBEAT_INVALID"}
        # This is a display snapshot, not permission to resume the stopped loop.
        # Keep the historical file and all delivery records untouched.
        health["recorded_status"] = health.get("status", "UNKNOWN")
        try:
            updated = datetime.fromisoformat(health["updated_at"].replace("Z", "+00:00"))
            if updated.tzinfo is None:
                raise ValueError("TIMEZONE_REQUIRED")
            age = time.time() - updated.timestamp()
            if not math.isfinite(age) or age < 0:
                raise ValueError("INVALID_HEARTBEAT_TIME")
        except (KeyError, AttributeError, TypeError, ValueError, OverflowError, OSError):
            health.update(status="UNKNOWN", heartbeat_age_seconds=None,
                          heartbeat_reason="MISSION_CONTROL_HEARTBEAT_TIME_INVALID")
        else:
            health["heartbeat_age_seconds"] = round(age, 3)
            if age > 120:
                health.update(status="STALE", heartbeat_reason="MISSION_CONTROL_HEARTBEAT_STALE")
        if not self.control_db.is_file():
            health["manual_review_breakdown_available"] = False
            health["manual_review_breakdown_error"] = "CONTROL_DB_UNAVAILABLE"
            return health

        # Read-only live breakdown for display. Keep all immutable delivery
        # records and leave the Mission Loop's health file untouched.
        db = None
        try:
            db = open_control_ro(self.control_db)
            rows = [dict(row) for row in db.execute("""
                SELECT o.channel, o.status AS outbox_status,
                       o.last_error, o.attempts AS outbox_attempts,
                       g.status AS gmail_status, g.attempt_count AS gmail_attempts,
                       g.sent_at, g.gmail_message_id,
                       l.status AS local_status, l.delivered_at AS local_delivered_at
                FROM decision_outbox AS o
                LEFT JOIN gmail_delivery AS g
                  ON o.channel='gmail' AND g.decision_id=o.decision_id
                LEFT JOIN local_delivery AS l
                  ON o.channel='local' AND l.decision_id=o.decision_id
                WHERE o.status IN ('MANUAL_REVIEW','SENDING','SENT_UNVERIFIED')
            """).fetchall()]
        except (OSError, sqlite3.DatabaseError) as exc:
            # No invented 0 pending count; stale legacy totals may omit sends.
            health["manual_review_breakdown_available"] = False
            health["manual_review_breakdown_error"] = type(exc).__name__
            return health
        finally:
            if db is not None:
                db.close()
        breakdown = summarize_manual_reviews(rows)
        health.update(breakdown)
        health["manual_review_breakdown_error"] = None
        health["manual_review_gmail_count"] = (
            breakdown["manual_review_expired_unsent_gmail_count"]
            + breakdown["manual_review_actionable_gmail_count"]
        )
        health["manual_review_local_count"] = (
            breakdown["manual_review_expired_unsent_local_count"]
            + breakdown["manual_review_actionable_local_count"]
        )
        health["manual_review_total_count"] = (
            breakdown["manual_review_expired_unsent_count"]
            + breakdown["manual_review_actionable_count"]
        )
        return health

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

    def follow_opportunities(self):
        """Source-only F01 facts; deliberately no quote, approval, or LIVE delivery."""
        try:
            now = time.time()
            candidates = self.candidates()
            runtime = self.frank.runtime()
            if not isinstance(runtime, dict):
                raise ValueError("F01_INVALID_RUNTIME")
            return partition_source_only(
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

    def frank_buys(self, *, refresh_usd=False, **query):
        qualifications = qualification_path(default=self.control_root / "frank-buy-qualifications.json")
        now = time.time()
        result = read_buys(self.frank.database, qualifications, as_of=int(now),
                           archive_root=self.evidence_manifests.archive_root,
                           legacy_archive_root=self.evidence_manifests.legacy_archive_root,
                           usd_evidence_path=self.control_root / "frank-buy-usd-evidence.json",
                           category_evidence_path=self.control_root / "frank-buy-category-evidence.json",
                           category_index_path=self.control_root / "frank-buy-category-index.json",
                           usd_source=self.frank_buy_usd_source, refresh_usd=refresh_usd and self.allow_usd_refresh, **query)
        if result["status"] == "LOCAL_EVIDENCE_ONLY" and not result["rows"]:
            result["scanner_coverage"] = self.frank.buy_scan_coverage(now)
        if not query.get("timeline") and not query.get("history_projection"):
            health = self.frank.runtime(now)
            state = health.get("service_status")
            if state in ("MODEL_BLOCKED", "MODEL_WAITING"):
                result["scanner_notice"] = "RAW_RETRY" if state == "MODEL_WAITING" else "MODEL_BLOCKED"
            elif gap := collection_gap(health, now=now):
                result["scanner_notice"] = gap
        return result

    def frank_signed_activity(self, days=1, *, page_size=None, cursor=None, kind="ALL", mint=None, signature=None):
        """Complete local indexed ranges; optional pages never cap total history."""
        try:
            if page_size is None:
                result = read_signed_activity(self.frank.database, int(time.time()), days=days)
            else:
                result = activity_page(self.frank.database, int(time.time()), days=days,
                                       page_size=page_size, cursor=cursor, kind=kind, mint=mint, signature=signature)
            return {"status": "INDEXED_LOCAL_ONLY", **result}
        except (ValueError, OSError, sqlite3.DatabaseError) as exc:
            known = CURSOR_ERRORS | {"INDEX_WINDOW_TOO_LARGE_NOT_TRUNCATED", "INVALID_ACTIVITY_RANGE",
                                     "INVALID_ACTIVITY_PAGE_SIZE", "INVALID_ACTIVITY_KIND", "INVALID_ACTIVITY_MINT",
                                     "INVALID_ACTIVITY_SIGNATURE"}
            reason = str(exc) if isinstance(exc, ValueError) and str(exc) in known else "LOCAL_ACTIVITY_SOURCE_UNAVAILABLE"
            return {
                "status": "UNAVAILABLE", "reason": reason,
                "scope": "LOCAL_INDEX_ONLY_NOT_COMPLETE_CHAIN",
                "full_chain_verified": False, "current_balance_verified": False,
                "rows": [], "signatures": None,
            }

    def frank_observed_watchlist(self):
        try:
            observed = read_frank_watchlist(
                self.frank.database, person_id=self.frank.person_id, as_of=int(time.time()))
        except (OSError, ValueError, sqlite3.Error):
            return {
                "schema_version": 1, "status": "SOURCE_UNAVAILABLE",
                "scope": "LOCAL_INDEX_ONLY_NOT_COMPLETE_CHAIN",
                "chain_completeness_verified": False,
                "summary": {}, "rows": [],
            }
        # Historical, dated on-chain ATA gap evidence is a separate overlay.
        # It does not feed the frozen signal/writer or modify local BUY/SELL
        # counts. A missing/invalid file leaves each mint as NOT_AUDITED.
        gap_file = (Path(__file__).resolve().parents[3] / "meme" / "evidence" /
                    "frank-v2-ata-index-scope-correction-2026-10-11.json")
        override = self.control_root / "frank-ata-gap-evidence.json"
        if override.is_file():
            gap_file = override
        try:
            source = None
            if gap_file.is_file():
                if gap_file.stat().st_size > 100_000:
                    raise ValueError("ATA_GAP_FILE_OVER_LIMIT")
                source = json.loads(gap_file.read_text(encoding="utf-8"))
            observed = annotate_known_ata_gaps(observed, source)
        except (OSError, ValueError, TypeError):
            observed = annotate_known_ata_gaps(observed, None)
            observed["ata_gap_source_status"] = "INVALID_EVIDENCE_IGNORED"
        # Optional dated, manually imported read-only provenance. No network
        # call, balance scan, writer intervention, or automatic deployment.
        snapshot = self.control_root / "frank-inventory-snapshot.json"
        snapshot_origin = "CONTROL_ROOT_EXPLICIT_IMPORT"
        # lstat distinguishes truly absent input from a broken symlink or
        # directory. An invalid explicit source must never select another one.
        try:
            snapshot.lstat()
        except FileNotFoundError:
            # Reuse PR #110's dated evidence already checked into this repo.
            # This is a historic point-in-time sample, never current inventory.
            snapshot = (Path(__file__).resolve().parents[3] / "meme" / "evidence" /
                        "frank-v2-thirty-two-mint-finalized-2026-10-11.json")
            snapshot_origin = "REPO_DATED_2026_10_11_NOT_LIVE"
            if not snapshot.is_file() or snapshot.is_symlink():
                observed["snapshot_status"] = "SNAPSHOT_NOT_PRESENT"
                return observed
        except OSError:
            observed["snapshot_status"] = "SNAPSHOT_INVALID_READ_ONLY_IGNORED"
            return observed
        if not snapshot.is_file() or snapshot.is_symlink():
            observed["snapshot_status"] = "SNAPSHOT_INVALID_READ_ONLY_IGNORED"
            return observed
        try:
            if snapshot.stat().st_size > 500_000:
                raise InventoryEvidenceError("OVERSIZED_SNAPSHOT")
            source = json.loads(snapshot.read_text(encoding="utf-8"))
            reconciled = reconcile_watchlist(observed, source)
            reconciled["snapshot_origin"] = snapshot_origin
            return reconciled
        except (OSError, ValueError, InventoryEvidenceError, TypeError):
            observed["snapshot_status"] = "SNAPSHOT_INVALID_READ_ONLY_IGNORED"
            return observed

    def frank_d2_at_slot(self, *, mint=None, page=0):
        """Separate private D2 GET lane; never changes the old watchlist."""
        return query_d2(self.control_root, mint=mint, page=page)

    def frank_personal_watchlist(self):
        observed = self.frank_observed_watchlist()
        revision, preferences = self.watch_metadata.preferences()
        by_mint = {r["mint"]: r for r in preferences}
        rows = []
        for row in observed.get("rows", []):
            mint = row["mint"]
            rows.append({**row, "user_metadata": by_mint.pop(mint, None)})
        # User-selected mints outside the index remain reachable, with no
        # invented chain, trade or model state.
        rows.extend({"mint": mint, "watch_state": "USER_ONLY",
                     "origin_scope": "USER_METADATA_ONLY", "user_metadata": pref}
                    for mint, pref in by_mint.items())
        return {**observed, "rows": rows, "metadata_revision": revision,
                "user_preferences_scope": "USER_VIEW_ONLY_NOT_MODEL_OR_CHAIN"}

    def recent_trades(self):
        return self.frank.recent_trades(100)

    def activity_coverage(self):
        return self.frank.activity_coverage()

    def review_activity(self):
        return self.frank.review_activity(30)

    def decisions(self):
        rows = self._control_query("SELECT * FROM decision_events ORDER BY rowid DESC LIMIT 100")
        for row in rows:
            row["body"] = json.loads(row["body"])
        return rows


class Handler(BaseHTTPRequestHandler):
    state: DashboardState = None
    static_root: Path = Path(__file__).with_name("static")

    def log_message(self, *_):
        return

    def _allowed_host(self):
        return _host_header_is_loopback(self.headers.get("Host"))

    def _research_origin(self, *, write=False):
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin")
        if origin is not None and origin != "http://" + host:
            return False
        if write:
            return origin == "http://" + host
        return self.headers.get("X-Frank-Research-Read") == "1"

    def _research_get(self, path):
        if not self._research_origin():
            return self._json({"error":"SAME_ORIGIN_READ_REQUIRED"},403)
        try:
            params = parse_qs(urlparse(self.path).query,keep_blank_values=True,max_num_fields=5)
            if any(len(v)!=1 for v in params.values()):
                raise ValueError("INVALID_QUERY")
            params = {k:v[0] for k,v in params.items()}
            research = self.state.research
            if path in {"/api/frank-balance-refresh", "/api/frank-market-refresh"}:
                if set(params)!={"refresh_id"}:raise ValueError("INVALID_QUERY")
                job=research.job(params["refresh_id"],"balance" if "balance" in path else "market")
                return self._json(job or {"error":"JOB_NOT_FOUND"},200 if job else 404)
            if set(params)-{"snapshot_id","mint","limit","cursor"}:raise ValueError("INVALID_QUERY")
            if "mint" in params and not SOLANA_PUBKEY_RE.fullmatch(params["mint"]):raise ValueError("INVALID_MINT")
            raw_limit=params.pop("limit","100")
            if not re.fullmatch(r"[0-9]{1,4}",raw_limit) or not 1<=int(raw_limit)<=1000:raise ValueError("INVALID_PAGE_SIZE")
            limit=int(raw_limit)
            if path=="/api/frank-positions":
                return self._json(research.positions(**params,limit=limit))
            if "snapshot_id" in params:raise ValueError("INVALID_QUERY")
            observations=research.market_rows()
            mint=params.get("mint")
            rows=[r for m,r in sorted(observations.items()) if mint is None or mint==m]
            page=research.page(rows,"market",research_digest(rows),mint,limit,params.get("cursor"))
            return self._json({"status":"OK" if observations else "UNAVAILABLE",**page,"as_of":time.time(),"max_age_seconds":60})
        except ValueError as exc:
            reason=str(exc)
            code=409 if reason in {"CURSOR_QUERY_CHANGED","SOURCE_BINDING_CHANGED"} else 400
            return self._json({"error":reason if reason in {"INVALID_QUERY","INVALID_MINT","INVALID_PAGE_SIZE","INVALID_CURSOR","INVALID_JOB_ID","CURSOR_QUERY_CHANGED","SOURCE_BINDING_CHANGED"} else "INVALID_QUERY"},code)
        except (OSError,sqlite3.Error):
            return self._json({"error":"LOCAL_RESEARCH_UNAVAILABLE"},503)

    def _watch_get(self, path):
        if not self._research_origin():
            return self._json({"error":"SAME_ORIGIN_READ_REQUIRED"},403)
        try:
            query = parse_qs(urlparse(self.path).query, keep_blank_values=True, max_num_fields=3)
            if any(len(v) != 1 for v in query.values()) or set(query)-{"mint","limit","cursor"}:
                raise ValueError
            params = {k:v[0] for k,v in query.items()}
            raw_limit = params.pop("limit", "100")
            if not re.fullmatch(r"[0-9]{1,4}", raw_limit):
                raise ValueError
            store = self.state.watch_metadata
            if path.endswith("-events"):
                if "mint" not in params:
                    raise ValueError
                return self._json(store.events(**params, limit=int(raw_limit)))
            return self._json(store.list(**params, limit=int(raw_limit)))
        except WatchMetadataError as exc:
            return self._json({"error":exc.code},exc.http_status)
        except (ValueError,TypeError,UnicodeError,RecursionError):
            return self._json({"error":"INVALID_METADATA_QUERY"},400)
        except (OSError,sqlite3.Error):
            return self._json({"error":"WATCH_METADATA_UNAVAILABLE"},503)

    def _manifest_get(self, path):
        if not self._research_origin():
            return self._json({"error":"SAME_ORIGIN_READ_REQUIRED"},403)
        try:
            query = parse_qs(urlparse(self.path).query, keep_blank_values=True, max_num_fields=7)
            if any(len(v)!=1 for v in query.values()):
                raise ValueError
            params = {k:v[0] for k,v in query.items()}
            allowed = {"manifest_id","kind","limit","cursor"}
            if path.endswith("-activity"):
                allowed |= {"days","mint"}
                if "manifest_id" not in params:
                    raise ValueError
                days = params.pop("days","all")
                if days not in {"1","7","30","all"}:
                    raise ValueError
                params["days"] = days if days=="all" else int(days)
            if set(params)-allowed:
                raise ValueError
            limit = params.pop("limit","100")
            if not re.fullmatch(r"[0-9]{1,4}",limit):
                raise ValueError
            method = self.state.evidence_manifests.activity if path.endswith("-activity") else self.state.evidence_manifests.manifests
            return self._json(method(**params,limit=int(limit)))
        except ManifestError as exc:
            return self._json({"error":exc.code},exc.http_status)
        except (ValueError,TypeError,UnicodeError,RecursionError):
            return self._json({"error":"INVALID_MANIFEST_QUERY"},400)
        except (OSError,sqlite3.Error):
            return self._json({"error":"MANIFEST_STORAGE_UNAVAILABLE"},503)

    def _wallet_cost_get(self, path):
        if not self._research_origin():
            return self._json({"error": "SAME_ORIGIN_READ_REQUIRED"}, 403)
        try:
            query = parse_qs(urlparse(self.path).query, keep_blank_values=True, max_num_fields=4)
            if any(len(values) != 1 for values in query.values()):
                raise ValueError
            params = {key: values[0] for key, values in query.items()}
            if path == "/api/frank-cost-rebuild":
                if set(params) != {"run_id"}:
                    raise ValueError
                return self._json(self.state.wallet_cost.get(**params))
            if set(params) - {"run_id", "mint", "limit", "cursor"}:
                raise ValueError
            limit = params.pop("limit", "100")
            if not re.fullmatch(r"[0-9]{1,4}", limit):
                raise ValueError
            return self._json(self.state.wallet_cost.page(**params, limit=int(limit)))
        except CostStoreError as exc:
            return self._json({"error": exc.code}, exc.http_status)
        except (ValueError, TypeError, UnicodeError, RecursionError):
            return self._json({"error": "INVALID_COST_QUERY"}, 400)

    def _history_coverage_get(self):
        if not self._research_origin():
            return self._json({"error": "SAME_ORIGIN_READ_REQUIRED"}, 403)
        try:
            params = parse_qs(urlparse(self.path).query, keep_blank_values=True, max_num_fields=1)
        except ValueError:
            return self._json({"error": "INVALID_COVERAGE_QUERY"}, 400)
        if params and set(params) != {"days"}:
            return self._json({"error": "INVALID_COVERAGE_QUERY"}, 400)
        days = params.get("days", ["all"])[0]
        if days not in {"all", "1", "7", "30"}:
            return self._json({"error": "INVALID_COVERAGE_RANGE"}, 400)
        try:
            return self._json(coverage_for_wallet(self.state.frank.database, int(time.time()),
                                                  days=days if days == "all" else int(days)))
        except CoverageError as exc:
            return self._json({"error": exc.code}, exc.http_status)

    def do_PATCH(self):
        if not self._allowed_host():
            return self.send_error(421, "loopback Host required")
        path = urlparse(self.path).path
        prefix = "/api/frank-watch-metadata/"
        if not path.startswith(prefix):
            return self.send_error(404)
        if not self._research_origin(write=True):
            return self._json({"error":"EXACT_SAME_ORIGIN_REQUIRED"},403)
        if not _content_type_is_json(self.headers.get("Content-Type")):
            return self._json({"error":"APPLICATION_JSON_REQUIRED"},415)
        try:
            if urlparse(self.path).query:
                raise ValueError
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 32768:
                raise ValueError
            def pairs(items):
                obj = {}
                for k,v in items:
                    if k in obj:
                        raise ValueError
                    obj[k] = v
                return obj
            body = json.loads(self.rfile.read(length), object_pairs_hook=pairs,
                              parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
            return self._json(self.state.watch_metadata.update(path[len(prefix):], body))
        except WatchMetadataError as exc:
            return self._json({"error":exc.code},exc.http_status)
        except (ValueError,TypeError,UnicodeError,RecursionError):
            return self._json({"error":"INVALID_METADATA_REQUEST"},400)
        except (OSError,sqlite3.Error):
            return self._json({"error":"WATCH_METADATA_UNAVAILABLE"},503)

    def _risk_get(self, path):
        if not self._research_origin():
            return self._json({"error": "SAME_ORIGIN_READ_REQUIRED"}, 403)
        try:
            query = parse_qs(urlparse(self.path).query, keep_blank_values=True, max_num_fields=4)
            if any(len(values) != 1 for values in query.values()):
                raise ValueError
            params = {key: values[0] for key, values in query.items()}
            if path == "/api/frank-intelligence-refresh":
                if set(params) != {"run_id"}:
                    raise ValueError
                return self._json(self.state.risk_runs.get(params["run_id"]))
            if set(params) - {"mint", "kind", "limit", "cursor"}:
                raise ValueError
            limit = params.pop("limit", "100")
            if not re.fullmatch(r"[0-9]{1,4}", limit):
                raise ValueError
            return self._json(self.state.risk_runs.page(**params, limit=int(limit)))
        except RiskRunError as exc:
            return self._json({"error": exc.code}, exc.http_status)
        except (ValueError, TypeError, UnicodeError, RecursionError):
            return self._json({"error": "INVALID_RISK_QUERY"}, 400)

    def _research_post(self, path):
        if not self._research_origin(write=True):
            return self._json({"error":"EXACT_SAME_ORIGIN_REQUIRED"},403)
        try:
            length=int(self.headers.get("Content-Length","0"))
            if not 0<length<=32768:raise ValueError("INVALID_REQUEST_SIZE")
            def pairs(items):
                obj={}
                for k,v in items:
                    if k in obj:raise ValueError("DUPLICATE_JSON_FIELD")
                    obj[k]=v
                return obj
            body=json.loads(self.rfile.read(length),object_pairs_hook=pairs,
                            parse_constant=lambda _: (_ for _ in ()).throw(ValueError("NONFINITE_JSON")))
            if not isinstance(body,dict):raise ValueError("INVALID_JSON_OBJECT")
            if path=="/api/frank-evidence-manifests":
                required = {"kind", "idempotency_key"}
                if not required <= set(body) <= required | {"supersedes_manifest_id"}:
                    raise ValueError("INVALID_FIELDS")
                return self._json(self.state.evidence_manifests.create(**body),201)
            if path == "/api/frank-cost-rebuild":
                if set(body) != {"input_manifest_id", "idempotency_key"}:
                    raise ValueError("INVALID_FIELDS")
                return self._json(self.state.wallet_cost.create(**body), 201)
            if path == "/api/frank-intelligence-refresh":
                if "idempotency_key" not in body or set(body) - {"idempotency_key", "input_manifest_id"}:
                    raise ValueError("INVALID_FIELDS")
                key = body["idempotency_key"]
                return self._json(self.state.risk_runs.create(
                    **body, load_inputs=lambda manifest_id: self.state.risk_input(manifest_id, key)), 201)
            if path == "/api/frank-quote":
                return self._json(self.state.frank_quote.create(body))
            if path == "/api/frank-notification-archive":
                required = {"notification_id", "channel", "archived", "expected_revision", "idempotency_key"}
                if not required <= set(body) <= required | {"reason"}:
                    raise ValueError("INVALID_FIELDS")
                return self._json(self.state.notification_audit.archive(**body))
            if path=="/api/frank-balance-refresh/resume":
                if set(body)!={"refresh_id","idempotency_key"}:raise ValueError("INVALID_FIELDS")
                if not isinstance(body["idempotency_key"],str) or not 1<=len(body["idempotency_key"])<=256 or any(ord(c)<32 for c in body["idempotency_key"]):raise ValueError("INVALID_IDEMPOTENCY_KEY")
                job=self.state.research.resume(body["refresh_id"],idempotency_key=body["idempotency_key"])
            else:
                kind="balance" if path=="/api/frank-balance-refresh" else "market"
                allowed={"idempotency_key"} if kind=="balance" else {"idempotency_key","scope","mint"}
                if set(body)-allowed or "idempotency_key" not in body:raise ValueError("INVALID_FIELDS")
                if kind=="market":
                    if body.get("scope") not in {"observed","positions","signals","mint"}:raise ValueError("INVALID_SCOPE")
                    if body["scope"]=="mint":
                        if not isinstance(body.get("mint"),str) or not SOLANA_PUBKEY_RE.fullmatch(body["mint"]):raise ValueError("INVALID_MINT")
                    elif "mint" in body:raise ValueError("INVALID_FIELDS")
                job=self.state.research.submit(kind,body)
            return self._json(job,202)
        except (ManifestError, CostStoreError, RiskRunError, QuoteError, NotificationAuditError) as exc:
            return self._json({"error":exc.code},exc.http_status)
        except (ValueError,TypeError,UnicodeError,RecursionError) as exc:
            reason=str(exc)
            safe={"INVALID_REQUEST_SIZE","DUPLICATE_JSON_FIELD","NONFINITE_JSON","INVALID_JSON_OBJECT","INVALID_FIELDS","INVALID_SCOPE","INVALID_MINT","INVALID_IDEMPOTENCY_KEY","INVALID_JOB_ID","JOB_NOT_FOUND","IDEMPOTENCY_CONFLICT","SOURCE_BINDING_CHANGED"}
            return self._json({"error":reason if reason in safe else "INVALID_RESEARCH_REQUEST"},409 if reason in {"IDEMPOTENCY_CONFLICT","SOURCE_BINDING_CHANGED"} else 404 if reason=="JOB_NOT_FOUND" else 400)
        except (OSError,sqlite3.Error):
            return self._json({"error":"LOCAL_RESEARCH_UNAVAILABLE"},503)

    def _d2_same_origin_read(self):
        # Browser same-origin fetch uses a custom header. A cross-origin page
        # cannot set it without a preflight, which this server never enables.
        # Also reject cross-origin Sec-Fetch-Site and Origin when present.
        if self.headers.get("X-Frank-D2-Read") != "1":
            return False
        if self.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
            return False
        origin = self.headers.get("Origin")
        return not origin or origin == "http://" + (self.headers.get("Host") or "")

    def _notification_audit_get(self):
        if not self._research_origin():
            return self._json({"error": "SAME_ORIGIN_READ_REQUIRED"}, 403)
        try:
            query = parse_qs(urlparse(self.path).query, keep_blank_values=True, max_num_fields=4)
            if set(query) - {"notification_id", "channel", "limit", "cursor"} or any(len(v) != 1 for v in query.values()):
                raise ValueError
            params = {key: values[0] for key, values in query.items()}
            limit = params.pop("limit", "100")
            if not re.fullmatch(r"[0-9]{1,4}", limit):
                raise ValueError
            return self._json(self.state.notification_audit.page(**params, limit=int(limit)))
        except NotificationAuditError as exc:
            return self._json({"error": exc.code}, exc.http_status)
        except (ValueError, TypeError, UnicodeError, RecursionError):
            return self._json({"error": "INVALID_NOTIFICATION_QUERY"}, 400)

    def _json(self, payload, status=200, *, recover_holders=False):
        data = json.dumps(payload, ensure_ascii=False, default=str).encode()
        self.send_response(status)
        if recover_holders:self.send_header("X-Frank-Recover-Holders", "1")
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _file(self, path: Path):
        if not path.is_file():
            self.send_error(404)
            return
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        if path == self.static_root / "index.html":
            self.send_header("Content-Security-Policy", TOKEN_AVATAR_IMAGE_POLICY)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self._allowed_host():
            return self.send_error(421, "loopback Host required")
        path = urlparse(self.path).path
        if path.startswith("/api/") and _foreign_browser_request(getattr(self, "headers", {})):
            return self._json({"error": "SAME_ORIGIN_READ_REQUIRED"}, 403)
        if path in {"/api/frank-buys", "/api/frank-buy-timeline"}:
            if not self._research_origin():
                return self._json({"error": "SAME_ORIGIN_READ_REQUIRED"}, 403)
            try:
                timeline = path == "/api/frank-buy-timeline"
                query = parse_qs(urlparse(self.path).query, keep_blank_values=True, max_num_fields=4)
                allowed = {"mint", "cursor", "scope"} if timeline else {"days", "mint", "cursor", "scope"}
                if set(query) - allowed or any(len(value) != 1 for value in query.values()):
                    raise ValueError("INVALID_BUY_QUERY")
                query = {key: values[0] for key, values in query.items()}
                if "scope" in query and query["scope"] != "pending":
                    raise ValueError("INVALID_BUY_QUERY")
                if timeline:
                    if "mint" not in query:
                        raise ValueError("INVALID_BUY_QUERY")
                    result = self.state.frank_buys(days="all", timeline=True, **query)
                    return self._json({**result, "mint": query["mint"]})
                refresh_usd = self.headers.get("X-Frank-USD-Refresh") == "1"
                return self._json(self.state.frank_buys(refresh_usd=refresh_usd, **query))
            except ValueError as exc:
                if str(exc) in {"INVALID_BUY_QUERY", "INVALID_OR_STALE_CURSOR"}:
                    return self._json({"error": str(exc)}, 400)
                return self._json({"error": "LOCAL_BUY_SOURCE_UNAVAILABLE"}, 503)
            except (OSError, RecursionError, sqlite3.Error):
                return self._json({"error": "LOCAL_BUY_SOURCE_UNAVAILABLE"}, 503)
        if path in {"/api/frank-watch-metadata", "/api/frank-watch-metadata-events"}:
            return self._watch_get(path)
        if path in {"/api/frank-evidence-manifests", "/api/frank-evidence-activity"}:
            return self._manifest_get(path)
        if path in {"/api/frank-cost-basis", "/api/frank-cost-rebuild"}:
            return self._wallet_cost_get(path)
        if path == "/api/frank-coverage":
            return self._history_coverage_get()
        if path == "/api/runtime":
            return self._json(self.state.runtime())
        if path == "/api/control-health":
            return self._json(self.state.mission_control_health())
        if path == "/api/candidates":
            return self._json(self.state.candidates())
        if path == "/api/follow-opportunities":
            if urlparse(self.path).query:
                return self._json({"error": "UNSUPPORTED_F01_QUERY"}, 400)
            return self._json(self.state.follow_opportunities())
        if path in {"/api/frank-balance-refresh","/api/frank-market-refresh","/api/frank-positions","/api/frank-market-observations"}:
            return self._research_get(path)
        if path == "/api/frank-intelligence":
            if urlparse(self.path).query:
                return self._json({"error": "UNSUPPORTED_INTELLIGENCE_QUERY"}, 400)
            return self._json(self.state.frank_intelligence())
        if path in {"/api/frank-intelligence-refresh", "/api/frank-intelligence-updates"}:
            return self._risk_get(path)
        if path == "/api/frank-activity-watch":
            if urlparse(self.path).query:
                return self._json({"error": "UNSUPPORTED_ACTIVITY_QUERY"}, 400)
            return self._json(self.state.frank_activity_watch())
        if path == "/api/frank-observed-watchlist":
            if urlparse(self.path).query:
                if urlparse(self.path).query != "personal=1":
                    return self._json({"error":"INVALID_METADATA_QUERY"},400)
                if not self._research_origin():
                    return self._json({"error":"SAME_ORIGIN_READ_REQUIRED"},403)
                try:
                    return self._json(self.state.frank_personal_watchlist())
                except WatchMetadataError as exc:
                    return self._json({"error":exc.code},exc.http_status)
            return self._json(self.state.frank_observed_watchlist())
        if path == "/api/frank-notification-audit":
            return self._notification_audit_get()
        if path == "/api/frank-d2-at-slot":
            if not self._d2_same_origin_read():
                return self._json({"error": "D2_SAME_ORIGIN_READ_REQUIRED"}, 403)
            raw_query = urlparse(self.path).query
            try:
                params = parse_qs(raw_query, keep_blank_values=True, max_num_fields=2)
                if len(params) > 1 or any(len(items) != 1 for items in params.values()):
                    raise D2IngressError("INVALID_D2_QUERY")
                if not params:
                    result = self.state.frank_d2_at_slot(page=0)
                elif set(params) == {"mint"}:
                    result = self.state.frank_d2_at_slot(mint=params["mint"][0])
                elif set(params) == {"page"}:
                    value = params["page"][0]
                    if not value.isascii() or not value.isdecimal() or len(value) > 3:
                        raise D2IngressError("INVALID_D2_PAGE")
                    result = self.state.frank_d2_at_slot(page=int(value))
                else:
                    raise D2IngressError("INVALID_D2_QUERY")
            except (ValueError, D2IngressError):
                return self._json({"error": "INVALID_D2_QUERY"}, 400)
            return self._json(result)
        if path == "/api/frank-signed-activity":
            try:
                values = parse_qs(urlparse(self.path).query, keep_blank_values=True, max_num_fields=6)
            except ValueError:
                return self._json({"error": "INVALID_ACTIVITY_RANGE"}, 400)
            if set(values) - {"days", "limit", "cursor", "kind", "mint", "signature"} or any(len(v) != 1 for v in values.values()):
                return self._json({"error": "INVALID_ACTIVITY_RANGE"}, 400)
            days = values.get("days", ["1"])[0]
            if days not in ("1", "7", "30", "all"):
                return self._json({"error": "INVALID_ACTIVITY_RANGE"}, 400)
            days = "all" if days == "all" else int(days)
            if not set(values) - {"days"}:
                return self._json(self.state.frank_signed_activity(days))
            limit = values.get("limit", ["100"])[0]
            kind = values.get("kind", ["ALL"])[0]
            mint = values.get("mint", [None])[0]
            cursor = values.get("cursor", [None])[0]
            signature = values.get("signature", [None])[0]
            if (not limit.isascii() or not limit.isdecimal() or len(limit) > 4
                    or not 1 <= int(limit) <= 1000 or kind not in ACTIVITY_KINDS
                    or (mint is not None and not SOLANA_PUBKEY_RE.fullmatch(mint))
                    or (signature is not None and not re.fullmatch(r"[1-9A-HJ-NP-Za-km-z]{64,100}", signature))
                    or (cursor is not None and not 1 <= len(cursor) <= 4096)):
                return self._json({"error": "INVALID_ACTIVITY_QUERY"}, 400)
            signature_filter = {"signature": signature} if signature is not None else {}
            result = self.state.frank_signed_activity(days, page_size=int(limit), cursor=cursor,
                                                      kind=kind, mint=mint, **signature_filter)
            reason = result.get("reason")
            status = 409 if reason == "ACTIVITY_CURSOR_SOURCE_CHANGED" else 400 if reason in CURSOR_ERRORS else 200
            return self._json(result, status)
        if path == "/api/trades":
            return self._json(self.state.recent_trades())
        if path == "/api/coverage":
            return self._json(self.state.activity_coverage())
        if path == "/api/review-activity":
            return self._json(self.state.review_activity())
        if path == "/api/decisions":
            return self._json(self.state.decisions())
        if path == "/api/cluster-analysis":
            try:
                query = parse_qs(urlparse(self.path).query, keep_blank_values=True, max_num_fields=1)
                job_id = (query.get("job_id") or [""])[0]
                if not ClusterJobManager._valid_job_id(job_id):
                    raise ValueError("INVALID_CA_JOB_ID")
            except ValueError:
                return self._json({"error": "INVALID_CA_JOB_ID"}, 400)
            job = self.state.cluster_jobs.get(job_id)
            return self._json(job if job is not None else {"error":"CLUSTER_JOB_NOT_FOUND"}, 200 if job is not None else 404)
        if path == "/api/cluster-market-trades":
            if not self._research_origin():
                return self._json({"error":"SAME_ORIGIN_READ_REQUIRED"},403)
            required = {"job_id","mint","pool"}
            optional = {"refresh"}
            try:
                qs=parse_qs(urlparse(self.path).query,keep_blank_values=True,max_num_fields=len(required|optional))
                if not required<=set(qs)<=required|optional or any(len(v)!=1 for v in qs.values()):
                    raise ValueError("INVALID_CA_MARKET_QUERY")
                result=self.state.cluster_jobs.market_trades(**{k:v[0] for k,v in qs.items()})
            except ValueError:
                return self._json({"error":"INVALID_CA_MARKET_QUERY"},400)
            return self._json(result if result is not None else {"error":"CA_REPORT_POOL_NOT_FOUND"},200 if result is not None else 404)
        if path == "/api/cluster-narrative-supplement":
            try:
                query = parse_qs(urlparse(self.path).query, keep_blank_values=True, max_num_fields=2)
                if set(query) != {"mint", "job_id"} or any(len(value) != 1 for value in query.values()):
                    raise ValueError('INVALID_SUPPLEMENT_QUERY')
                result = self.state.cluster_jobs.narrative_supplement(query['mint'][0], query['job_id'][0])
            except ValueError:
                return self._json({"error": "INVALID_NARRATIVE_SUPPLEMENT_QUERY"}, 400)
            return self._json(result if result is not None else {"error": "CA_REPORT_NOT_FOUND"}, 200 if result is not None else 404)
        if path == "/api/cluster-token-avatar":
            if not self._research_origin():
                return self._json({"error": "SAME_ORIGIN_READ_REQUIRED"}, 403)
            try:
                query = parse_qs(urlparse(self.path).query, keep_blank_values=True, max_num_fields=2)
                if set(query) != {"mint", "job_id"} or any(len(values) != 1 for values in query.values()):
                    raise ValueError("INVALID_TOKEN_AVATAR_QUERY")
                result = self.state.cluster_jobs.token_avatar(query["mint"][0], query["job_id"][0])
            except ValueError:
                return self._json({"error": "INVALID_TOKEN_AVATAR_QUERY"}, 400)
            return self._json(result if result is not None else {"error": "CA_REPORT_NOT_FOUND"}, 200 if result is not None else 404)
        if path == "/api/cluster-full":
            if not self._research_origin():
                return self._json({"error": "SAME_ORIGIN_READ_REQUIRED"}, 403)
            from .ca_full import lookup
            try:
                return self._json(lookup(self.state.cluster_jobs, urlparse(self.path).query))
            except (ValueError, OSError):
                return self._json({"error": "CA_JOB_NOT_RESUMABLE"}, 400)
        if path == "/api/cluster-history":
            if not self._research_origin():
                return self._json({"error": "SAME_ORIGIN_READ_REQUIRED"}, 403)
            if urlparse(self.path).query:
                return self._json({"error": "INVALID_CLUSTER_REPORT_QUERY"}, 400)
            jobs = self.state.cluster_jobs
            try:
                listing = jobs.history.read(jobs)
            except (ValueError, OSError):
                return self._json({"error": "CA_HISTORY_UNAVAILABLE"}, 503)
            return self._json(listing)
        if path == "/api/cluster-latest":
            try:
                query = parse_qs(urlparse(self.path).query, keep_blank_values=True, max_num_fields=2)
                if set(query) - {"mint", "job_id"} or any(len(v) != 1 for v in query.values()):
                    raise ValueError("INVALID_REPORT_QUERY")
                mint = (query.get("mint") or [""])[0]
                job_id = (query.get("job_id") or [None])[0]
                jobs = self.state.cluster_jobs
                if job_id and self.headers.get("X-Frank-Report-Digest") == "1":
                    saved = jobs._saved_job_report_with_digest(job_id)
                    report = None
                    if saved and saved[0]["mint"] == jobs.validate_mint(mint):
                        from .ca_holder_retry import recovery_plan
                        report = {**saved[0], "saved_report_sha256": saved[1]}
                        if recovery_plan(jobs, report):return self._json(saved_report_permissions(report), recover_holders=True)
                else:
                    report = jobs.latest(mint, job_id=job_id)
            except ValueError:
                return self._json({"error":"INVALID_CLUSTER_REPORT_QUERY"},400)
            return self._json(saved_report_permissions(report) if report is not None else {"error":"CLUSTER_REPORT_NOT_FOUND"}, 200 if report is not None else 404)
        if path in {"/", "/index.html"}:
            return self._file(self.static_root / "index.html")
        if path.startswith("/static/"):
            candidate = (self.static_root / path.removeprefix("/static/")).resolve()
            if self.static_root.resolve() not in candidate.parents:
                return self.send_error(403)
            return self._file(candidate)
        self.send_error(404)


    def do_POST(self):
        if not self._allowed_host():
            return self.send_error(421, "loopback Host required")
        if not _origin_is_loopback(self.headers.get("Origin")) or _foreign_browser_request(self.headers):
            return self._json({"error":"CROSS_ORIGIN_POST_FORBIDDEN"},403)
        if not _content_type_is_json(self.headers.get("Content-Type")):
            return self._json({"error":"APPLICATION_JSON_REQUIRED"},415)
        path = urlparse(self.path).path
        if path in {"/api/frank-balance-refresh", "/api/frank-balance-refresh/resume", "/api/frank-market-refresh",
                    "/api/frank-evidence-manifests", "/api/frank-cost-rebuild",
                    "/api/frank-intelligence-refresh", "/api/frank-quote", "/api/frank-notification-archive"}:
            if urlparse(self.path).query:
                return self._json({"error":"INVALID_QUERY"},400)
            return self._research_post(path)
        if path != "/api/cluster-analysis":
            return self.send_error(404)
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            return self._json({"error":"INVALID_CONTENT_LENGTH"},400)
        if length <= 0 or length > 32768:
            return self._json({"error":"INVALID_REQUEST_SIZE"},400)
        try:
            body = _decode_json_object(self.rfile.read(length))
        except ValueError:
            return self._json({"error":"INVALID_JSON_REQUEST"},400)
        try:
            if "resume_job_id" in body:
                if set(body) - {"mint", "resume_job_id"}:
                    raise ValueError("INVALID_CLUSTER_REQUEST")
                job = self.state.cluster_jobs.resume(body["resume_job_id"], body.get("mint", ""))
            else:
                scoped = {key: body[key] for key in ("scope", "owner", "base_job_id",
                          "base_report_sha256", "full_job_id", "opening_pool") if key in body}
                if any(body.get(k) is None for k in ("base_report_sha256", "full_job_id", "opening_pool") if k in body):
                    raise ValueError("INVALID_CA_BASE_SCOPE")
                job = self.state.cluster_jobs.submit(body.get("mint",""), body.get("preset","standard"), **scoped)
        except ValueError as exc:
            # Never reflect arbitrary RPC details or internal paths.
            public = {"INVALID_SOLANA_CA", "INVALID_CA_JOB_ID", "CA_JOB_ALREADY_DONE",
                      "CA_JOB_NOT_RESUMABLE", "CA_BASE_REPORT_CHANGED", "INVALID_CLUSTER_PRESET", "INVALID_CA_QUERY_SCOPE",
                      "INVALID_CA_BASE_SCOPE", "INVALID_CA_WALLET_BASE", "INVALID_CA_OVERVIEW_BASE",
                      "CA_WALLET_NOT_IN_BASE_REPORT", "UNEXPECTED_CA_WALLET_QUERY_FIELDS"}
            error = str(exc) if str(exc) in public else "INVALID_CLUSTER_REQUEST"
            return self._json({"error":error},400)
        return self._json(job,202)


class DashboardHTTPServer(ThreadingHTTPServer):
    # Concurrent panel reads can overflow the stdlib's five pending accepts.
    request_queue_size = 64


class IPv6ThreadingHTTPServer(DashboardHTTPServer):
    address_family = socket.AF_INET6


def serve(production_root: Path, control_root: Path, host: str = "127.0.0.1", port: int = 8765,
          *, usd_mode="cache", historical_categories=False):
    from contextlib import ExitStack
    if usd_mode not in {"cache", "on-demand", "automatic"}:
        raise ValueError("INVALID_USD_MODE")
    if host not in {"127.0.0.1", "localhost", "::1"} or not _host_is_loopback(host, port):
        raise ValueError("MISSION_CONTROL_LOCALHOST_ONLY")
    from .frank_usd_source import FrankUSDSource
    from .frank_usd_worker import FrankUSDWorker

    automatic = usd_mode == "automatic"
    source = FrankUSDSource(control_root, enable_supplements=automatic, verify_supplements=True)
    state = DashboardState(production_root, control_root, usd_source=source, allow_usd_refresh=usd_mode != "cache")
    server_cls = IPv6ThreadingHTTPServer if ":" in host else DashboardHTTPServer
    with server_cls((host, port), Handler) as httpd, ExitStack() as workers:
        Handler.state = state
        from .frank_public_markets import PublicCoverage
        if automatic:
            if source is not None:
                source.public_automatic = True
                workers.enter_context(PublicCoverage(state.frank_buys, control_root))
            workers.enter_context(FrankUSDWorker(state.frank_buys))
        if historical_categories:
            from .frank_category_history import FrankCategoryHistory
            workers.enter_context(PublicCoverage(state.frank_buys, control_root, categories=True))
            workers.enter_context(FrankCategoryHistory(state.frank_buys, state.frank.database, state.control_root))
        httpd.serve_forever()
