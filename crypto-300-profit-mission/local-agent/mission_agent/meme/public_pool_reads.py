"""A separate finalized public RPC channel for narrowly bound CA reads.

Never merge holder pages across providers. A public scan starts at the first
account and has its own mint, slot, wire counters and checkpoint records.
"""
import base64
import os
from urllib.parse import urlsplit

from .holder_ranks import TOKEN_2022_PROGRAM, valid_enumeration_query

OFFICIAL = "https://api.mainnet-beta.solana.com"


def enable(rpc, endpoints):
    from .job_checkpoint import CheckpointRPC, CheckpointSecondaryRPC
    from .cluster import SolanaReadOnlyRPC

    if not isinstance(rpc, CheckpointRPC) or not rpc.checkpoint.unmetered:
        return rpc
    primary = rpc.rpc
    enabled = OFFICIAL in endpoints or os.environ.get("SOLANA_CA_PUBLIC_POOL_FALLBACK") == "1"
    if (enabled and urlsplit(primary.endpoints[0]).hostname == "solana-mainnet.g.alchemy.com"
            and primary.supports_indexed_holder_snapshot):
        public = SolanaReadOnlyRPC(OFFICIAL, fallback_endpoints=[], shared_pacing=primary.shared_pacing)
        rpc.public_pool_rpc = CheckpointSecondaryRPC(rpc.checkpoint, public)
        primary.public_pool_reads = True
    return rpc


def _mint_at(result, program, slot):
    try:
        if type(result["context"]["slot"]) is not int or result["context"]["slot"] != slot:
            return None
        account, = result["value"]
        data, encoding = account["data"]
        if account["owner"] != program or account["executable"] is not False or encoding != "base64":
            return None
        raw = base64.b64decode(data, validate=True)
        if (len(raw) < 82 or raw[45] != 1 or account.get("space", len(raw)) != len(raw)
                or int.from_bytes(raw[:4], "little") not in (0, 1)
                or int.from_bytes(raw[46:50], "little") not in (0, 1)
                or (len(raw) != 82 and (program != TOKEN_2022_PROGRAM or len(raw) <= 165 or raw[165] != 1))):
            return None
        return int.from_bytes(raw[36:44], "little"), raw[44]
    except (ValueError, KeyError, TypeError):
        return None


def public_scan(rpc, params):
    from .cluster import RPCError, RPCJobBudgetExceeded
    from .pool_discovery import valid_pool_discovery_query
    from .opening_pools import valid_query
    from .job_checkpoint import CheckpointError

    public = getattr(rpc, "public_pool_rpc", None)
    next_read = rpc._next_request()
    if not public or (next_read and next_read["channel"] != "secondary_rpc"):
        return None
    if not valid_enumeration_query(params):
        if not (valid_pool_discovery_query(params) or valid_query(params)):
            return None
        return public.call("getProgramAccounts", params)
    program, cfg = params
    mint = cfg["filters"][-1]["memcmp"]["bytes"]
    if mint != rpc.checkpoint.meta["mint"]:
        return None
    opts = {"encoding": "base64", "commitment": "finalized"}
    if "minContextSlot" in cfg:
        opts["minContextSlot"] = cfg["minContextSlot"]
    try:
        header = public.call("getMultipleAccounts", [[mint], opts])
    except RPCJobBudgetExceeded:
        raise
    except RPCError:
        header = None
    try:
        result = public.call("getProgramAccounts", params)
    except RPCJobBudgetExceeded:
        raise
    except RPCError:
        rpc.checkpoint.fault = "CA_CHECKPOINT_SOURCE_INTERRUPTED"
        raise CheckpointError(rpc.checkpoint.fault)
    if not isinstance(result, dict) or "pageKey" in result:
        raise ValueError("PUBLIC_HOLDER_SOURCE_INVALID")
    slot = (result.get("context") or {}).get("slot")
    evidence = _mint_at(header, program, slot)
    rpc.public_holder_read = (mint, program, slot, evidence)
    return result


OPENING_READS = {"getSignaturesForAddress", "getTransaction", "getBlock"}


def paired_opening_failure(checkpoint, request):
    """A failed secondary has to match the preceding throttled read exactly."""
    if (checkpoint.meta.get("query_scope") != "opening" or not checkpoint.entries
            or request["channel"] != "secondary_rpc" or request["operation"] not in OPENING_READS):
        return False
    prior = checkpoint.entries[-1]
    return (prior["request"] == {**request, "channel": "rpc"} and prior["outcome"] == "ERROR"
            and prior["response"]["code"] in {"HTTP_429", "RPC_RATE_LIMITED"})


def opening_retry(rpc, method, params, ttl):
    """Preserve the cursor, signature or slot. Never substitute a new window."""
    from .cluster import RPCError, RPCJobBudgetExceeded
    from .job_checkpoint import CheckpointError
    from .launch_flow import _signature_page, OpeningEvidenceError

    public = getattr(rpc, "public_pool_rpc", None)
    if (public is None or rpc.checkpoint.meta.get("query_scope") != "opening"
            or method not in OPENING_READS or not isinstance(params, list) or len(params) != 2
            or not isinstance(params[1], dict) or params[1].get("commitment") != "finalized"):
        return None
    # An older checkpoint may have continued without trying another source.
    expected = {"channel": "secondary_rpc", "operation": method, "args": [params], "kwargs": {"ttl": ttl}}
    if rpc._next_request() not in (None, expected):
        return None

    def validate(result):
        # Mark unavailable responses as retryable before committing the read.
        # Full cross-page and transaction checks still run in launch_flow.
        if method == "getSignaturesForAddress":
            try:
                _signature_page(result, set(), params[1].get("before"), None)
            except OpeningEvidenceError as exc:
                raise RPCError("RPC_ENVELOPE_INVALID") from exc
            return
        if not isinstance(result, dict):
            raise RPCError("RPC_ENVELOPE_INVALID")
        source = result if method == "getBlock" else result.get("transaction")
        signatures = source.get("signatures") if isinstance(source, dict) else None
        if (not isinstance(signatures, list) or not signatures
                or (method == "getTransaction" and signatures[0] != params[0])):
            raise RPCError("RPC_ENVELOPE_INVALID")

    try:
        return public.call(method, params, ttl=ttl, validate=validate)
    except RPCJobBudgetExceeded:
        raise
    except (RPCError, OSError) as exc:
        rpc.checkpoint.fault = "CA_CHECKPOINT_SOURCE_INTERRUPTED"
        raise CheckpointError(rpc.checkpoint.fault) from exc
