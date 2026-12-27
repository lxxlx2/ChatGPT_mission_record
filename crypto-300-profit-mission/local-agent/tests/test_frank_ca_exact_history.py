"""An exact history entry must never substitute a different job or an unbound report."""
import hashlib
import http.client
import json
import threading
from types import SimpleNamespace

import pytest

from mission_agent.mission_control.server import ClusterJobManager, DashboardHTTPServer, Handler
from test_frank_report_selection import MINT, save


@pytest.fixture
def history(tmp_path):
    jobs = ClusterJobManager(tmp_path)
    try:
        key, _ = save(jobs, 'a'*32, 'full', 102)
        folder = jobs.report_root / '_jobs'
        yield jobs, key, folder / (key+'.json'), folder / (key+'.done.json')
    finally:
        jobs.shutdown()


def test_unbound_legacy_only_on_explicit_mint_read(history):
    jobs, key, report, marker = history
    legacy = json.loads(report.read_bytes())
    legacy.pop('ca_job_id')
    (jobs.report_root/MINT/'latest.json').write_text(json.dumps(legacy))
    assert jobs.latest(MINT) == legacy
    assert jobs.latest(MINT, 'b'*32) is None
    marker.unlink()
    assert jobs.latest(MINT, key) is None
    assert jobs.get(key) is None


@pytest.mark.parametrize('damage', ['bool_version', 'duplicate_id', 'duplicate_marker', 'wrong_network',
                                    'wrong_chain', 'nonfinite', 'overflow', 'link'])
def test_bad_saved_pair_never_restores_done(history, damage):
    jobs, key, report, marker = history
    meta = json.loads(marker.read_bytes())
    raw = report.read_text()
    if damage == 'bool_version':
        meta['version'] = True
    elif damage == 'duplicate_marker':
        marker.write_text('{"status":"RUNNING",'+marker.read_text()[1:])
    elif damage == 'link':
        target = report.rename(report.with_suffix('.outside'))
        report.symlink_to(target)
    else:
        field = {'duplicate_id': '"ca_job_id":"wrong"', 'wrong_chain': '"chain":"ethereum"',
                 'wrong_network': '"network":"solana-devnet"', 'nonfinite': '"fee":NaN',
                 'overflow': '"price":1e999'}.get(damage)
        if field:
            report.write_text('{'+field+','+raw[1:])
            meta['report_sha256'] = hashlib.sha256(report.read_bytes()).hexdigest()
    if damage != 'duplicate_marker':
        marker.write_text(json.dumps(meta))
    assert jobs.latest(MINT, key) is None
    assert jobs.get(key) is None


def test_http_rejects_ambiguous_job_identity_before_resume(history, monkeypatch):
    jobs, key, *_ = history
    class Local(Handler):
        state = SimpleNamespace(cluster_jobs=jobs)

    resumed = []
    monkeypatch.setattr(jobs, 'resume', lambda *args: resumed.append(args))
    with DashboardHTTPServer(('127.0.0.1', 0), Local) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def call(query='', raw=None):
            conn = http.client.HTTPConnection(*server.server_address, timeout=5)
            try:
                conn.request('GET' if raw is None else 'POST', '/api/cluster-analysis'+query, raw,
                             {'Content-Type': 'application/json', 'X-Frank-Research-Read': '1'})
                response = conn.getresponse()
                return response.status, json.loads(response.read())
            finally:
                conn.close()

        try:
            assert call('?job_id='+key)[1]['job_id'] == key
            for suffix in ('&job_id=', '&job_id='+('b'*32), '&mint='+MINT):
                assert call('?job_id='+key+suffix)[0] == 400
            body = json.dumps({'mint': MINT, 'resume_job_id': key})
            for extra in ('"resume_job_id":"other"', '"scope":"full"', '"base_job_id":"other"'):
                assert call(raw='{'+extra+','+body[1:])[0] == 400
            assert not resumed
        finally:
            server.shutdown()
            thread.join()


def test_catalog_lists_every_exact_id_and_disconnected_task_without_submitting(history, monkeypatch):
    jobs, committed, *_ = history
    monkeypatch.setattr(jobs, "_queue_job_locked", lambda _: None)
    # Eleven same-name jobs with the same time must survive the recent-list boundary.
    expected = {committed}
    for i in range(11):
        key, _ = save(jobs, f'{i:032x}', 'overview', 120,
                      market={"name": "Twin", "mint": MINT}, rpc_endpoint="never-return-this")
        expected.add(key)
    parent = (key, jobs._saved_job_report_with_digest(key)[1])
    child, _ = save(jobs, 'e'*32, 'opening', 121, parent)
    expected.add(child)
    queued = jobs.submit(MINT, scope="full", base_job_id=key)
    # The task was acknowledged but the worker exited before the first read.
    jobs.jobs.clear()
    broken, _ = save(jobs, 'f'*32, 'overview', 123)
    folder = jobs.report_root / '_jobs'
    (folder / (broken+'.json')).write_bytes(b'{}')
    before = {p:p.read_bytes() for p in jobs.report_root.rglob('*') if p.is_file()}

    class Local(Handler):
        state = SimpleNamespace(cluster_jobs=jobs)

    with DashboardHTTPServer(('127.0.0.1', 0), Local) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def read(suffix='', **headers):
            conn = http.client.HTTPConnection(*server.server_address, timeout=5)
            try:
                conn.request('GET', '/api/cluster-history'+suffix, headers=headers)
                res = conn.getresponse()
                return res.status, res.read()
            finally:
                conn.close()

        try:
            assert read()[0] == 403
            headers = {'X-Frank-Research-Read':'1'}
            assert read(Origin='http://localhost:9000', **headers)[0] == 403
            assert read('?job_id='+key, **headers)[0] == 400
            status, raw = read(**headers)
            assert status == 200 and b'never-return-this' not in raw and b'holders' not in raw
            data = json.loads(raw)
            assert data['unavailable'] == 1
            assert {r['id'] for r in data['rows'] if r['status']=='DONE'} == expected
            assert len(data['rows']) == len(expected)+1
            index = {r['id']:r for r in data['rows']}
            assert index[child]['baseJobId'] == key and index[child]['baseReportSha256'] == parent[1]
            assert index[queued['job_id']]['status'] == 'PAUSED'
            assert index[key]['name'] == 'Twin'
            assert not jobs.jobs and before == {p:p.read_bytes() for p in jobs.report_root.rglob('*') if p.is_file()}
            (folder / (key+'.done.json')).unlink()
            assert key not in {r['id'] for r in json.loads(read(**headers)[1])['rows']}
        finally:
            server.shutdown()
            thread.join()
