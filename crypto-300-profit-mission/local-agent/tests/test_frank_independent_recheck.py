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
    assert second.tick(10001)['status']=='RETRY_PENDING'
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
