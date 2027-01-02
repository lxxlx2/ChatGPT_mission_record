"""Poll a real Scanner, Ledger and Engine using isolated, deterministic transport."""
import json
import os
import time

import pytest

from mission_agent.frank.rpc import RPCFailure, WALLET
from mission_agent.mission_control.frank import FrankReader
from mission_agent.mission_control.wallet_coverage import coverage_for_wallet
from mission_agent.signals.runtime_io import atomic_json, utc
from test_frank_scanner_service_recovery import Stream, service


def wallet_health(engine):
    return json.loads(engine.db.execute("SELECT body FROM health WHERE wallet=?", (WALLET,)).fetchone()[0])


def readback(root, health):
    atomic_json(root/'health.json', dict(health, system='FRANK_ONLY', pid=os.getpid(), poll_interval_seconds=30))
    reader = FrankReader(root)
    return reader.runtime(), reader.buy_scan_coverage(time.time())


def test_vanished_receipt_retry_preserves_reason_across_restart_and_clears_on_repair(tmp_path):
    source = Stream()
    first = source.trade(101, 0, 158, 171)
    source.trade(102, 158, 32, 70)
    saved = source.transactions.pop(first)
    _, engine, health, _, poll = service(tmp_path, source)
    assert poll() is None
    assert wallet_health(engine)['last_error'] == health['last_error'] == 'ValueError:RAW_UNAVAILABLE_CURSOR_NOT_ADVANCED'
    assert health['raw_pending'] == 1
    engine.db.close()
    source.rows = source.rows[:1] + source.rows[-1:]
    source.transactions[first] = RPCFailure('TIMEOUT_OR_NETWORK')
    _, engine, health, _, poll = service(tmp_path, source)
    assert poll(time.time() + 185) is None
    assert wallet_health(engine)['last_error'] == health['last_error'] == 'RPCFailure:TIMEOUT_OR_NETWORK'
    assert health['late_raw_failures'] == 1 and health['raw_attempts'] == 2
    status, coverage = readback(tmp_path, health)
    assert status['status'] == 'DEGRADED' and coverage == 'CATCHING_UP'
    source.transactions[first] = saved
    assert poll()
    assert 'last_error' not in wallet_health(engine) and 'last_error' not in health
    assert health['late_raw_failures'] == health['raw_pending'] == 0
    status, coverage = readback(tmp_path, health)
    assert status['status'] == 'LIVE' and coverage == 'CAUGHT_UP'
    assert not engine.db.execute("SELECT * FROM outbox").fetchall()
    engine.db.close()


def test_real_cursor_gap_reaches_service_and_history_reader_then_recovers(tmp_path):
    source = Stream()
    sig = source.trade(101, 0, 133, 41)
    anchor = 'S' * 86
    source.transactions[anchor] = source.transactions.pop(sig)
    source.transactions[anchor]['transaction']['signatures'] = [anchor]
    source.rows[0]['signature'] = anchor
    _, engine, health, _, poll = service(tmp_path, source)
    assert poll()
    source.trade(102, 133, 12, 17)
    missing = source.rows.pop(1)
    health['last_poll_at'] = utc()
    with pytest.raises(RuntimeError, match='WALLET_BATCH_INCOMPLETE'):
        poll()
    assert health['status'] == 'RETRY_PENDING'
    assert wallet_health(engine)['last_error'] == health['last_error'] == 'ValueError:CURSOR_GAP_UNRESOLVED'
    assert health['raw_pending'] == 0 and health['wallet_scan_failures'] == 1
    status, coverage = readback(tmp_path, health)
    assert status['status'] == 'DEGRADED' and coverage == 'CATCHING_UP'
    report = coverage_for_wallet(tmp_path/'forward.sqlite', int(time.time()) + 1)
    assert report['coverage']['known_gaps'] == ['CURSOR_GAP_UNRESOLVED']
    source.rows.insert(1, missing)
    assert poll()
    assert health['wallet_scan_failures'] == 0 and 'last_error' not in health
    assert readback(tmp_path, health)[1] == 'CAUGHT_UP'
    engine.db.close()


