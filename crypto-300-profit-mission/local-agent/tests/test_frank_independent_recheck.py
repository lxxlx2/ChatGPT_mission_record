"""Source-first coverage. Exercise real SQLite state and the background scheduler."""
import json
import threading

import pytest

from mission_agent.frank.rpc import RPC, WALLET, RPCFailure
from mission_agent.signals.scanner import Scanner
from mission_agent.signals.store import Ledger

PRIMARY = 'https://solana-mainnet.g.alchemy.com/v2/test'


def row(n, slot=None, **change):
    slot = slot or n
    return dict(dict(signature='1' * 63 + '123456789ABCDEFG'[n], slot=slot, blockTime=slot+200,
                     confirmationStatus='finalized', transactionIndex=n, err=None), **change)


class Source:
    def __init__(self, *pages, ceiling=50):
        self.pages = list(pages)
        self.before = []
        self.ceiling = ceiling

    def call(self, method, params):
        if method == 'getSlot':
            assert params == [{'commitment':'finalized'}]
            return self.ceiling
        assert method == 'getSignaturesForAddress' and params[0] == WALLET
        assert params[1]['commitment'] == 'finalized' and 1 <= params[1]['limit'] <= 1000
        self.before.append(params[1].get('before'))
        part = self.pages.pop(0)
        if isinstance(part, Exception):
            raise part
        return part


def local(db, item, *, ledger=True, detection=True):
    entry = dict(wallet=WALLET, signature=item['signature'], slot=item['slot'],
                 block_time=item['blockTime'], person_id='frank')
    evidence = dict(entry, tx_err=item['err'], raw_transaction_sha256='c'*64)
    if ledger:
        db.execute("""INSERT INTO signatures(wallet,signature,person_id,slot,block_time,body,raw_hash,
                   alert_state,alert_reason) VALUES(:wallet,:signature,:person_id,:slot,:block_time,
                   :body,:sha,'NO','fixture')""",
                   dict(entry, body=json.dumps(dict(entry, evidence=evidence)), sha='c'*64))
    if detection:
        db.execute("""INSERT INTO signature_detections VALUES(:wallet,:signature,:person_id,:slot,
                      :block_time,1,'CLASSIFIED_DURABLE')""", entry)


@pytest.fixture
def ledger(tmp_path):
    obj = Ledger(tmp_path/'forward.sqlite')
    obj.checkpoint(WALLET, row(2)['signature'], 2)
    Scanner(obj, {WALLET:'frank'}, tmp_path/'raw')
    local(obj.db, row(2))
    yield obj
    obj.db.close()


def create(ledger, source, *, start=2, primary=PRIMARY):
    from mission_agent.signals.independent_recheck import IndependentRecheck
    return IndependentRecheck(ledger.db, WALLET, start, primary, rpc=source)


def cycle(job, at=10000):
    assert job.tick(at)['status'] == 'CHECKING'
    job.worker.join(3)
    assert not job.worker.is_alive()
    return job.tick(at)


def test_double_miss_even_with_no_primary_activity_persistent_without_mail(ledger):
    source = Source([row(5),row(4)], [row(3),row(2)], [row(1)])
    local(ledger.db,row(3),ledger=False)
    local(ledger.db,row(4),detection=False)
    before = ledger.cursor(WALLET)
    result = cycle(create(ledger, source))
    assert source.before == [None,row(4)['signature'],row(2)['signature']]
    assert result['status']=='DIFFERENCES' and result['through_slot']==5
    assert result['issues']=={'missing_both':1,'missing_ledger':1,'missing_detection':1}
    assert result['reference']==4 and result['new']==3
    # No old transaction is replayed into the live decision path. No second RPC before due.
    second = create(ledger,Source([row(6),row(5),row(4)]))
    assert second.tick(10001)['issues']==result['issues']
    local(ledger.db,row(6))
    assert cycle(second,11000)['issues']==result['issues']
    local(ledger.db,row(5))
    local(ledger.db,row(3),detection=False)
    local(ledger.db,row(4),ledger=False)
    recovered = cycle(create(ledger,Source([row(6),row(5)])),12000)
    assert recovered['status']=='MATCHED' and recovered['new']==0 and not recovered['issues']
    assert ledger.cursor(WALLET)==before
    assert not ledger.db.execute('select 1 from outbox').fetchall()
    assert not ledger.db.execute('select 1 from signals').fetchall()


