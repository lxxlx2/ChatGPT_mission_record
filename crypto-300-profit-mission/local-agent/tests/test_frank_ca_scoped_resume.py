"""Resume scoped CA work from private journals using only fixture transports."""
from contextlib import closing
import io
import json
from urllib.error import HTTPError

import pytest

from mission_agent.meme.holder_ranks import b58decode32
from mission_agent.meme.job_checkpoint import JobCheckpoint
from mission_agent.mission_control import server
from test_frank_ca_launch_flow import CURVE, DEV, LAUNCH, MINT as FIXTURE_MINT, transaction
from test_frank_ca_rpc_rotation import MINT, NEW, OLD, manager_for
from test_frank_report_selection import save
from test_meme_holder_ranks import P, binary_account, key, profile


def offline_rpc(monkeypatch, read):
    class OfflineRPC(server.SolanaReadOnlyRPC):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs, open_url=read, min_interval=0, sleep=lambda _: None)

    monkeypatch.setattr(server, "SolanaReadOnlyRPC", OfflineRPC)
    monkeypatch.delenv("MISSION_EVIDENCE_EXPORT_ENABLED", raising=False)


def response(result):
    return io.BytesIO(json.dumps({"result": result}).encode())


def opening_base(jobs):
    overview = save(jobs, "1"*32, "overview", 10)
    return save(jobs, "2"*32, "holders", 20, overview,
                coverage={"snapshot_observed_at": 10}, supply_raw="1000",
                launch_identity={"pump": {**LAUNCH["pump"], "slot": 105}},
                holder_rankings={"status": "COMPLETE_SNAPSHOT", "snapshot_slot": 105,
                                 "owners": [{"owner": key(300), "raw": "50"}]})


@pytest.mark.parametrize("interrupted", ["cursor", "transaction", "limited", "unavailable", "timeout"])
def test_opening_resume_same_parent_and_original_window_after_key_change(tmp_path, monkeypatch, interrupted):
    wire = []
    txs = {"create": transaction("create", 100, "create", DEV),
           "buy": transaction("buy", 101, "buy", key(300), 100)}
    txs = json.loads(json.dumps(txs).replace(FIXTURE_MINT, MINT))

    def transport(request, **_):
        body = json.loads(request.data)
        method, params = body["method"], body["params"]
        if method == "getSignaturesForAddress":
            assert params[0] == CURVE
            cursor = params[1].get("before")
            wire.append((request.full_url, method, cursor))
            if not cursor:
                assert params[1]["minContextSlot"] == 105
                return response([{"signature": "buy", "slot": 101, "err": None},
                                 {"signature": "create", "slot": 100, "err": None}])
            assert cursor == "create"
            if request.full_url == OLD and interrupted == "cursor":
                return io.BytesIO(b'{"error":{"code":-32000}}')
            return response([])
        assert method == "getTransaction"
        wire.append((request.full_url, method, params[0]))
        if request.full_url == OLD and params[0] == "buy":
            if interrupted == "timeout":
                raise TimeoutError()
            code = {"limited": 429, "unavailable": 503}.get(interrupted, 401)
            raise HTTPError(request.full_url, code, "fixture", {}, None)
        return response(txs[params[0]])

    offline_rpc(monkeypatch, transport)
    first = manager_for(tmp_path, OLD, monkeypatch)
    try:
        parent, parent_sha = opening_base(first)
        job = first.submit(MINT, scope="opening", base_job_id=parent)
        job_id = job["job_id"]
        first.jobs[job_id]["future"].result(timeout=10)
        paused = first.get(job_id)
        assert paused["status"] == "PAUSED" and paused["resume_available"]
        assert first.latest(MINT, job_id) is None
        with closing(JobCheckpoint(first.checkpoint_root, job_id, readonly=True)) as cp:
            start = cp.meta["started_at"]
            assert cp.entries[-1]["outcome"] == "ERROR"
            assert OLD not in str(cp.meta) + str(cp.entries[-1])
        # A second failure cannot consume the original cursor or mark it DONE.
        first.resume(job_id, MINT)
        first.jobs[job_id]["future"].result(timeout=10)
        assert first.get(job_id)["status"] == "PAUSED"
        with closing(JobCheckpoint(first.checkpoint_root, job_id, readonly=True)) as cp:
            assert cp.db.execute("SELECT COUNT(*) FROM source_errors").fetchone()[0] == 2
            assert cp.entries[-1]["outcome"] == "ERROR"
        original = first.report_root / "_jobs" / ("1"*32 + ".json")
        raw = original.read_bytes()
        original.write_bytes(b"{}")
        assert not first.get(job_id)["resume_available"]
        original.write_bytes(raw)
        assert first.get(job_id)["resume_available"]
        save(first, "3"*32, "overview", 30)
    finally:
        first.shutdown()

    second = manager_for(tmp_path, NEW, monkeypatch)
    try:
        assert second.get(job_id)["base_report_sha256"] == parent_sha
        with pytest.raises(ValueError, match="NOT_RESUMABLE"):
            second.resume(job_id, key(500))
        resumed = second.resume(job_id, MINT)
        assert resumed["job_id"] == job_id and resumed["query_scope"] == "opening"
        second.jobs[job_id]["future"].result(timeout=10)
        report = second.latest(MINT, job_id)
        assert report["base_job_id"] == parent and report["base_report_sha256"] == parent_sha
        assert report["coverage"]["snapshot_observed_at"] == 10
        assert report["observed_at"] == start
        assert report["holder_rankings"]["snapshot_slot"] == 105
        flow = report["launch_flow"]
        assert flow["status"] == flow["sniper_window"]["status"] == "OK"
        assert flow["signature_count"] == 2
        assert [(r["first_signature"], r["bought_raw"], r["current_raw"]) for r in flow["buyers"]] == [
            ("buy", "100", "50")]
        prefix = 1 if interrupted == "cursor" else 3
        checkpoint = report["collection_checkpoint"]
        assert checkpoint["replayed_logical_reads"] == prefix
        attempts = 6 if interrupted in ("limited", "unavailable", "timeout") else 1
        assert checkpoint["reserved_wire_attempts"] == 4 + 2 * attempts and checkpoint["resume_count"] == 2
        sequence = [("getSignaturesForAddress", None), ("getSignaturesForAddress", "create"),
                    ("getTransaction", "create"), ("getTransaction", "buy")]
        assert wire == ([(OLD, *call) for call in sequence[:prefix]]
                        + [(OLD, *sequence[prefix])] * (2 * attempts)
                        + [(NEW, *call) for call in sequence[prefix:]])
    finally:
        second.shutdown()