def test_nonblocking_failed_transaction_still_degrades_collection(tmp_path):
    src = Stream()
    sig = src.trade(101, 0, 108, 64, err='AccountInUse', confirmationStatus='finalized')
    src.trade(102, 0, 71, 12)
    del src.transactions[sig]
    _, engine, health, _, poll = service(tmp_path, src)
    assert poll() and health['model_status'] == 'CURRENT'
    assert health['finalized_failed_pending'] == health['raw_pending'] == 1
    assert health['model_blocking_gaps'] == 0
    status, coverage = readback(tmp_path, health)
    assert status['status'] == 'DEGRADED' and coverage == 'CATCHING_UP'
    engine.db.close()


@pytest.mark.parametrize('code,expected', [(429, 'RPCFailure:429'), ('TOKEN_SENSITIVE', 'RPCFailure:SOURCE_UNAVAILABLE')])
def test_safe_failure_code_and_newly_detected_pending_when_first_poll_fails(tmp_path, code, expected):
    src = Stream()
    sig = src.trade(101, 0, 42, 12)
    src.transactions[sig] = RPCFailure(code)
    _, engine, health, _, poll = service(tmp_path, src)
    if code == 429:
        with pytest.raises(RuntimeError, match='WALLET_BATCH_INCOMPLETE'):
            poll()
    else:
        assert poll() is None
    observed = wallet_health(engine)
    assert observed['raw_pending'] == health['raw_pending'] == 1
    assert observed['last_error'] == health['last_error'] == expected
    assert 'TOKEN_SENSITIVE' not in json.dumps([health, observed])
    engine.db.close()


def test_new_timestamp_matches_service_and_legacy_seconds_still_work(tmp_path):
    from datetime import datetime, timezone
    src = Stream()
    sig = src.trade(101, 0, 42, 63)
    actual = 'A' * 88
    src.rows[0]['signature'] = actual
    src.transactions[actual] = src.transactions.pop(sig)
    src.transactions[actual]['transaction']['signatures'] = [actual]
    _, engine, health, _, poll = service(tmp_path, src)
    assert poll()
    observed = wallet_health(engine)
    stamp = observed['last_successful_poll']
    assert stamp == health['last_successful_poll']
    date = datetime.fromisoformat(stamp)
    assert date.tzinfo == timezone.utc
    as_of = int(time.time()) + 1
    before = coverage_for_wallet(tmp_path/'forward.sqlite', as_of)
    assert before['data']['scanner_observed_at'] == int(date.timestamp())
    observed['last_successful_poll'] = date.timestamp()
    engine.db.execute('UPDATE health SET body=?', (json.dumps(observed),))
    assert coverage_for_wallet(tmp_path/'forward.sqlite', as_of) == before
    assert readback(tmp_path, health)[1] == 'CAUGHT_UP'
    for invalid in [True, '2026-01-01T00:00:00', time.time() + 3600]:
        runtime, coverage = readback(tmp_path, {**health, 'last_successful_poll': invalid})
        assert runtime['status'] == 'UNKNOWN' and coverage == 'UNKNOWN'
    engine.db.close()


def test_delayed_recheck_gap_without_live_list_failure_is_visible_immediately(tmp_path):
    src = Stream()
    missing = src.trade(101, 0, 11, 7, confirmationStatus='finalized', err=None)
    hidden = src.rows.pop(0)
    src.trade(102, 11, 13, 24, confirmationStatus='finalized', err=None)
    _, engine, health, _, poll = service(tmp_path, src)
    assert poll()
    before = dict(health)
    src.signatures = lambda before=None, limit=None: (
        [] if before else [src.rows[0], hidden, src.rows[-1]] if limit else src.rows)
    assert poll(time.time() + 2000) is None
    assert health['signature_rechecks'][0]['discovered'] == 1
    assert health['raw_pending'] == wallet_health(engine)['raw_pending'] == 1
    assert wallet_health(engine)['status'] == 'RUNNING_WITH_GAPS'
    assert health['last_error'] == 'RAW_PENDING'
    # A service killed before publishing the next health file still has a durable gap.
    assert readback(tmp_path, before)[0]['status'] == 'DEGRADED'
    assert poll(time.time() + 2001)
    assert src.reads.count(missing) == 1
    assert health['raw_pending'] == wallet_health(engine)['raw_pending'] == 0
    assert readback(tmp_path, health)[1] == 'CAUGHT_UP'
    engine.db.close()