def test_seed_and_head_slot_are_inclusive_and_above_ceiling_is_deferred(ledger):
    local(ledger.db,row(3,2))
    src=Source([row(5),row(4),row(3,2)], [row(2),row(1)], ceiling=4)
    first=cycle(create(ledger,src))
    assert first['reference']==3 and first['issues']=={'missing_both':1}
    src=Source([row(5),row(4),row(3,2)])
    later=cycle(create(ledger,src),11000)
    assert later['issues']=={'missing_both':2} and later['new']==1
    assert later['through_slot']==5


@pytest.mark.parametrize('pages',[
    [[]], [[row(2)],[]], [[row(4),row(1)]], [[row(3),row(4),row(2),row(1)]],
    [[row(4)], [row(4),row(2),row(1)]], [[row(3),row(2)],RPCFailure(429)],
    [[row(4,2,blockTime=888),row(2),row(1)]],
    *[[[row(3,**c),row(2),row(1)]] for c in
      [dict(confirmationStatus='confirmed'),dict(signature='bad'),dict(err=False),
       dict(transactionIndex=True),dict(blockTime=None),dict(slot=True)]]])
def test_invalid_or_partial_never_advances_even_on_restart(ledger,pages):
    result=cycle(create(ledger,Source(*pages)))
    assert result['status']=='RETRY_PENDING' and result['through_slot']==2
    retry=create(ledger,Source([row(4),row(2),row(1)]))
    assert retry.tick(10001)['status']=='RETRY_PENDING'
    assert cycle(retry,result['next_retry_at'])['issues']=={'missing_both':1}


def test_public_omission_is_not_a_clean_check_and_local_damage_is_visible(ledger):
    local(ledger.db,row(3))
    # Only row 3 is missing here. A simultaneous public-only row is tested separately.
    bad=cycle(create(ledger,Source([row(2),row(1)])))
    assert bad['through_slot']==2 and bad['status']=='RETRY_PENDING'
    db=ledger.db
    db.execute("UPDATE signatures SET body='{' WHERE slot=3")
    db.execute("UPDATE signature_detections SET state='RAW_PENDING' WHERE slot=2")
    diff=cycle(create(ledger,Source([row(3),row(2),row(1)])),11000)
    assert diff['issues']=={'ledger_evidence':1,'detection_not_durable':1}
    db.execute('delete from signatures where slot=2')
    db.execute('delete from signature_detections where slot=2')
    diff=cycle(create(ledger,Source([row(4),row(3),row(2)])),12000)
    assert diff['issues']=={'ledger_evidence':1,'missing_both':2}


def test_failed_receipt_not_a_buy_and_must_match_exact_error(ledger):
    local(ledger.db,row(3,err='AccountNotFound'))
    result=cycle(create(ledger,Source([row(3,err='AccountInUse'),row(2),row(1)])))
    assert result['issues']=={'ledger_evidence':1}


def test_no_network_on_scanner_thread_or_repeated_poll_while_busy(ledger):
    release=threading.Event()
    class Block(Source):
        def call(self,method,params):
            assert threading.current_thread() is not threading.main_thread()
            assert release.wait(2)
            return super().call(method,params)
    src=Block([row(2),row(1)])
    check=create(ledger,src)
    try:
        assert check.tick(10000)['status']=='CHECKING'
        assert check.tick(10001)['status']=='CHECKING'
        assert not src.before
    finally:
        release.set()
        check.worker.join(3)
    assert check.tick(10002)['status']=='MATCHED'
    assert src.before==[None]


