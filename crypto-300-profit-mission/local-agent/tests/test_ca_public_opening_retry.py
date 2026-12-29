"""No live calls. Exercise the batch, transport, SQLite log and replay together."""
import io
import json
import urllib.error

import pytest

from mission_agent.meme.cluster import CA_BLOCK_SIGNATURE_OPTIONS, RPCError, SolanaReadOnlyRPC
from mission_agent.meme.job_checkpoint import CheckpointError, CheckpointRPC, JobCheckpoint
from mission_agent.meme.launch_flow import TX_OPTIONS, TX_TTL
from mission_agent.meme.public_pool_reads import OFFICIAL, enable
from test_ca_unlimited_free_jobs import JOB, UNLIMITED

PRIMARY = "https://solana-mainnet.g.alchemy.com/v2/fixture"
CURSOR = ["pool", {"commitment": "finalized", "before": "anchor", "limit": 1000}]
TX = ["trade", TX_OPTIONS]
BLOCK = [130, CA_BLOCK_SIGNATURE_OPTIONS]
ROW = {"signature": "trade", "slot": 130, "err": None}
TX_RESULT = {"transaction": {"signatures": ["trade"]}, "slot": 130}


def start(root, primary, public, scope="opening"):
    if not (root / (JOB + ".sqlite")).exists():
        job = dict(job_id=JOB, mint="mint", preset="standard", created_at=99., query_scope=scope)
        JobCheckpoint.create(root, job, "binding", UNLIMITED, clock=lambda: 100.)
    cp = JobCheckpoint(root, JOB, clock=lambda: 100.)
    cp.begin("binding", UNLIMITED)
    rpc = SolanaReadOnlyRPC(PRIMARY, fallback_endpoints=[], open_url=primary,
                            min_interval=0, sleep=lambda delay: None)
    client = enable(CheckpointRPC(cp, rpc), [PRIMARY, OFFICIAL])
    secondary = client.public_pool_rpc.rpc
    secondary.open_url, secondary.min_interval, secondary.sleep = public, 0, rpc.sleep
    return cp, client


def denied(*args, **kwargs):
    pytest.fail("unexpected wire")


def limited(req, timeout):
    raise urllib.error.HTTPError(req.full_url, 429, "limit", {}, io.BytesIO())


def reply(value):
    return io.BytesIO(json.dumps(value).encode())


@pytest.mark.parametrize("method,params,ttl,result", [
    ("getSignaturesForAddress", CURSOR, 300, [ROW]),
    ("getSignaturesForAddress", CURSOR, 300, []),
    ("getSignaturesForAddress", ["pool", {"commitment": "finalized", "limit": 1000, "minContextSlot": 150}], 300, [ROW]),
    ("getTransaction", TX, TX_TTL, TX_RESULT),
    ("getBlock", BLOCK, TX_TTL, {"signatures": ["trade"]}),
])
def test_throttled_opening_replays_both_sources_without_repeating_wire(tmp_path, method, params, ttl, result):
    def public(req, timeout):
        assert req.full_url == OFFICIAL
        body = json.loads(req.data)
        assert body["method"] == method and body["params"] == params
        return reply({"result": result})

    cp, rpc = start(tmp_path, limited, public)
    assert rpc.call(method, params, ttl=ttl) == result
    assert [entry["request"]["channel"] for entry in cp.entries] == ["rpc", "secondary_rpc"]
    assert cp.meta["secondary_rpc"]["wire_used"] == 1
    cp.finish("ERROR")
    cp.close()
    cp, rpc = start(tmp_path, denied, denied)
    assert rpc.call(method, params, ttl=ttl) == result
    assert cp.replayed == 2 and rpc.public_pool_rpc.calls == 1
    rpc.assert_can_publish()
    cp.close()


