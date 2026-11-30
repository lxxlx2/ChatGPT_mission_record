"""Verify CA resume and cache identity across an Alchemy credential change."""
from concurrent.futures import Future
import hashlib
import io
import json

import pytest

from mission_agent.meme.cluster import RpcCache
from mission_agent.meme.job_checkpoint import CheckpointRPC, JobCheckpoint
from mission_agent.mission_control import server


MINT = "So11111111111111111111111111111111111111112"
ALCHEMY = "https://solana-mainnet.g.alchemy.com/v2/"
OLD = ALCHEMY + "fixture-old-key"
NEW = ALCHEMY + "fixture-new_key"


def manager_for(path, endpoint, monkeypatch):
    monkeypatch.setenv("SOLANA_RPC_URLS", endpoint)
    monkeypatch.setenv("SOLANA_RPC_PUBLIC_FALLBACK", "0")
    return server.ClusterJobManager(path)


def test_same_alchemy_source_resumes_exact_job_and_only_requests_unread_suffix(tmp_path, monkeypatch):
    wire = []

    def transport(request, **_):
        method = json.loads(request.data)["method"]
        wire.append((request.full_url, method))
        return io.BytesIO(json.dumps({"result": {"method": method}}).encode())

    class FixtureRPC(server.SolanaReadOnlyRPC):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs, open_url=transport, min_interval=0)

    class FixtureAnalyzer:
        def __init__(self, mint, rpc, **_):
            self.mint = mint
            self.rpc = rpc

        def analyze(self):
            for method in ("getTokenSupply", "getTokenLargestAccounts"):
                assert self.rpc.call(method, [self.mint]) == {"method": method}
            return {"schema_version": 2, "source": "SOLANA_FINALIZED_JSON_RPC", "mint": self.mint,
                    "observed_at": 1, "coverage": {}, "holders": [], "metrics": {},
                    "assessment": {}, "token_profile": {}, "limitations": []}

    class HoldingExecutor:
        def submit(self, *_):
            return Future()

        def shutdown(self):
            pass

    monkeypatch.setattr(server, "SolanaReadOnlyRPC", FixtureRPC)
    monkeypatch.setattr(server, "WalletClusterAnalyzer", FixtureAnalyzer)
    first = manager_for(tmp_path, OLD, monkeypatch)
    first.executor.shutdown()
    first.executor = HoldingExecutor()
    try:
        job_id = first.submit(MINT, scope="full")["job_id"]
        checkpoint = JobCheckpoint(first.checkpoint_root, job_id)
        try:
            checkpoint.begin(first._checkpoint_binding("standard", {"query_scope": "full"}))
            rpc = FixtureRPC(OLD, fallback_endpoints=[], **checkpoint.transport_budget())
            CheckpointRPC(checkpoint, rpc).call("getTokenSupply", [MINT])
        finally:
            checkpoint.close()
    finally:
        first.shutdown()

    second = manager_for(tmp_path, NEW, monkeypatch)
    try:
        paused = second.get(job_id)
        assert paused["status"] == "PAUSED" and paused["resume_available"]
        assert second.resume(job_id, MINT)["job_id"] == job_id
        second.jobs[job_id]["future"].result(timeout=10)
        assert second.get(job_id)["status"] == "DONE"
        report = second.latest(MINT, job_id=job_id)
        assert report["ca_job_id"] == job_id
        assert report["collection_checkpoint"]["replayed_logical_reads"] == 1
        assert wire == [(OLD, "getTokenSupply"), (NEW, "getTokenLargestAccounts")]
    finally:
        second.shutdown()


def test_alchemy_cache_is_shared_across_rotation_with_original_expiry(tmp_path, monkeypatch):
    first = manager_for(tmp_path, OLD, monkeypatch)
    second = manager_for(tmp_path, NEW, monkeypatch)
    try:
        assert first.rpc_endpoint == OLD and second.rpc_endpoint == NEW
        assert first.cache_path == second.cache_path
        cache = RpcCache(first.cache_path)
        try:
            cache.put("getTokenSupply", [MINT], {"amount": 42}, ttl=3, now=1)
        finally:
            cache.close()
        cache = RpcCache(second.cache_path)
        try:
            assert cache.get("getTokenSupply", [MINT], now=2) == {"amount": 42}
            assert cache.get("getTokenSupply", [MINT], now=5) is None
        finally:
            cache.close()
    finally:
        first.shutdown()
        second.shutdown()


@pytest.mark.parametrize("endpoint", [
    "https://solana-devnet.g.alchemy.com/v2/fixture-key",
    "https://api.mainnet-beta.solana.com",
    "http://solana-mainnet.g.alchemy.com/v2/fixture-key",
    "https://solana-mainnet.g.alchemy.com.evil.invalid/v2/fixture-key",
    "https://solana-mainnet.g.alchemy.com:443/v2/fixture-key",
    "https://someone@solana-mainnet.g.alchemy.com/v2/fixture-key",
    ALCHEMY.rstrip("/"),
    ALCHEMY,
    OLD + "/extra",
    OLD + "?profile=different",
    OLD + "#fragment",
    ALCHEMY + "encoded%2Fpath",
])
def test_other_endpoint_shapes_keep_distinct_checkpoints_and_legacy_cache_names(tmp_path, monkeypatch, endpoint):
    first = manager_for(tmp_path, OLD, monkeypatch)
    other = manager_for(tmp_path, endpoint, monkeypatch)
    try:
        assert first._checkpoint_binding("standard") != other._checkpoint_binding("standard")
        assert first.cache_path != other.cache_path
        expected_id = hashlib.sha256(endpoint.encode()).hexdigest()
        assert other.cache_path.name == f"wallet-cluster-primary-{expected_id}.sqlite"
    finally:
        first.shutdown()
        other.shutdown()