@pytest.mark.parametrize('host',[RPC,RPC.upper()+'/', 'https://api.mainnet-beta.solana.com:443/test'])
def test_primary_cannot_review_itself(ledger,host):
    with pytest.raises(ValueError):
        create(ledger,Source(),primary=host)


def test_other_side_missing_does_not_hide_double_miss(ledger):
    local(ledger.db,row(3))
    mixed=cycle(create(ledger,Source([row(4),row(2),row(1)])))
    assert mixed['status']=='RETRY_PENDING' and mixed['through_slot']==2
    assert mixed['issues']=={'missing_both':1,'local_only':1}
    assert cycle(create(ledger,Source([row(4),row(3),row(2),row(1)])),11000)['issues']=={'missing_both':1}


def test_overlap_change_or_position_conflict_does_not_advance(ledger):
    ok=cycle(create(ledger,Source([row(3),row(2),row(1)])))
    assert ok['through_slot']==3
    for now, change in [(11000,{'blockTime':101}), (12000,{'transactionIndex':4})]:
        result=cycle(create(ledger,Source([row(4),row(3,**change),row(2)])),now)
        assert result['status']=='RETRY_PENDING' and result['through_slot']==3
        assert result['issues']=={'missing_both':1}


def test_service_wiring_never_uses_primary_or_requires_new_activity(ledger):
    from scripts.frank_local_signal_service import independent_tick
    scanner=type('Local',(),dict(ledger=ledger,wallets={WALLET:'frank'},
                                 rpcs={WALLET:type('Provider',(),dict(endpoint=PRIMARY))()}))()
    health={}
    assert independent_tick(scanner,None,None,health,10000) is None and not health
    job=independent_tick(scanner,2,create(ledger,Source([row(4),row(2),row(1)])),health,10000)
    job.worker.join(2)
    independent_tick(scanner,2,job,health,10030)
    assert health['independent_recheck']['issues']=={'missing_both':1}
    scanner.rpcs[WALLET].endpoint=RPC
    assert independent_tick(scanner,2,None,health,10100) is None
    assert health['independent_recheck']['status']=='UNAVAILABLE'


def test_disputed_public_signature_cannot_disappear_on_retry(ledger):
    local(ledger.db,row(3))
    first=cycle(create(ledger,Source([row(4),row(2),row(1)])))
    next_check=cycle(create(ledger,Source([row(3),row(2),row(1)])),11000)
    assert first['issues']=={'missing_both':1,'local_only':1}
    assert next_check['status']=='RETRY_PENDING' and next_check['through_slot']==2
    assert next_check['issues']==first['issues']
    assert next_check['reason']=='PUBLIC_OVERLAP_CHANGED'