def test_browser_collection_gaps_and_repair(tmp_path):
    """Isolated Dashboard HTTP and Chromium. No outbound requests or delivery loop."""
    binary = os.environ.get("FRANK_TEST_CHROMIUM")
    if not binary:
        pytest.skip("FRANK_TEST_CHROMIUM is not set")
    from threading import Thread
    print("FRANK_CASE gap_repair start")
    from playwright.sync_api import sync_playwright, expect
    from mission_agent.mission_control.server import DashboardHTTPServer, DashboardState, Handler
    from test_frank_rebuild_buys import config, put

    production, control = tmp_path/'production', tmp_path/'control'
    control.mkdir()
    config(control/'frank-buy-qualifications.json', as_of=int(time.time()))
    source = Stream()
    sig = source.trade(101, 0, 17, 25)
    pending = source.transactions.pop(sig)
    scanner, engine, health, _, poll = service(production, source)
    assert poll() is None
    readback(production, health)

    class Local(Handler):
        state = DashboardState(production, control, allow_usd_refresh=False)

    with DashboardHTTPServer(('127.0.0.1', 0), Local) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        origin = f'http://127.0.0.1:{server.server_port}'
        try:
            with sync_playwright() as api:
                browser = api.chromium.launch(executable_path=binary, headless=True,
                                              args=['--disable-background-networking', '--disable-sync'])
                page = browser.new_page()
                def local_only(route):
                    url = route.request.url
                    path = url.removeprefix(origin).partition('?')[0]
                    if (url.startswith(origin + '/') and route.request.method == 'GET'
                            and (not path.startswith('/api/') or path == '/api/frank-buys')):
                        route.continue_()
                    else:
                        route.abort()
                page.route('**/*', local_only)
                page.goto(origin + '/#buys')
                notice = page.locator('#frank-buy-status')
                expect(notice).to_contain_text('正在补取交易原件')
                checkpoint = source.rows.pop()
                with pytest.raises(RuntimeError, match='WALLET_BATCH_INCOMPLETE'):
                    poll()
                readback(production, health)
                page.get_by_role('button', name='筛选', exact=True).click()
                expect(notice).to_contain_text('签名列表')
                source.rows.append(checkpoint)
                source.transactions[sig] = pending
                assert poll()
                readback(production, health)
                page.get_by_role('button', name='筛选', exact=True).click()
                expect(notice).to_contain_text('这段时间没有已核实的买入记录')
                submit = page.get_by_role('button', name='筛选', exact=True)
                health['independent_recheck'] = dict(status='UNAVAILABLE')
                readback(production, health)
                runtime = page.request.get(origin + '/api/runtime').json()
                assert runtime['status'] == 'DEGRADED' and runtime['collection_status'] == 'CURRENT'
                submit.click()
                expect(notice).to_contain_text('独立对账暂不可用')
                put(scanner.ledger, 1, at=int(time.time()) - 1)
                submit.click()
                rows = page.locator('#frank-buy-rows tr')
                expect(rows).to_have_count(1)
                expect(notice).to_contain_text('独立对账暂不可用')
                health['independent_recheck'].update(issues={'missing_both': 2})
                readback(production, health)
                submit.click()
                expect(notice).to_contain_text('独立对账发现签名差异')
                expect(rows).to_have_count(1)
                for status in ('CHECKING', 'MATCHED'):
                    health['independent_recheck'] = dict(status=status, issues={},
                        last_checked_at=int(time.time())-86400, next_retry_at=int(time.time())-43200)
                    readback(production, health)
                    assert page.request.get(origin + '/api/runtime').json()['runtime_reason'] == 'COLLECTION_REFERENCE_STALE'
                    submit.click()
                    expect(notice).to_contain_text('独立对账已超时')
                    expect(rows).to_have_count(1)
                health['independent_recheck'] = dict(status='MATCHED', issues={}, last_checked_at=int(time.time()))
                readback(production, health)
                assert page.request.get(origin + '/api/runtime').json()['status'] == 'LIVE'
                saved = health['signature_rechecks']
                health['signature_rechecks'] = [dict(status='RETRY_PENDING', through_slot=100)]
                readback(production, health)
                submit.click()
                expect(notice).to_contain_text('延迟签名复查')
                expect(rows).to_have_count(1)
                assert page.request.get(origin + '/api/runtime').json()['runtime_reason'] == 'COLLECTION_RECHECK_PENDING'
                health['signature_rechecks'] = saved
                readback(production, health)
                print("FRANK_CASE gap_repair asserted")
                submit.click()
                expect(notice).to_be_empty()
                expect(rows).to_have_count(1)
                print("FRANK_CASE gap_repair done")
                browser.close()
        finally:
            server.shutdown()
            thread.join()
            engine.db.close()