@pytest.mark.parametrize("bad", [None, "limit", [{"signature": "anchor", "err": None, "slot": 9}]])
def test_failed_pair_retries_only_missing_page_preserving_two_error_receipts(tmp_path, bad):
    prefix = ["pool", {"commitment": "finalized", "minContextSlot": 210, "limit": 1000}]
    prior = [{"signature": "anchor", "slot": 200, "err": None}]

    def primary(req, timeout):
        if json.loads(req.data)["params"] == prefix:
            return reply({"result": prior})
        return reply({"error": {"code": -32429}})

    def public(req, timeout):
        return limited(req, timeout) if bad == "limit" else reply({"result": bad})

    cp, rpc = start(tmp_path, primary, public)
    assert rpc.call("getSignaturesForAddress", prefix, ttl=300) == prior
    with pytest.raises(CheckpointError, match="SOURCE_INTERRUPTED"):
        rpc.call("getSignaturesForAddress", CURSOR, ttl=300)
    with pytest.raises(CheckpointError, match="SOURCE_INTERRUPTED"):
        rpc.assert_can_publish()
    cp.finish("ERROR")
    cp.close()

    def recovered(req, timeout):
        assert json.loads(req.data)["params"] == CURSOR
        return reply({"result": [ROW]})

    cp, rpc = start(tmp_path, recovered, denied)
    assert cp.meta["retry_request"]["args"] == [CURSOR]
    assert cp.db.execute("SELECT count(*) FROM source_errors").fetchone() == (2,)
    assert rpc.call("getSignaturesForAddress", prefix, ttl=300) == prior
    assert rpc.call("getSignaturesForAddress", CURSOR, ttl=300) == [ROW]
    assert cp.replayed == 1 and len(cp.entries) == 2
    rpc.assert_can_publish()
    cp.close()


def test_batch_missing_entry_uses_secondary_without_replacing_prefetched_trade(tmp_path):
    prefetched = {"transaction": {"signatures": ["other"]}, "slot": 130}

    def primary(req, timeout):
        body = json.loads(req.data)
        if isinstance(body, list):
            return reply([dict(id=1, jsonrpc="2.0", error={"code": 429}),
                          dict(id=2, jsonrpc="2.0", result=prefetched)])
        assert body["params"] == TX
        return limited(req, timeout)

    cp, rpc = start(tmp_path, primary, lambda *a, **k: reply({"result": TX_RESULT}))
    rpc.prefetch_transactions(["trade", "other"], ttl=TX_TTL)
    assert rpc.call("getTransaction", TX, ttl=TX_TTL) == TX_RESULT
    assert rpc.call("getTransaction", ["other", TX_OPTIONS], ttl=TX_TTL) == prefetched
    assert rpc.public_pool_rpc.calls == 1
    assert rpc.transaction_batch_stats["http_batch_attempts"] == 1
    rpc.assert_can_publish()
    cp.close()


@pytest.mark.parametrize("scope", ["full", "wallet", "holders", "overview"])
def test_other_scopes_do_not_use_secondary_for_wallet_history(tmp_path, scope):
    cp, rpc = start(tmp_path, limited, denied, scope)
    with pytest.raises(CheckpointError, match="SOURCE_INTERRUPTED"):
        rpc.call("getTransaction", TX, ttl=TX_TTL)
    assert rpc.public_pool_rpc.calls == 0
    cp.close()


def test_old_optional_block_error_does_not_interpose_a_new_request(tmp_path):
    cp, rpc = start(tmp_path, limited, denied)
    del rpc.public_pool_rpc
    with pytest.raises(RPCError, match="HTTP_429"):
        rpc.call("getBlock", BLOCK, ttl=TX_TTL)
    rpc.rpc.open_url = lambda *a, **k: reply({"result": TX_RESULT})
    assert rpc.call("getTransaction", TX, ttl=TX_TTL) == TX_RESULT
    cp.finish("ERROR")
    cp.close()

    cp, rpc = start(tmp_path, denied, denied)
    with pytest.raises(RPCError, match="HTTP_429"):
        rpc.call("getBlock", BLOCK, ttl=TX_TTL)
    assert rpc.call("getTransaction", TX, ttl=TX_TTL) == TX_RESULT
    rpc.assert_can_publish()
    cp.close()
