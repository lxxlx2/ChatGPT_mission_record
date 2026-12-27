"""Full CA work is tied to the selected parent, never just to the token."""
import hashlib
import json
from unittest.mock import patch

import pytest

from mission_agent.meme.cluster import RPCError
from mission_agent.mission_control import server
from test_frank_report_selection import MINT, finish, opening_flow, save


@pytest.fixture
def service(tmp_path, monkeypatch):
    """Use real persistence and publication, with a manually driven worker."""
    monkeypatch.delenv("MISSION_EVIDENCE_EXPORT_ENABLED", raising=False)
    managers, queued = [], []

    def start(key="offline"):
        monkeypatch.setenv("SOLANA_RPC_URLS", "https://solana-mainnet.g.alchemy.com/v2/" + key)
        jobs = server.ClusterJobManager(tmp_path)
        monkeypatch.setattr(jobs, "_queue_job_locked", lambda job: queued.append(job["job_id"]))
        managers.append(jobs)
        return jobs

    yield start, queued
    for jobs in managers:
        jobs.shutdown()


def full(jobs, base, **kwargs):
    return jobs.submit(MINT, scope="full", base_job_id=base[0], **kwargs)


def test_double_click_done_and_restart_read_one_immutable_report(service):
    start, queued = service
    jobs = start()
    base = save(jobs, "1"*32, "overview", 100)
    job = full(jobs, base)
    key = job["job_id"]
    assert full(jobs, base)["job_id"] == key
    original = finish(jobs, job, 130, launch_flow=opening_flow(True))
    assert original["analysis_completeness"]["status"] == "INCOMPLETE_EVIDENCE"
    # Neither evidence limits nor a later look at the same original warrant
    # another collection. The current marker and original bytes are required.
    for manager in (jobs, start("rotated")):
        found = full(manager, base)
        assert (found["status"], found["job_id"]) == ("DONE", key)
        assert found["base_report_sha256"] == base[1]
        assert manager.latest(MINT, key) == original
    assert queued == [key]
    assert {p.stem for p in jobs.checkpoint_root.glob("*.sqlite")} == {key}


def test_resume_replays_committed_page_then_retries_only_the_missing_cursor(service, monkeypatch):
    start, queued = service
    jobs = start()
    base = save(jobs, "2"*32, "overview", 200)
    job = full(jobs, base)
    key = job["job_id"]
    calls = []

    def read(self, method, params, *, ttl=0):
        assert method == "getSignaturesForAddress"
        cursor = params[1].get("before")
        calls.append(cursor)
        if cursor is None:
            return [{"signature": "last-committed"}]
        if calls.count(cursor) == 1:
            raise RPCError("HTTP_429")
        return []

    monkeypatch.setattr(server.SolanaReadOnlyRPC, "call", read)
    with patch.object(server, "WalletClusterAnalyzer") as analyzer:
        def pages():
            rpc = analyzer.call_args.kwargs["rpc"]
            first = rpc.call("getSignaturesForAddress", [MINT, {"limit": 1}])
            assert rpc.call("getSignaturesForAddress", [MINT, {"before": first[0]["signature"]}]) == []
            return dict(schema_version=2, source="SOLANA_FINALIZED_JSON_RPC", mint=MINT,
                        observed_at=210, coverage={}, holders=[], metrics={}, assessment={},
                        token_profile={}, limitations=[], launch_flow=opening_flow(True))

        analyzer.return_value.analyze.side_effect = pages
        jobs._run(key)
        assert jobs.get(key)["status"] == "PAUSED"
        restarted = start("rotated")
        assert restarted.get(key)["resume_available"]
        assert calls == [None, "last-committed"]
        resumed = full(restarted, base)
        assert (resumed["status"], resumed["job_id"]) == ("QUEUED", key)
        assert full(restarted, base)["job_id"] == key
        restarted._run(key)
    assert restarted.get(key)["status"] == "DONE"
    checkpoint = restarted.latest(MINT, key)["collection_checkpoint"]
    assert (checkpoint["resume_count"], checkpoint["replayed_logical_reads"]) == (1, 1)
    assert calls == [None, "last-committed", "last-committed"]
    assert full(restarted, base)["status"] == "DONE"
    assert queued == [key, key]


def test_same_root_different_direct_parents_and_presets_are_independent(service):
    start, queued = service
    jobs = start()
    base = save(jobs, "3"*32, "overview", 300)
    holders = save(jobs, "4"*32, "holders", 301, base)
    opening = save(jobs, "5"*32, "opening", 302, holders, launch_flow=opening_flow(True))
    inputs = [(base, "standard"), (holders, "standard"), (opening, "standard"), (base, "quick")]
    keys = []
    for n, (parent, preset) in enumerate(inputs):
        job = full(jobs, parent, preset=preset)
        assert job["status"] == "QUEUED"
        keys.append(job["job_id"])
        finish(jobs, job, 310 + n, launch_flow=opening_flow(True))
    assert len(set(keys)) == len(inputs)
    restarted = start()
    for (parent, preset), key in zip(inputs, keys):
        found = full(restarted, parent, preset=preset)
        assert (found["status"], found["job_id"]) == ("DONE", key)
        assert (found["base_job_id"], found["base_report_sha256"]) == parent
    assert queued == keys