def test_restart_bad_download_and_cooldown_use_real_database_and_subprocess(ledger,tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path
    # No mocked scheduler, database, threads or wall-clock patch. Only the
    # independent RPC transport is replaced by a file of finalized pages.
    program = """
from pathlib import Path
import json, sys
from mission_agent.db.connection import connect
from mission_agent.frank.rpc import WALLET
from mission_agent.signals.independent_recheck import IndependentRecheck
class Download:
    def call(self, method, params):
        if method == 'getSlot':
            return 50
        return json.loads(Path('page.json').read_bytes())
db=connect('forward.sqlite')
job=IndependentRecheck(db,WALLET,2,'https://primary.example',rpc=Download())
now=int(sys.argv[1])
a=job.tick(now)
ran = job.worker is not None
if ran:
    job.worker.join(3)
    assert not job.worker.is_alive()
    a=job.tick(now)
print(json.dumps([ran, a]))
db.close()
"""
    def poll(now):
        output = subprocess.check_output([sys.executable,'-B','-c',program,str(now)],
            env=dict(os.environ,PYTHONPATH=str(Path(__file__).resolve().parents[1])),cwd=tmp_path)
        return json.loads(output)

    path=tmp_path/'page.json'
    path.write_text(json.dumps([row(3),row(2),row(1)]))
    ran,initial=poll(10000)
    assert ran and initial['issues']=={'missing_both':1}
    path.write_bytes(b'[{"signature":')
    ran,broken=poll(initial['next_retry_at'])
    assert ran and broken['status']=='RETRY_PENDING' and broken['through_slot']==3
    assert broken['issues']==initial['issues']
    path.write_text(json.dumps([row(4),row(3),row(2)]))
    assert poll(broken['next_retry_at']-1)==[False,broken]
    local(ledger.db,row(3))
    ran,resumed=poll(broken['next_retry_at'])
    assert ran and resumed['through_slot']==4 and resumed['issues']=={'missing_both':1}
    local(ledger.db,row(4))
    ran,ok=poll(resumed['next_retry_at'])
    assert ran and ok['status']=='MATCHED' and ok['new']==0 and not ok['issues']
    assert ledger.db.execute("SELECT count(*) FROM frank_reference WHERE first_issue='missing_both'").fetchone()[0]==2


def test_damaged_summary_does_not_destroy_durable_anchor_or_stop_next_poll(ledger):
    job=create(ledger,Source([row(3),row(2),row(1)]))
    first=cycle(job)
    ledger.db.execute("UPDATE frank_reference_state SET summary='{'")
    second=create(ledger,Source([row(4),row(3),row(2)]))
    pending = second.tick(10001)
    assert pending['status'] == 'RETRY_PENDING'
    assert pending['issues'] == {'missing_both': 1}
    result=cycle(second,first['next_retry_at'])
    assert result['through_slot']==4 and result['issues']=={'missing_both':2}


def test_same_slot_out_of_order_across_page_boundary_cannot_advance(ledger):
    local(ledger.db,row(3,2))
    result=cycle(create(ledger,Source([row(2)], [row(3,2),row(1)])))
    assert result['status']=='RETRY_PENDING' and result['through_slot']==2
    assert ledger.db.execute("SELECT count(*) FROM frank_reference").fetchone()[0]==0
    corrected=cycle(create(ledger,Source([row(3,2)], [row(2),row(1)])),result['next_retry_at'])
    assert corrected['status']=='MATCHED'
    assert corrected['reference']==2


def test_restart_then_failed_initialization_recovers_durable_gap(ledger):
    from scripts.frank_local_signal_service import independent_tick
    from types import SimpleNamespace

    first = cycle(create(ledger, Source([row(3), row(2), row(1)])))
    scanner = SimpleNamespace(ledger=ledger, wallets={WALLET: 'frank'},
                              rpcs={WALLET: SimpleNamespace(endpoint=RPC)})
    health = {}
    assert independent_tick(scanner, 2, None, health, 10100) is None
    failed = health['independent_recheck']
    assert failed['status'] == 'UNAVAILABLE'
    assert failed['issues'] == first['issues'] and failed['last_checked_at'] == 10000
    local(ledger.db, row(3))
    job = create(ledger, Source([row(3), row(2)]))
    independent_tick(scanner, 2, job, health, 10600)
    assert health['independent_recheck']['issues'] == first['issues']
    job.worker.join(3)
    independent_tick(scanner, 2, job, health, 10601)
    assert health['independent_recheck']['status'] == 'MATCHED'
    assert health['independent_recheck']['issues'] == {}


def test_partial_reference_and_failed_commit_cannot_clear_confirmed_gap(ledger):
    first = cycle(create(ledger, Source([row(3), row(2), row(1)])))
    local(ledger.db, row(3))
    local(ledger.db, row(4))
    partial = cycle(create(ledger, Source([row(3), row(2)])), 11000)
    assert partial['status'] == 'RETRY_PENDING'
    assert partial['issues'] == {'missing_both': 1, 'local_only': 1}
    assert partial['last_checked_at'] == first['last_checked_at']
    assert ledger.db.execute('SELECT issue FROM frank_reference WHERE slot=3').fetchone()[0] == 'missing_both'
    ledger.db.execute("""CREATE TRIGGER reject_match BEFORE UPDATE ON frank_reference_state
                         WHEN NEW.failures=0 BEGIN SELECT RAISE(ABORT, 'fixture'); END""")
    failed = cycle(create(ledger, Source([row(4), row(3), row(2)])), 12000)
    assert failed['status'] == 'RETRY_PENDING' and failed['issues'] == partial['issues']
    assert failed['last_checked_at'] == first['last_checked_at']
    ledger.db.execute('DROP TRIGGER reject_match')
    clean = cycle(create(ledger, Source([row(4), row(3), row(2)])), 13000)
    assert clean['status'] == 'MATCHED' and clean['issues'] == {}


@pytest.mark.parametrize('damage', [
    {'status': 'MATCHED', 'issues': {}}, {'last_checked_at': 'bad'},
    {'through_slot': True}, {'finalized_slot': None}, {'issues': 'bad'},
])
def test_invalid_summary_cannot_mask_open_receipts_on_restart(ledger, damage):
    first = cycle(create(ledger, Source([row(3), row(2), row(1)])))
    ledger.db.execute('UPDATE frank_reference_state SET summary=?', (json.dumps(dict(first, **damage)),))
    resumed = create(ledger, Source([row(3), row(2)]))
    pending = resumed.tick(10001)
    assert pending['status'] == 'RETRY_PENDING'
    assert pending['issues'] == {'missing_both': 1}
    local(ledger.db, row(3))
    assert cycle(resumed, 11000)['status'] == 'MATCHED'


def test_unsubstantiated_match_cannot_be_committed_or_replayed(ledger, monkeypatch):
    first = cycle(create(ledger, Source([row(3), row(2), row(1)])))
    ledger.db.execute("""UPDATE frank_reference_state SET summary='{"status":"MATCHED"}'""")
    job = create(ledger, Source([row(4), row(3), row(2)]))
    assert job.tick(10001)['status'] == 'RETRY_PENDING'
    bad = dict(first, status='MATCHED', issues={}, through_slot=4, last_checked_at=11000)
    monkeypatch.setattr(job, '_compare', lambda *_: bad)
    result = cycle(job, 11000)
    assert result['status'] == 'RETRY_PENDING' and result['issues'] == first['issues']
    assert job._state()['anchor'] == 3 and json.loads(job._state()['summary']) == result


def test_two_gaps_then_sqlite_failure_restart_and_progressive_repair(ledger, tmp_path):
    from types import SimpleNamespace
    from scripts.frank_local_signal_service import independent_tick
    from mission_agent.signals.scan_health import collection_gap

    health = {}
    scanner = SimpleNamespace(ledger=ledger)
    first = cycle(create(ledger, Source([row(4), row(3), row(2), row(1)])))
    assert first['issues'] == {'missing_both': 2}
    health['independent_recheck'] = first
    ledger.db.close()
    # Real sqlite3.ProgrammingError during the next read, followed by a new connection.
    independent_tick(scanner, 2, SimpleNamespace(tick=lambda _: ledger.db.execute('SELECT 1')), health, 10001)
    failed = health['independent_recheck']
    assert failed['status'] == 'UNAVAILABLE' and failed['issues'] == first['issues']
    assert failed['last_checked_at'] == 10000 and collection_gap(health) == 'REFERENCE_GAP'
    reopened = Ledger(tmp_path/'forward.sqlite')
    scanner.ledger = reopened
    try:
        health = {}
        job = create(reopened, Source([row(4), row(3)], [row(4), row(3)]))
        independent_tick(scanner, 2, job, health, 10100)
        assert health['independent_recheck'] == first
        for n, now, count in [(3, 10600, 1), (4, 11201, 0)]:
            local(reopened.db, row(n))
            independent_tick(scanner, 2, job, health, now)
            assert health['independent_recheck']['issues'] == {'missing_both': count+1}
            job.worker.join(3)
            independent_tick(scanner, 2, job, health, now+1)
            reference = health['independent_recheck']
            assert reference['last_checked_at'] == now+1
            assert reference['issues'] == ({'missing_both': count} if count else {})
            assert collection_gap(health, now=now+1) == ('REFERENCE_GAP' if count else None)
        assert reference['status'] == 'MATCHED'
        assert not reopened.db.execute('SELECT 1 FROM outbox').fetchall()
    finally:
        reopened.db.close()


def test_historical_mutations_reviewed_locally_during_rpc_failure_and_restart(ledger):
    db = ledger.db
    for n in range(3,8):
        local(db,row(n))
    initial = cycle(create(ledger, Source([row(n) for n in range(7,0,-1)])))
    assert initial['checked'] == initial['reference'] == 6
    db.execute('UPDATE signature_detections SET block_time=block_time+1 WHERE slot=2')
    db.execute('UPDATE signatures SET block_time=block_time+1 WHERE slot=3')
    db.execute("UPDATE signatures SET raw_hash=? WHERE slot=4", ('b'*64,))
    db.execute("UPDATE signature_detections SET state='RAW_PENDING' WHERE slot=5")
    issues = dict(ledger_metadata=1, detection_metadata=1, ledger_evidence=1, detection_not_durable=1)
    failure = cycle(create(ledger, Source(RPCFailure(429))), initial['next_retry_at'])
    assert failure['issues'] == issues and failure['status'] == 'RETRY_PENDING'
    assert failure['last_checked_at'] == initial['last_checked_at']
    source = Source([row(7),row(6)], [row(7),row(6)])
    job = create(ledger, source)
    assert job.tick(failure['next_retry_at']-1)['issues'] == issues
    damaged = cycle(job, failure['next_retry_at'])
    assert damaged['issues'] == issues and damaged['checked'] == 6
    assert damaged['reference'] == 1 and damaged['new'] == 0
    db.execute('UPDATE signature_detections SET block_time=block_time-1 WHERE slot=2')
    db.execute('UPDATE signatures SET block_time=block_time-1 WHERE slot=3')
    db.execute('UPDATE signatures SET raw_hash=? WHERE slot=4', ('c'*64,))
    db.execute("UPDATE signature_detections SET state='CLASSIFIED_DURABLE' WHERE slot=5")
    assert cycle(job,damaged['next_retry_at'])['status'] == 'MATCHED'
    assert source.before == [None, None]
    assert db.execute('SELECT count(*) FROM frank_reference WHERE first_issue IS NOT NULL').fetchone()[0] == 4
    assert not db.execute('SELECT 1 FROM outbox').fetchall()


def test_late_local_only_in_old_window_and_reused_signature_not_silently_accepted(ledger):
    local(ledger.db,row(6))
    cycle(create(ledger, Source([row(6),row(2),row(1)])))
    local(ledger.db,row(4),detection=False)
    job = create(ledger, Source([row(6),row(5)], [row(2,8),row(6),row(5)]))
    late = cycle(job,11000)
    assert late['status'] == 'RETRY_PENDING' and late['issues'] == {'local_only':1}
    changed = cycle(job,12000)
    assert changed['reason'] == 'PUBLIC_IDENTITY_CHANGED'
    assert changed['issues'] == late['issues'] and changed['through_slot'] == 6


def test_hung_download_expires_and_retries_without_accepting_late_response(ledger):
    from mission_agent.signals.independent_recheck import IDLE_TIMEOUT, saved_reference
    from mission_agent.signals.scan_health import collection_gap

    first = cycle(create(ledger, Source([row(3), row(2), row(1)])))
    release, blocked = threading.Event(), threading.Event()

    class Stalled(Source):
        def call(self, method, params):
            if method == 'getSlot' and not blocked.is_set():
                blocked.set()
                assert release.wait(5)
                return 99
            return super().call(method, params)

    src = Stalled([row(3),row(2)])
    job = create(ledger, src)
    start = first['next_retry_at']
    assert job.tick(start)['status'] == 'CHECKING'
    stuck = job.worker
    try:
        assert blocked.wait(2)
        assert job.tick(start+30)['issues'] == {'missing_both':1}
        timed_out = job.tick(start+IDLE_TIMEOUT)
        assert timed_out['reason'] == 'REFERENCE_TIMEOUT'
        assert timed_out['last_checked_at'] == first['last_checked_at']
        assert collection_gap(dict(independent_recheck=timed_out)) == 'REFERENCE_GAP'
        assert saved_reference(ledger.db,WALLET) == timed_out
        assert job.tick(timed_out['next_retry_at']-1) == timed_out
        local(ledger.db,row(3))
        recovered = cycle(job, timed_out['next_retry_at'])
        assert recovered['status'] == 'MATCHED' and recovered['finalized_slot'] == 50
    finally:
        release.set()
        stuck.join(2)
    assert src.before == [None]
    assert job.tick(recovered['next_retry_at']-1) == recovered
    assert saved_reference(ledger.db,WALLET) == recovered


def test_completed_download_left_unread_does_not_get_a_fresh_timestamp(ledger):
    from mission_agent.signals.independent_recheck import IDLE_TIMEOUT
    from mission_agent.signals.scan_health import collection_gap

    job = create(ledger, Source([row(3),row(2),row(1)]))
    assert job.tick(10000)['status'] == 'CHECKING'
    job.worker.join(2)
    assert not job.worker.is_alive()
    delayed = job.tick(10000+IDLE_TIMEOUT+1)
    assert delayed['reason'] == 'REFERENCE_TIMEOUT' and delayed['issues'] == {}
    assert 'last_checked_at' not in delayed
    assert collection_gap(dict(independent_recheck=delayed)) == 'REFERENCE_STALE'
    assert not ledger.db.execute('SELECT 1 FROM frank_reference').fetchall()
    resumed = create(ledger, Source([row(3),row(2),row(1)]))
    assert resumed.tick(delayed['next_retry_at']-1) == delayed
    result = cycle(resumed, delayed['next_retry_at'])
    assert result['issues'] == {'missing_both':1}


def test_long_multi_page_download_with_progress_not_cut_short(ledger):
    from mission_agent.signals.independent_recheck import IDLE_TIMEOUT

    ready = [threading.Event() for _ in range(3)]
    advance = [threading.Event() for _ in ready]

    class Slow(Source):
        def call(self, method, params):
            if method == 'getSignaturesForAddress':
                i = len(self.before)
                ready[i].set()
                assert advance[i].wait(5)
            return super().call(method,params)

    job = create(ledger, Slow([row(4)], [row(3)], [row(2),row(1)]))
    now = 10000
    job.tick(now)
    try:
        for i in range(len(advance)):
            assert ready[i].wait(2)
            now += IDLE_TIMEOUT-30
            assert job.tick(now)['status'] == 'CHECKING'
            advance[i].set()
        job.worker.join(2)
        result = job.tick(now+1)
        assert result['issues'] == {'missing_both':2} and result['checked'] == 3
    finally:
        for event in advance:
            event.set()


@pytest.mark.parametrize('status,field', [
    ('DIFFERENCES', 'last_checked_at'),
    ('RETRY_PENDING', 'last_checked_at'),
    ('RETRY_PENDING', 'finalized_slot'),
])
def test_impossible_prior_window_cannot_pin_a_recovered_scanner(ledger, status, field):
    """The next scheduled check cannot predate the previous completed comparison."""
    first = cycle(create(ledger, Source([row(3), row(2), row(1)])))
    broken = dict(first, status=status)
    broken[field] += 86400
    ledger.db.execute('UPDATE frank_reference_state SET summary=?', (json.dumps(broken),))
    restarted = create(ledger, Source([row(3), row(2)]))
    pending = restarted.tick(10001)
    assert pending['status'] == 'RETRY_PENDING' and pending['issues'] == {'missing_both': 1}
    local(ledger.db, row(3))
    result = cycle(restarted, first['next_retry_at'])
    assert result['status'] == 'MATCHED' and result['issues'] == {}
    assert result['last_checked_at'] == first['next_retry_at']
    assert result['through_slot'] == first['through_slot']