def test_fallback_holders_resume_exact_cursor_and_preserve_slot_and_owner_totals(tmp_path, monkeypatch):
    wire = []

    def transport(request, **_):
        body = json.loads(request.data)
        method, params = body["method"], body["params"]
        if method == "getTokenHoldersAtSlot":
            wire.append((request.full_url, method, None))
            return io.BytesIO(b'{"error":{"code":-32601}}')
        if method == "getProgramAccounts":
            cursor = params[1].get("pageKey")
            wire.append((request.full_url, method, cursor))
            assert params[1]["minContextSlot"] == 100
            if cursor and request.full_url == OLD:
                raise HTTPError(request.full_url, 429, "fixture", {"Retry-After": "2"}, None)
            accounts = [(1, 301, 500)] if not cursor else [(2, 302, 400), (3, 301, 100)]
            rows = [binary_account(n, owner, amount, P, space=165, mint=b58decode32(MINT))
                    for n, owner, amount in accounts]
            return response({"context": {"slot": 100}, "value": rows, "pageKey": None if cursor else "next"})
        assert method == "getMultipleAccounts"
        return response({"context": {"slot": 100}, "value": [None] * len(params[0])})

    offline_rpc(monkeypatch, transport)
    first = manager_for(tmp_path, OLD, monkeypatch)
    try:
        overview, _ = save(first, "a"*32, "overview", 10, token_profile=profile(), supply_raw="1000",
                           coverage={"snapshot_slots": {"supply": 100}})
        job_id = first.submit(MINT, scope="holders", base_job_id=overview)["job_id"]
        first.jobs[job_id]["future"].result(timeout=10)
        assert first.get(job_id)["status"] == "PAUSED"
        assert first.latest(MINT, job_id) is None
    finally:
        first.shutdown()
    second = manager_for(tmp_path, NEW, monkeypatch)
    try:
        second.resume(job_id, MINT)
        second.jobs[job_id]["future"].result(timeout=10)
        report = second.latest(MINT, job_id)
        rank = report["holder_rankings"]
        assert rank["status"] == "COMPLETE_SNAPSHOT" and rank["snapshot_slot"] == 100
        assert [(row["owner"], row["raw"]) for row in rank["owners"]] == [(key(301), "600"), (key(302), "400")]
        assert report["collection_checkpoint"]["replayed_logical_reads"] == 2
        assert wire == [(OLD, "getTokenHoldersAtSlot", None), (OLD, "getProgramAccounts", None),
                        (OLD, "getProgramAccounts", "next"), (NEW, "getProgramAccounts", "next")]
    finally:
        second.shutdown()


