"""Inject omissions at the process, checkpoint, database and timing boundaries."""
import time
from types import SimpleNamespace
import json

import pytest

from mission_agent.frank.rpc import RPCFailure
from mission_agent.signals.buy_reconciliation import _latency, _timing
from mission_agent.signals.scan_health import collection_gap
from scripts import accept_frank_rebuild as runner
from test_frank_collection_health import readback
from test_frank_scanner_service_recovery import Stream, service


def test_late_list_backoff_survives_restart_and_success_is_required(tmp_path):
    source = Stream()
    source.trade(101, 0, 182, 21, confirmationStatus='finalized', err=None)
    _, engine, health, _, poll = service(tmp_path, source)
    assert poll()
    prior = dict(health)
    calls = []

    def throttled(before=None, limit=None):
        if limit is not None:
            calls.append(limit)
            raise RPCFailure(429)
        return source.rows if not before else []

    source.signatures = throttled
    now = int(time.time()) + 2000
    assert poll(now) and len(calls) == 1
    assert health['collection_status'] == 'RECHECK_PENDING'
    assert readback(tmp_path, prior)[0]['runtime_reason'] == 'COLLECTION_RECHECK_PENDING'
    assert readback(tmp_path, health)[1] == 'CATCHING_UP'
    assert health['model_status'] == 'CURRENT'
    retry = health['signature_rechecks'][0]['next_retry_at']
    engine.db.close()
    _, engine, health, _, poll = service(tmp_path, source)
    try:
        assert poll(retry-1) and len(calls) == 1
        assert readback(tmp_path, health)[0]['status'] == 'DEGRADED'
        source.signatures = lambda before=None, limit=None: [] if before else source.rows
        assert poll(retry)
        assert health['signature_rechecks'][0]['status'] == 'CHECKED'
        assert readback(tmp_path, health)[1] == 'CAUGHT_UP'
        assert not engine.db.execute("SELECT 1 FROM outbox").fetchall()
    finally:
        engine.db.close()


@pytest.mark.parametrize("checks", [None, [], [{"status": "CHECKED"}], [{}],
                                    [{"status": "RETRY_PENDING", "through_slot": 77}]])
def test_delayed_recheck_cannot_be_hidden_by_a_matched_reference(checks):
    health = dict(recheck_wallets=1, signature_rechecks=checks,
                  independent_recheck=dict(status="MATCHED", issues={}, last_checked_at=500))
    assert collection_gap(health, now=505) == 'RECHECK_PENDING'
    assert collection_gap(dict(health, raw_pending=1), now=505) == 'RAW_PENDING'
    health.update(signature_rechecks=[dict(status="CHECKED", through_slot=77)], reference_raw_required=True)
    assert collection_gap(health, now=505) == 'REFERENCE_UNAVAILABLE'
    assert collection_gap({'reference_raw_required':True}, now=505) == 'REFERENCE_UNAVAILABLE'
    health['independent_recheck'].update(raw_status='MATCHED',raw_checked=8,raw_verified=7)
    assert collection_gap(health, now=505) == 'REFERENCE_UNAVAILABLE'
    health['independent_recheck'].update(raw_verified=8)
    assert collection_gap(health, now=505) is None


@pytest.mark.parametrize("us,verdict", [(0, 'PASS'), (1, 'FAIL'), (499, 'FAIL'), (600, 'FAIL')])
def test_sla_uses_exact_delta_including_submillisecond(monkeypatch, capsys, us, verdict):
    timing = _timing([_latency(f'2026-01-01T07:00:30.{us:06}+07:00', 1767225600)])
    assert timing['p95_seconds'] == 30 + us/1e6
    match = 'MATCHED_WITHIN_SUPPLIED_WINDOW'
    monkeypatch.setattr(runner, '_assert_revision', lambda _: True)
    monkeypatch.setattr(runner, '_run', lambda *a, **kw: {'status': 'PASS'})
    monkeypatch.setattr(runner, '_wallet', lambda _: dict(status=match,
        signal_evidence=dict(status='NOT_EXPECTED'), buy_admission=dict(
            status=match, counts={'EXPECTED_IN': 1}, chain_to_index=timing)))
    code = runner.main(['--source-sha','d'*40,'--max-index-p95-seconds','30','--allow-partial'])
    assert code == (0 if verdict == 'PASS' else 1)
    assert json.loads(capsys.readouterr().out)['wallet_index_sla']['status'] == verdict


def test_unregistered_direct_browser_script_cannot_pass(tmp_path):
    suite = tmp_path/'browser.cjs'
    suite.write_text('')
    assert runner._run(('node', str(suite)))['status'] == 'FAIL'


def test_no_exit_only_or_duplicate_browser_receipts(monkeypatch):
    path = runner.CHROME_NODE_PHASES['intercepted_assets']
    positive = [f'FRANK_CASE {name} {s}' for name in runner.BROWSER_CASES['intercepted_assets']
                for s in ('start','asserted','done')]
    def score(lines):
        monkeypatch.setattr(runner.subprocess, 'run', lambda *a, **kw:
                            SimpleNamespace(returncode=0, stdout='\n'.join(lines)))
        return runner._run(('node', path))['status']
    assert score(positive) == 'PASS'
    for bad in ([], positive[:-3], positive[1:], positive+positive[:3], positive[:1]+positive[2:]):
        assert score(bad) == 'FAIL'


@pytest.mark.parametrize("signal,exit_code", [(None,2), ("PARTIAL",2), ("GAPS",1), ("NOT_EXPECTED",0)])
def test_identity_match_cannot_hide_missing_signal_proof(monkeypatch, capsys, signal, exit_code):
    match = "MATCHED_WITHIN_SUPPLIED_WINDOW"
    wallet = dict(status=match, buy_admission=dict(status=match, counts={"EXPECTED_IN": 1}))
    if signal:
        wallet["signal_evidence"] = {"status":signal}
    monkeypatch.setattr(runner, "_assert_revision", lambda _: True)
    monkeypatch.setattr(runner, "_run", lambda *a, **kw: {"status": "PASS"})
    monkeypatch.setattr(runner, "_wallet", lambda _: wallet)
    code = runner.main(["--source-sha", "a"*40, "--allow-partial", "--require-wallet-window",
                        "--snapshot", "offline.db", "--snapshot-sha256", "a"*64,
                        "--reference", "offline.json", "--reference-sha256", "b"*64,
                        "--scanner-source-id", "scanner", "--qualifications", "qual.json",
                        "--qualifications-sha256", "d"*64, "--qualification-as-of", "1767225600"])
    assert code == exit_code
    assert json.loads(capsys.readouterr().out)["real_recipient_delivery"]["status"] == "NOT_VERIFIED"