@pytest.mark.parametrize('state', ['CHECKING', 'RETRY_PENDING', 'DIFFERENCES'])
def test_open_reference_issues_remain_visible_until_reconciled(tmp_path, state):
    src = Stream()
    src.trade(101, 0, 172, 36)
    _, engine, health, _, poll = service(tmp_path, src)
    assert poll()
    health['independent_recheck'] = dict(status=state, issues={'missing_both': 2, 'missing_ledger': 0})
    runtime, coverage = readback(tmp_path, health)
    assert runtime['runtime_reason'] == 'COLLECTION_REFERENCE_GAP'
    assert runtime['status'] == 'DEGRADED' and coverage == 'CATCHING_UP'
    health['independent_recheck'] = dict(status='MATCHED', issues={}, last_checked_at=int(time.time()))
    assert readback(tmp_path, health)[1] == 'CAUGHT_UP'
    engine.db.close()


def test_reference_exception_retries_and_scope_bound_recovery(tmp_path):
    import sqlite3
    from types import SimpleNamespace
    from scripts.frank_local_signal_service import independent_tick

    source = Stream()
    source.trade(101, 0, 172, 36)
    scanner, engine, health, _, poll = service(tmp_path, source)
    assert poll()
    prior = dict(status='DIFFERENCES', issues={'missing_both': 2}, last_checked_at=1000,
                 through_slot=120, finalized_slot=150)
    health['independent_recheck'] = prior

    def fail(now):
        raise sqlite3.OperationalError('secret connection details')

    def check(tick):
        independent_tick(scanner, 2, SimpleNamespace(tick=tick), health, 2000)
        assert poll()  # A fresh main poll cannot resolve the independent gap.
        runtime, coverage = readback(tmp_path, health)
        assert (runtime['status'], runtime['runtime_reason'], coverage) == (
            'DEGRADED', 'COLLECTION_REFERENCE_GAP', 'CATCHING_UP')
        assert runtime['collection_status'] == 'CURRENT' and runtime['service_status'] == 'RUNNING'
        assert 'secret' not in json.dumps(runtime)
        reference = runtime['independent_recheck']
        for key in ('issues', 'last_checked_at', 'through_slot', 'finalized_slot'):
            assert reference[key] == prior[key]

    try:
        check(fail)
        assert health['independent_recheck']['status'] == 'UNAVAILABLE'
        check(fail)
        check(lambda _: dict(status='CHECKING'))
        check(lambda _: dict(status='RETRY_PENDING', issues={}))
        checked = int(time.time())
        legacy = dict(prior, status='MATCHED', issues={}, last_checked_at=checked)
        check(lambda _: legacy)  # No evidence of the new archive check.
        matched = dict(legacy, from_slot=2, checked=2, reference=2, raw_status='MATCHED',
                       raw_checked=2, raw_verified=2, independent_raw_status='NOT_CHECKED')
        for change in (dict(last_checked_at=999), dict(last_checked_at=1000), dict(through_slot=119),
                       dict(finalized_slot=149), dict(issues=None)):
            check(lambda _: dict(matched, **change))
        independent_tick(scanner, 2, SimpleNamespace(tick=lambda _: matched), health, checked)
        runtime, coverage = readback(tmp_path, health)
        assert (runtime['status'], coverage) == ('LIVE', 'CAUGHT_UP')
        independent_tick(scanner, 2, SimpleNamespace(tick=lambda _: dict(matched, status='CHECKING')), health, checked+600)
        assert readback(tmp_path, health)[1] == 'CAUGHT_UP'
        assert not engine.db.execute('SELECT 1 FROM outbox').fetchall()
    finally:
        engine.db.close()