def test_late_older_root_keeps_its_own_result_without_republishing(service):
    start, queued = service
    jobs = start()
    a = save(jobs, "6"*32, "overview", 400)
    old = full(jobs, a)
    b = save(jobs, "7"*32, "overview", 401)
    new = full(jobs, b)
    current = finish(jobs, new, 410, launch_flow=opening_flow(True))
    prior = finish(jobs, old, 420, launch_flow=opening_flow(True))
    restarted = start()
    for base, original in ((a, prior), (b, current)):
        found = full(restarted, base)
        assert (found["status"], found["job_id"]) == ("DONE", original["ca_job_id"])
        assert restarted.latest(MINT, found["job_id"]) == original
        assert restarted.latest(MINT) == current
    assert queued == [old["job_id"], new["job_id"]]


@pytest.mark.parametrize("has_prior", [True, False])
def test_prior_opening_is_selected_when_submitted_not_when_the_worker_finishes(service, has_prior):
    start, _ = service
    jobs = start()
    base = save(jobs, "8"*32, "overview", 500)
    if has_prior:
        first = save(jobs, "9"*32, "opening", 501, base, launch_flow=opening_flow(True))
    job = full(jobs, base)
    later = opening_flow(True)
    later["summary"]["snipers"]["count"] = 11
    save(jobs, "a"*32, "opening", 504, base, launch_flow=later)
    report = finish(jobs, job, 507, launch_flow=opening_flow(False))
    if has_prior:
        snapshot = report["overview_opening"]
        assert (snapshot["ca_job_id"], snapshot["observed_at"]) == (first[0], 501)
        assert snapshot["launch_flow"]["summary"]["snipers"]["count"] == 7
    else:
        assert not report.get("overview_opening")


