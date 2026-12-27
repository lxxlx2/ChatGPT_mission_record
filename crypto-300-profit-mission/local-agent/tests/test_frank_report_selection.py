"""Exercise real saved job markers, pointers and HTTP route dispatch offline."""
import hashlib
import json
from types import SimpleNamespace

import pytest

from mission_agent.mission_control.server import ClusterJobManager, Handler

MINT = "So11111111111111111111111111111111111111112"


def save(jobs, key, scope, observed, base=None, **fields):
    root = jobs.report_root / "_jobs"
    root.mkdir(exist_ok=True, parents=True)
    mint_dir = jobs.report_root / MINT
    mint_dir.mkdir(exist_ok=True)
    report = dict(schema_version=2, source="SOLANA_FINALIZED_JSON_RPC", ca_job_id=key,
                  query_scope=scope, mint=MINT, observed_at=observed, coverage={},
                  holders=[], metrics={}, assessment={}, token_profile={}, limitations=[])
    if base:
        report.update(base_job_id=base[0], base_report_sha256=base[1])
    report.update(fields)
    raw = json.dumps(report).encode()
    digest = hashlib.sha256(raw).hexdigest()
    (root / f"{key}.json").write_bytes(raw)
    (root / f"{key}.done.json").write_text(json.dumps(dict(
        version=1, status="DONE", ca_job_id=key, mint=MINT, report_sha256=digest)))
    if scope == "full":
        (mint_dir / "latest.json").write_bytes(raw)
    elif base:
        (mint_dir / f"{scope}-{base[0]}.txt").write_text(key)
    else:
        (mint_dir / "latest-overview-job.txt").write_text(key)
    assert jobs.latest(MINT, key) == report
    return key, digest


def test_new_overview_and_bound_children_survive_older_full_and_corrupt_pointers(tmp_path):
    jobs = ClusterJobManager(tmp_path)
    try:
        full = save(jobs, "a" * 32, "full", 90)
        overview = save(jobs, "b" * 32, "overview", 100)
        assert jobs.latest(MINT)["ca_job_id"] == overview[0]
        holders = save(jobs, "c" * 32, "holders", 101, overview)
        assert jobs.latest(MINT)["ca_job_id"] == holders[0]
        opening = save(jobs, "d" * 32, "opening", 102, holders)
        assert jobs.latest(MINT)["ca_job_id"] == opening[0]
        assert jobs.latest(MINT, full[0])["ca_job_id"] == full[0]
        assert jobs.latest(MINT, "e" * 32) is None
        save(jobs, "f" * 32, "full", 110)
        assert jobs.latest(MINT)["ca_job_id"] == "f" * 32
        (jobs.report_root / MINT / "latest.json").write_text("broken")
        assert jobs.latest(MINT)["ca_job_id"] == opening[0]
        (jobs.report_root / "_jobs" / (opening[0] + ".json")).write_text("{}")
        assert jobs.latest(MINT)["ca_job_id"] == holders[0]
    finally:
        jobs.shutdown()


def test_no_chart_handler_or_upstream_calls():
    handler = Handler.__new__(Handler)
    handler._allowed_host = handler._research_origin = lambda: True
    handler.state = SimpleNamespace(cluster_jobs=object())
    handler._json = lambda data, status=200: status
    errors = []
    handler.send_error = errors.append
    handler.path = "/api/cluster-market-series?period=1m"
    result = handler.do_GET()
    assert result == 404 or errors == [404]


def test_opening_reuse_requires_same_parent_and_verified_window(tmp_path):
    from unittest.mock import patch
    jobs = ClusterJobManager(tmp_path)
    try:
        base = save(jobs, "1"*32, "overview", 100)
        key = "2"*32
        # No wire source even if a cache miss enqueues a retry.
        with patch.object(jobs, "_queue_job_locked"):
            save(jobs, key, "opening", 105, base, launch_flow={
                "status": "OK", "sniper_window": {"status": "OK"}})
            found = jobs.submit(MINT, scope="opening", base_job_id=base[0])
            assert found["job_id"] == key and found["status"] == "DONE"
            assert not jobs.jobs
            other = save(jobs, "3"*32, "overview", 110)
            (jobs.report_root / MINT / f"opening-{other[0]}.txt").write_text(key)
            assert jobs.submit(MINT, scope="opening", base_job_id=other[0])["status"] == "QUEUED"
            save(jobs, key, "opening", 111, base, launch_flow={
                "status": "OK", "sniper_window": {"status": "PARTIAL"}})
            assert jobs.submit(MINT, scope="opening", base_job_id=base[0])["status"] == "QUEUED"
    finally:
        jobs.shutdown()


