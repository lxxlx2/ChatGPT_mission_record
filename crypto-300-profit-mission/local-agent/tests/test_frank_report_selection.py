"""Exercise real saved job markers, pointers and HTTP route dispatch offline."""
import hashlib
import json
from types import SimpleNamespace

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