@pytest.mark.parametrize("changed", ["1", "2"])
def test_opening_resume_requires_original_parent_and_ancestor_bytes(tmp_path, monkeypatch, changed):
    first = manager_for(tmp_path, OLD, monkeypatch)
    try:
        parent, _ = opening_base(first)
        monkeypatch.setattr(first, "_queue_job_locked", lambda _: None)
        job_id = first.submit(MINT, scope="opening", base_job_id=parent)["job_id"]
    finally:
        first.shutdown()
    second = manager_for(tmp_path, NEW, monkeypatch)
    try:
        monkeypatch.setattr(second, "_queue_job_locked", lambda _: pytest.fail("must not schedule"))
        assert second.get(job_id)["resume_available"]
        (second.report_root / "_jobs" / (changed*32 + ".json")).write_bytes(b"{}")
        paused = second.get(job_id)
        assert not paused["resume_available"]
        assert paused["resume_unavailable_reason"] == "CA_BASE_REPORT_CHANGED"
        with pytest.raises(ValueError, match="NOT_RESUMABLE"):
            second.resume(job_id, MINT)
    finally:
        second.shutdown()


def test_changed_parent_during_collection_cannot_commit_a_scoped_job(tmp_path, monkeypatch):
    def transport(request, **_):
        assert json.loads(request.data)["method"] == "getSignaturesForAddress"
        original.write_bytes(b"{}")
        return response([])

    offline_rpc(monkeypatch, transport)
    jobs = manager_for(tmp_path, OLD, monkeypatch)
    try:
        parent, _ = opening_base(jobs)
        original = jobs.report_root / "_jobs" / (parent + ".json")
        job_id = jobs.submit(MINT, scope="opening", base_job_id=parent)["job_id"]
        jobs.jobs[job_id]["future"].result(timeout=10)
        failed = jobs.get(job_id)
        assert failed["status"] == "ERROR" and not failed["resume_available"]
        assert failed["error"]["reason"] == "CA_BASE_REPORT_CHANGED"
        assert jobs.latest(MINT, job_id) is None
    finally:
        jobs.shutdown()


def test_error_cannot_be_observed_until_recovery_state_is_ready(tmp_path, monkeypatch):
    observed = []

    class FailingAnalyzer:
        def __init__(self, *args, **kwargs):
            pass

        def analyze(self):
            raise OSError("interrupted local worker")

    finish = JobCheckpoint.finish

    def read_while_finishing(checkpoint, status):
        if status == "ERROR":
            observed.append(jobs.get(checkpoint.meta["job_id"]))
        return finish(checkpoint, status)

    monkeypatch.setattr(JobCheckpoint, "finish", read_while_finishing)
    monkeypatch.setattr(server, "WalletClusterAnalyzer", FailingAnalyzer)
    jobs = manager_for(tmp_path, OLD, monkeypatch)
    try:
        job_id = jobs.submit(MINT, scope="overview")["job_id"]
        jobs.jobs[job_id]["future"].result(timeout=10)
        assert len(observed) == 1 and observed[0]["status"] == "RUNNING"
        assert jobs.get(job_id)["status"] == "ERROR"
        assert jobs.get(job_id)["resume_available"] is True
        with monkeypatch.context() as changed:
            changed.setattr(jobs, "_checkpoint_binding", lambda *a: "changed")
            assert jobs.get(job_id)["resume_available"] is False
            with pytest.raises(ValueError, match="NOT_RESUMABLE"):
                jobs.resume(job_id, MINT)
        assert jobs.get(job_id)["resume_available"] is True
    finally:
        jobs.shutdown()