@pytest.mark.parametrize("damage", ["digest", "missing_marker", "scope"])
def test_damaged_full_is_neither_returned_nor_silently_recollected(service, damage):
    start, queued = service
    jobs = start()
    base = save(jobs, "b"*32, "overview", 600)
    job = full(jobs, base)
    key = job["job_id"]
    finish(jobs, job, 610, launch_flow=opening_flow(True))
    path = jobs.report_root / "_jobs" / (key + ".json")
    marker = path.with_suffix(".done.json")
    if damage == "digest":
        path.write_bytes(path.read_bytes() + b" ")
    elif damage == "missing_marker":
        marker.unlink()
    else:
        # A valid digest alone cannot turn a wallet snapshot into full work.
        report = json.loads(path.read_bytes())
        report["coverage"]["scope"] = "SINGLE_WALLET_ON_BOUND_CA"
        path.write_text(json.dumps(report))
        meta = json.loads(marker.read_bytes())
        meta["report_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        marker.write_text(json.dumps(meta))
    for manager in (jobs, start()):
        with pytest.raises(ValueError, match="CA_JOB_NOT_RESUMABLE"):
            full(manager, base)
    assert queued == [key]


def test_replaced_parent_bytes_block_both_stale_click_and_implicit_restart(service):
    start, queued = service
    jobs = start()
    base = save(jobs, "c"*32, "overview", 700)
    job = full(jobs, base)
    finish(jobs, job, 710, launch_flow=opening_flow(True))
    save(jobs, base[0], "overview", 720)
    restarted = start()
    with pytest.raises(ValueError, match="CA_BASE_REPORT_CHANGED"):
        full(restarted, base, base_report_sha256=base[1])
    with pytest.raises(ValueError, match="CA_JOB_NOT_RESUMABLE"):
        full(restarted, base)
    assert queued == [job["job_id"]]


def test_unbound_manual_job_still_starts_a_new_observation(service):
    start, queued = service
    jobs = start()
    previous = jobs.submit(MINT)
    finish(jobs, previous, 800)
    next_job = jobs.submit(MINT)
    assert next_job["status"] == "QUEUED" and next_job["job_id"] != previous["job_id"]
    assert queued == [previous["job_id"], next_job["job_id"]]


def test_lookup_http_is_read_only_and_binds_parent_and_paused_id(service):
    from http.client import HTTPConnection
    from threading import Thread
    from types import SimpleNamespace

    start, queued = service
    jobs = start()
    parent = save(jobs, "d"*32, "overview", 910)
    peer = save(jobs, "e"*32, "overview", 920)

    class Local(server.Handler):
        state = SimpleNamespace(cluster_jobs=jobs)

    with server.DashboardHTTPServer(("127.0.0.1", 0), Local) as api:
        thread = Thread(target=api.serve_forever, daemon=True)
        thread.start()
        url = f"/api/cluster-full?mint={MINT}&base_job_id={parent[0]}"
        read = {"X-Frank-Research-Read": "1"}

        def call(path=url, headers=read, body=None):
            conn = HTTPConnection(*api.server_address, timeout=5)
            try:
                if body is None:
                    conn.request("GET", path, headers=headers)
                else:
                    conn.request("POST", "/api/cluster-analysis", json.dumps(body), {
                        "Origin": f"http://127.0.0.1:{api.server_port}", "Content-Type": "application/json"})
                response = conn.getresponse()
                return response.status, json.loads(response.read())
            finally:
                conn.close()

        try:
            assert call(headers={})[0] == 403
            assert call(headers={**read, "Origin": "http://localhost:9123"})[0] == 403
            assert call(url+"&base_job_id="+peer[0])[0] == 400
            assert call() == (200, {"job": None, "base_report_sha256": parent[1]})
            assert queued == []
            exact = f"/api/cluster-latest?mint={MINT}&job_id={parent[0]}"
            assert call(exact, {"X-Frank-Report-Digest": "1"})[1]["saved_report_sha256"] == parent[1]
            assert call(exact)[1] == server.saved_report_permissions(jobs.latest(MINT, parent[0]))
            request = dict(mint=MINT, scope="full", preset="standard",
                           base_job_id=parent[0], base_report_sha256=parent[1])
            assert call(body=dict(request, base_report_sha256=peer[1]))[0] == 400
            assert call(body=dict(request, full_job_id=peer[0]))[0] == 400
            status, submitted = call(body=request)
            key = submitted["job_id"]
            assert status == 202 and call()[1]["job"]["job_id"] == key
            jobs.jobs.clear()
            before = {p:p.read_bytes() for p in jobs.report_root.rglob("*") if p.is_file()}
            paused = call()[1]["job"]
            assert paused["status"] == "PAUSED" and paused["resume_available"] and paused["job_id"] == key
            assert not jobs.jobs and queued == [key]
            assert before == {p:p.read_bytes() for p in jobs.report_root.rglob("*") if p.is_file()}
            assert call(body=dict(request, full_job_id=peer[0]))[0] == 400
            assert call(body=dict(request, full_job_id=key))[1]["job_id"] == key
            finish(jobs, submitted, 1000)
            assert call()[1]["job"]["status"] == "DONE"
            assert call(body=request)[1]["job_id"] == key
            assert queued == [key, key]
        finally:
            api.shutdown()
            thread.join()


def test_legacy_checkpoint_discovery_uses_original_order_and_tolerates_changed_live_config(service):
    start, queued = service
    jobs = start()
    base = save(jobs, "3"*32, "overview", 1100)
    job = full(jobs, base)
    key = job["job_id"]
    result = finish(jobs, job, 1200)
    # Older builds saved the link only in the journal, without a lookup index.
    (jobs.checkpoint_root / f"full-{base[0]}-standard.txt").unlink()
    fresh = start()
    fresh.market_client = None
    assert full(fresh, base)["job_id"] == key
    assert fresh.latest(MINT, key) == result
    assert queued == [key]


def test_same_parent_concurrent_submissions_share_one_journal(service):
    from concurrent.futures import ThreadPoolExecutor
    start, queued = service
    jobs = start()
    base = save(jobs, "4"*32, "overview", 1300)
    with ThreadPoolExecutor(max_workers=8) as pool:
        ids = list(pool.map(lambda _: full(jobs, base)["job_id"], range(16)))
    assert queued == [ids[0]] and ids == [ids[0]] * 16


def test_archived_completed_report_outlives_journal_but_lost_pending_task_is_not_restarted(service):
    start, queued = service
    jobs = start()
    parent = save(jobs, "7"*32, "overview", 1500)
    completed = full(jobs, parent)
    original = finish(jobs, completed, 1600)
    other = save(jobs, "8"*32, "overview", 1700)
    pending = full(jobs, other)
    for item in (pending, completed):
        (jobs.checkpoint_root / (item["job_id"] + ".sqlite")).unlink()
    restored = start()
    assert full(restored, parent)["job_id"] == original["ca_job_id"]
    with pytest.raises(ValueError, match="CA_JOB_NOT_RESUMABLE"):
        full(restored, other)
    assert queued == [completed["job_id"], pending["job_id"]]


def test_checkpoint_index_may_not_redirect_between_two_snapshots(service):
    start, queued = service
    jobs = start()
    base = save(jobs, "9"*32, "overview", 1400)
    first = full(jobs, base)
    other = save(jobs, "a"*32, "overview", 1401)
    second = full(jobs, other)
    pointer = jobs.checkpoint_root / f"full-{other[0]}-standard.txt"
    pointer.write_text(first["job_id"])
    with pytest.raises(ValueError, match="CA_JOB_NOT_RESUMABLE"):
        full(start(), other)
    assert queued == [first["job_id"], second["job_id"]]