def test_ca_local_http_specific_errors_and_cross_site_no_submit(tmp_path):
    import http.client
    import threading
    from mission_agent.mission_control.server import DashboardHTTPServer
    jobs = ClusterJobManager(tmp_path)
    class Local(Handler):
        state = SimpleNamespace(cluster_jobs=jobs)
    srv = DashboardHTTPServer(("127.0.0.1", 0), Local)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    def call(path, body=None, **headers):
        conn = http.client.HTTPConnection(*srv.server_address, timeout=5)
        try:
            conn.request("POST" if body else "GET", "/api/"+path, json.dumps(body) if body else None,
                         {"Content-Type": "application/json", **headers})
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read())
        finally:
            conn.close()
    try:
        for fields, reason in [
            ({"resume_job_id": "bad"}, "INVALID_CA_JOB_ID"),
            ({"resume_job_id": "a"*32}, "CA_JOB_NOT_RESUMABLE"),
            ({"scope": "opening", "base_job_id": "b"*32}, "INVALID_CA_OVERVIEW_BASE"),
            ({"scope": "wallet"}, "INVALID_CA_WALLET_BASE"),
            ({"scope": "other"}, "INVALID_CA_QUERY_SCOPE"),
            ({"preset": "other"}, "INVALID_CLUSTER_PRESET"),
        ]:
            assert call("cluster-analysis", {"mint": MINT, **fields}) == (400, {"error": reason})
        url = "cluster-latest?mint="+MINT
        assert call(url)[0] == 404
        assert call(url, Origin="http://%s:%s"%srv.server_address)[0] == 404
        for headers in ({"Origin": "http://localhost:9999"}, {"Sec-Fetch-Site": "cross-site"}):
            assert call(url, **headers)[0] == 403
            assert call("cluster-analysis", {"mint": "bad"}, **headers)[0] == 403
        assert not jobs.jobs
    finally:
        srv.shutdown()
        thread.join()
        srv.server_close()
        jobs.shutdown()


# Exercise real pointer publication and worker recovery without starting a queue
# or making any source reads. Only the analyzer's external data is synthetic.
@pytest.fixture
def jobs(tmp_path, monkeypatch):
    monkeypatch.delenv("MISSION_EVIDENCE_EXPORT_ENABLED", raising=False)
    manager = ClusterJobManager(tmp_path)
    monkeypatch.setattr(manager, "_queue_job_locked", lambda job: None)
    try:
        yield manager
    finally:
        manager.shutdown()


def opening_flow(complete):
    return {"version": 2, "status": "OK" if complete else "PARTIAL",
            "summary": {"first_buyers": {"count": 12}, **({"snipers": {"count": 7}} if complete else {})},
            "sniper_window": {"status": "OK" if complete else "PARTIAL"}}


def finish(jobs, job, observed, **fields):
    from unittest.mock import patch
    from mission_agent.mission_control import server
    report = dict(schema_version=2, source="SOLANA_FINALIZED_JSON_RPC", mint=MINT,
                  observed_at=observed, coverage={}, holders=[], metrics={},
                  assessment={}, token_profile={}, limitations=[], **fields)
    with patch.object(server, "WalletClusterAnalyzer") as analyzer:
        analyzer.return_value.analyze.return_value = report
        jobs._run(job["job_id"])
    assert jobs.get(job["job_id"])["status"] == "DONE"
    return jobs.latest(MINT, job["job_id"])


@pytest.mark.parametrize("direct_complete,nested_complete,direct_time,nested_time,winner", [
    (False, True, 111, 103, "nested"),
    (True, False, 103, 111, "direct"),
    (True, True, 103, 111, "nested"),
    (True, True, 111, 103, "direct"),
    (True, True, 111, 111, "nested"),
])
def test_best_opening_compares_both_paths_before_full_save(
        jobs, direct_complete, nested_complete, direct_time, nested_time, winner):
    overview = save(jobs, "1" * 32, "overview", 100)
    holders = save(jobs, "2" * 32, "holders", 101, overview, coverage={"snapshot_observed_at": 100})
    direct = save(jobs, "3" * 32, "opening", direct_time, overview, launch_flow=opening_flow(direct_complete))
    nested = save(jobs, "4" * 32, "opening", nested_time, holders, launch_flow=opening_flow(nested_complete),
                  coverage={"snapshot_observed_at": 100})
    expected = nested if winner == "nested" else direct
    assert jobs.latest(MINT)["ca_job_id"] == expected[0]
    full = finish(jobs, jobs.submit(MINT, scope="full", base_job_id=overview[0]), 120,
                  launch_flow=opening_flow(False))
    prior = full["overview_opening"]
    assert prior["ca_job_id"] == expected[0]
    assert prior["launch_flow"]["summary"]["snipers"]["count"] == 7
    assert prior["base_report_sha256"] == (holders if winner == "nested" else overview)[1]
    if winner == "nested":
        assert prior["ancestor_overview_id"] == overview[0]
        assert prior["ancestor_overview_sha256"] == overview[1]
    assert jobs.latest(MINT, direct[0])["base_job_id"] == overview[0]
    assert jobs.latest(MINT, nested[0])["base_job_id"] == holders[0]