@pytest.mark.parametrize('state', ['UNAVAILABLE', 'RETRY_PENDING', 'CHECKING', 'MATCHED'])
def test_unverified_reference_is_unknown_without_inventing_a_poll_gap(tmp_path, state):
    source = Stream()
    source.trade(101, 0, 172, 36)
    _, engine, health, _, poll = service(tmp_path, source)
    try:
        assert poll()
        health['independent_recheck'] = dict(status=state)
        runtime, coverage = readback(tmp_path, health)
        assert runtime['collection_status'] == 'CURRENT'
        assert (runtime['status'], runtime['runtime_reason'], coverage) == (
            'DEGRADED', 'COLLECTION_REFERENCE_UNAVAILABLE', 'UNKNOWN')
        health.update(collection_status='POLL_FAILED', wallet_scan_failures=1)
        runtime, coverage = readback(tmp_path, health)
        assert (runtime['runtime_reason'], coverage) == ('COLLECTION_POLL_FAILED', 'CATCHING_UP')
    finally:
        engine.db.close()


@pytest.mark.parametrize('state', ['MATCHED', 'CHECKING'])
def test_reference_age_independent_of_fresh_primary_heartbeat(tmp_path, state):
    from mission_agent.signals.scan_health import REFERENCE_INTERVAL, REFERENCE_GRACE

    source = Stream()
    source.trade(101, 0, 172, 36)
    _, engine, health, _, poll = service(tmp_path, source)
    try:
        assert poll()
        now = int(time.time())
        ref = dict(status=state, issues={}, last_checked_at=now-REFERENCE_INTERVAL, next_retry_at=now)
        health['independent_recheck'] = ref
        assert readback(tmp_path, health)[1] == 'CAUGHT_UP'
        for last, due in ((now-86400, now-43200), (now-86400, now+86400),
                          (now-REFERENCE_INTERVAL, now-REFERENCE_GRACE-1)):
            ref.update(last_checked_at=last, next_retry_at=due)
            assert poll()
            runtime, coverage = readback(tmp_path, health)
            assert runtime['collection_status'] == 'CURRENT'
            assert (runtime['status'], runtime['runtime_reason'], coverage) == (
                'DEGRADED', 'COLLECTION_REFERENCE_STALE', 'UNKNOWN')
        for invalid in (None, True, 'bad', now+900):
            ref.update(last_checked_at=invalid, next_retry_at=now+600)
            runtime, coverage = readback(tmp_path, health)
            assert (runtime['runtime_reason'], coverage) == ('COLLECTION_REFERENCE_UNAVAILABLE','UNKNOWN')
        ref.update(last_checked_at=now, next_retry_at=now+600)
        assert readback(tmp_path, health)[1] == 'CAUGHT_UP'
    finally:
        engine.db.close()