@pytest.mark.parametrize("defect", ["snapshot_time", "snapshot_slot", "scope", "wrong_parent_digest", "wrong_pointer"])
def test_mismatched_opening_never_selected_or_reused(jobs, defect):
    slots = {"largest_accounts": 1000}
    base = save(jobs, "1" * 32, "overview", 100, coverage={"snapshot_slots": slots})
    coverage = {"scope": "CA_OPENING_ONLY", "snapshot_observed_at": 100, "snapshot_slots": slots}
    if defect == "snapshot_time":
        coverage["snapshot_observed_at"] = 101
    if defect == "snapshot_slot":
        coverage["snapshot_slots"] = {"largest_accounts": 1001}
    if defect == "scope":
        coverage["scope"] = "CA_HOLDERS_ONLY"
    target = (base[0], "0" * 64) if defect == "wrong_parent_digest" else base
    child = save(jobs, "2" * 32, "opening", 101, target, coverage=coverage, launch_flow=opening_flow(True))
    if defect == "wrong_pointer":
        (jobs.report_root / MINT / f"opening-{base[0]}.txt").write_text("3" * 32)
    assert jobs.latest(MINT)["ca_job_id"] == base[0]
    retry = jobs.submit(MINT, scope="opening", base_job_id=base[0])
    assert retry["status"] == "QUEUED" and retry["job_id"] != child[0]


def test_full_from_previous_root_cannot_cover_new_overview_or_its_children(jobs):
    old = save(jobs, "1" * 32, "overview", 100)
    holders = save(jobs, "2" * 32, "holders", 120, old)
    opening = save(jobs, "3" * 32, "opening", 140, holders, launch_flow=opening_flow(True))
    new = save(jobs, "4" * 32, "overview", 110)
    full = save(jobs, "5" * 32, "full", 150, opening)
    assert jobs.latest(MINT)["ca_job_id"] == new[0]
    new_child = save(jobs, "6" * 32, "opening", 112, new, launch_flow=opening_flow(False))
    assert jobs.latest(MINT)["ca_job_id"] == new_child[0]
    assert jobs.latest(MINT, full[0])["base_job_id"] == opening[0]


def test_unlinked_holder_cannot_be_reused_as_parent_after_ancestor_changes(jobs):
    old = save(jobs, "1" * 32, "overview", 100)
    holders = save(jobs, "2" * 32, "holders", 105, old)
    save(jobs, "3" * 32, "opening", 115, holders, launch_flow=opening_flow(True))
    save(jobs, "1" * 32, "overview", 101)
    with pytest.raises(ValueError, match="INVALID_CA_OVERVIEW_BASE"):
        jobs.submit(MINT, scope="opening", base_job_id=holders[0])


@pytest.mark.parametrize("older_scope,newer_scope", [
    ("overview", "overview"), ("full", "full"), ("overview", "full"), ("full", "overview"),
])
def test_late_completion_order_uses_original_job_after_restart(jobs, tmp_path, older_scope, newer_scope):
    old = jobs.submit(MINT, scope=older_scope)
    pending = jobs.jobs.pop(old["job_id"])
    new = jobs.submit(MINT, scope=newer_scope)
    finish(jobs, new, 100)
    jobs.jobs[old["job_id"]] = pending
    finish(jobs, old, 120)
    restart = ClusterJobManager(tmp_path)
    try:
        assert restart.latest(MINT)["ca_job_id"] == new["job_id"]
        assert restart.latest(MINT, old["job_id"])["observed_at"] == 120
    finally:
        restart.shutdown()


def test_slow_partial_retry_does_not_displace_verified_window(jobs):
    root = save(jobs, "1" * 32, "overview", 100)
    args = dict(scope="opening", base_job_id=root[0])
    old = jobs.submit(MINT, **args)
    pending = jobs.jobs.pop(old["job_id"])
    new = jobs.submit(MINT, **args)
    finish(jobs, new, 110, launch_flow=opening_flow(True))
    jobs.jobs[old["job_id"]] = pending
    finish(jobs, old, 115, launch_flow=opening_flow(False))
    assert jobs.latest(MINT)["ca_job_id"] == new["job_id"]
    assert jobs.submit(MINT, **args)["job_id"] == new["job_id"]
    assert jobs.latest(MINT, old["job_id"])["launch_flow"]["status"] == "PARTIAL"


def test_equal_time_standalone_full_is_preferred_and_legacy_source_epoch_controls_order(jobs):
    save(jobs, "1" * 32, "overview", 120)
    old = save(jobs, "2" * 32, "full", 120)
    assert jobs.latest(MINT)["ca_job_id"] == old[0]
    save(jobs, "3" * 32, "full", 130, collection_checkpoint={"source_epoch_started_at": 99})
    assert jobs.latest(MINT)["ca_job_id"] == "1" * 32


def test_partial_full_does_not_hide_subsequently_verified_same_root_opening(jobs):
    root = save(jobs, "1" * 32, "overview", 100)
    full = save(jobs, "2" * 32, "full", 115, root, launch_flow=opening_flow(False))
    child = save(jobs, "3" * 32, "opening", 120, root, launch_flow=opening_flow(True))
    assert jobs.latest(MINT)["ca_job_id"] == child[0]
    assert jobs.latest(MINT, full[0])["launch_flow"]["status"] == "PARTIAL"
    retry = jobs.submit(MINT, scope="full", base_job_id=root[0])
    assert retry["status"] == "QUEUED"
    assert jobs.submit(MINT, scope="full", base_job_id=root[0])["job_id"] == retry["job_id"]


def test_holder_derived_opening_must_keep_the_verified_holder_slot(jobs):
    root = save(jobs, "1" * 32, "overview", 100)
    holders = save(jobs, "2" * 32, "holders", 105, root, holder_rankings={"snapshot_slot": 707})
    save(jobs, "3" * 32, "opening", 120, holders, launch_flow=opening_flow(True),
         holder_rankings={"snapshot_slot": 708})
    assert jobs.latest(MINT)["ca_job_id"] == holders[0]
    assert jobs.submit(MINT, scope="opening", base_job_id=holders[0])["status"] == "QUEUED"


def test_wallet_registry_cannot_restore_damaged_or_superseded_exact_result(jobs):
    owner = "A" * 44
    root = save(jobs, "1" * 32, "overview", 100, holders=[{"owner": owner}])
    args = dict(scope="wallet", base_job_id=root[0], owner=owner)
    old = jobs.submit(MINT, **args)
    pending = jobs.jobs.pop(old["job_id"])
    new = jobs.submit(MINT, **args)
    finish(jobs, new, 110)
    jobs.jobs[old["job_id"]] = pending
    finish(jobs, old, 115)
    assert jobs.submit(MINT, **args)["job_id"] == new["job_id"]
    (jobs.report_root / "_jobs" / (new["job_id"] + ".done.json")).unlink()
    assert jobs.submit(MINT, **args)["status"] == "QUEUED"


def test_holder_full_keeps_verified_direct_opening_only_for_its_exact_root(jobs):
    root = save(jobs, "1"*32, "overview", 100)
    holders = save(jobs, "2"*32, "holders", 101, root, coverage={"snapshot_observed_at": 100})
    direct = save(jobs, "3"*32, "opening", 103, root, launch_flow=opening_flow(True))
    save(jobs, "4"*32, "opening", 104, holders, launch_flow=opening_flow(False))
    other = save(jobs, "5"*32, "overview", 106)
    latest = save(jobs, "6"*32, "opening", 107, other, launch_flow=opening_flow(True))
    full = finish(jobs, jobs.submit(MINT, scope="full", base_job_id=holders[0]), 110,
                  launch_flow=opening_flow(False))
    proof = full["overview_opening"]
    assert proof["ca_job_id"] == direct[0]
    assert proof["base_job_id"] == root[0] and proof["base_report_sha256"] == root[1]
    assert proof["holder_job_id"] == holders[0] and proof["holder_report_sha256"] == holders[1]
    assert jobs.latest(MINT)["ca_job_id"] == latest[0]


def test_reader_during_full_publication_can_still_read_prior_commit(jobs, tmp_path, monkeypatch):
    from mission_agent.mission_control import server
    first = save(jobs, "a"*32, "full", 100)
    job = jobs.submit(MINT, scope="full")
    reads = []
    writer = server._atomic_write_text

    def during_write(path, text):
        if path.name == job["job_id"] + ".done.json":
            restarted = ClusterJobManager(tmp_path)
            try:
                reads.append(restarted.latest(MINT))
                reads.append(restarted.latest(MINT, job["job_id"]))
            finally:
                restarted.shutdown()
        return writer(path, text)

    monkeypatch.setattr(server, "_atomic_write_text", during_write)
    second = finish(jobs, job, 120)
    assert reads == [jobs.latest(MINT, first[0]), None]
    assert jobs.latest(MINT) == second
