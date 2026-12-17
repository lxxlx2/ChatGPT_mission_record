"""Exercise the service poll, real archive, SQLite, model, and gated delivery path."""
from types import SimpleNamespace
import time

import pytest

from mission_agent.frank.rpc import WALLET, RPCFailure
from mission_agent.signals.engine import Engine
from mission_agent.signals.policy import load_policy, USDC
from mission_agent.signals.scanner import Scanner
from mission_agent.signals.store import Ledger
from scripts.frank_local_signal_service import poll_model
from test_frank_fm import tx
from test_frank_v1 import POLICY


class Stream:
    def __init__(self):
        self.rows = [dict(signature='start', slot=100)]
        self.transactions = {}
        self.reads = []

    def trade(self, slot, before, delta, paid, **status):
        sig = 's' + str(slot)
        at = 500000 + (slot-101)*1200
        self.rows.insert(0, dict(signature=sig, slot=slot, blockTime=at, **status))
        raw = tx()
        raw.update(slot=slot, blockTime=at)
        raw['transaction']['signatures'] = [sig]
        for key, amt, amount in [('preTokenBalances', before, paid), ('postTokenBalances',before+delta,0)]:
            token, quote = raw['meta'][key]
            quote['mint'] = USDC
            for x, value in ((token, amt), (quote, amount*10**6)):
                x['uiTokenAmount'].update(amount=str(value),uiAmount=value/10**6)
        self.transactions[sig] = raw
        return sig

    def signatures(self, before=None):
        return self.rows if not before else []

    def transaction(self, sig):
        self.reads.append(sig)
        result = self.transactions.get(sig)
        if isinstance(result, Exception):
            raise result
        return result

    def finalized_clock(self):
        return dict(slot=200,block_time=self.rows[0]['blockTime']+31)


def service(root, source):
    ledger = Ledger(root/'forward.sqlite')
    if not ledger.cursor(WALLET):
        ledger.checkpoint(WALLET,'start',100)
    scanner = Scanner(ledger,{WALLET:'frank'},root/'raw',{WALLET:source},mode='LIVE',guarded=True)
    engine = Engine(ledger,load_policy(POLICY),dry_run=False)
    health = {}
    calls = []
    def run(now=None):
        return poll_model(scanner,scanner.wallets,engine,health,now=now,
                          categories=SimpleNamespace(refresh=lambda:calls.append('refresh')),keyless=True)
    return scanner,engine,health,calls,run


def test_full_poll_receipt_gap_restart_escalation_and_repair(tmp_path):
    source = Stream()
    first = source.trade(101,0,216,13100)
    source.trade(102,216,142,12400)
    source.trade(103,358,301,5100)
    control, standard, _, _, complete = service(tmp_path/'control',source)
    assert complete()
    expected = standard._state('frank','mint1')
    assert expected['current_raw']=='659'
    assert standard.db.execute('SELECT count(*) FROM signals').fetchone()[0] > 0
    standard.db.close()
    saved = source.transactions.pop(first)
    sc,engine,health,_,poll = service(tmp_path/'trial',source)
    assert poll() is None
    assert health['status']=='MODEL_WAITING' and health['model_blocking_gaps']==1
    assert sc.ledger.cursor(WALLET)['slot']==103 and health['new_signatures']==2
    assert health['model_unprocessed']==2
    assert engine._state('frank','mint1') is None
    engine.db.close()
    sc,engine,health,calls,poll = service(tmp_path/'trial',source)
    source.rows = source.rows[:1] + source.rows[-1:]  # vanished from list
    source.transactions[first] = RPCFailure('TIMEOUT_OR_NETWORK')
    assert poll(time.time()+181) is None
    assert health['status']=='MODEL_BLOCKED' and health['raw_attempts']==2
    assert health['next_retry_at'] > time.time()
    source.transactions[first] = saved
    assert poll() and health['model_status']=='CURRENT'
    assert health['model_recovered']==3 and health['raw_pending']==0
    assert engine._state('frank','mint1') == expected
    assert poll() and health['model_recovered']==0
    assert len(calls)==3
    for table in ('outbox','email_content','signals'):
        assert not engine.db.execute('SELECT * FROM '+table).fetchall()
    assert source.reads[-2:]==[first,first]
    engine.db.close()


@pytest.mark.parametrize('status,failed', [
    ({'err':{'InstructionError':[2,{'Custom':123}]},'confirmationStatus':'finalized'}, True),
    ({'err':{'InstructionError':[1,'InsufficientFunds']},'confirmationStatus':'processed'},False),
    ({'err':{},'confirmationStatus':'finalized'},False),
    ({'err':{'InstructionError':[3,'Invented']},'confirmationStatus':'finalized'},False),
    ({'confirmationStatus':'finalized'},False),
    ({'err':None,'confirmationStatus':'finalized'},False),
])
def test_unavailable_raw_failure_proof(tmp_path,status,failed):
    src = Stream()
    sig=src.trade(105,0,134,21,**status)
    src.trade(107,0,29,50)
    del src.transactions[sig]
    sc,eng,health,_,poll=service(tmp_path,src)
    assert bool(poll())==failed
    assert health['finalized_failed_pending']==int(failed)
    assert health['raw_pending']==1
    assert health['model_blocking_gaps']==int(not failed)
    assert sc.ledger.cursor(WALLET)['slot']==107
    if failed:
        assert eng._state('frank','mint1')['current_raw']=='29'
    eng.db.close()


def test_no_progress_after_incomplete_list_and_conflicting_status(tmp_path):
    src=Stream()
    src.trade(108,0,17,103,err='AccountInUse',confirmationStatus='finalized')
    sc,eng,health,calls,poll=service(tmp_path,src)
    with pytest.raises(RuntimeError,match='WALLET_BATCH_INCOMPLETE'):
        poll()
    assert eng.db.execute("SELECT chain_state FROM scanner_receipts").fetchone()[0]=='CONFLICT'
    src.rows.pop()
    with pytest.raises(RuntimeError,match='WALLET_BATCH_INCOMPLETE'):
        poll()
    assert sc.ledger.cursor(WALLET)['slot']==100 and health['model_status']=='WINDOW_UNKNOWN'
    assert len(calls)==2
    assert eng.db.execute("SELECT count(*) FROM v1_seen").fetchone()[0]==0
    eng.db.close()


def test_interruption_after_single_receipt_miss_does_not_emit_on_restart(tmp_path):
    src=Stream()
    sig=src.trade(101,0,74,13900)
    src.trade(102,74,32,12600)
    src.trade(103,106,19,5880)
    raw=src.transactions.pop(sig)
    sc,eng,_,_,_=service(tmp_path,src)
    assert sc.cycle(WALLET)['raw_pending']==1
    eng.db.close()  # Service died before engine drain
    src.transactions[sig]=raw
    _,eng,h,_,poll=service(tmp_path,src)
    assert poll() and h['model_recovered']==3
    assert eng._state('frank','mint1')['current_raw']=='125'
    assert eng.db.execute('SELECT count(*) FROM outbox').fetchone()[0]==0
    eng.db.close()


def test_delayed_window_checks_prior_slot_tail_once_and_restarts_after_incomplete_page(tmp_path):
    from mission_agent.signals import scanner_recheck
    src = Stream()
    # An earlier committed row, a late sibling, and a later head. The
    # public view initially omits one already committed signature.
    anchor=src.trade(101,0,10,1,confirmationStatus='finalized',err=None)
    sc,engine,h,_,poll=service(tmp_path,src)
    assert poll()
    # Model a first installation whose bootstrap cursor was already indexed.
    db=engine.db
    db.execute("UPDATE scanner_rechecks SET signature=?,slot=101",(anchor,))
    missing=src.trade(102,10,20,1,confirmationStatus='finalized',err=None)
    hidden=src.rows.pop(0)
    middle=src.trade(103,30,15,1,confirmationStatus='finalized',err=None)
    high=src.trade(104,45,20,1,confirmationStatus='finalized',err=None)
    assert poll()
    assert h['signature_rechecks'][0]['status']=='WAITING'
    moment=int(time.time())+2000
    pages=[]
    a,b,c,seed=src.rows
    sibling={**c,'signature':'later-sibling'}
    def partial(before=None,limit=None):
        pages.append(before)
        return {None:[a,hidden],missing:[c,seed]}[before]
    src.signatures=partial
    assert scanner_recheck.check(sc,WALLET,moment)['status']=='RETRY_PENDING'
    assert db.execute("SELECT slot FROM scanner_rechecks").fetchone()[0]==101
    assert not db.execute("SELECT 1 FROM signature_detections WHERE signature=?",(missing,)).fetchone()
    db.close()
    sc,engine,_,_,_=service(tmp_path,src)
    db=engine.db
    assert scanner_recheck.check(sc,WALLET,moment+1)['status']=='RETRY_PENDING'
    assert pages==[None,missing]
    def complete(before=None,limit=None):
        pages.append(before)
        return {None:[a,b],middle:[hidden,c],anchor:[sibling,seed]}[before]
    src.signatures=complete
    assert scanner_recheck.check(sc,WALLET,moment+130)==dict(status='CHECKED',through_slot=104,discovered=2)
    assert scanner_recheck.check(sc,WALLET,moment+9000)['status']=='WAITING'
    assert pages[2:]==[None,middle,anchor]
    assert sc.ledger.cursor(WALLET)['signature']==high
    assert set(r[0] for r in db.execute("SELECT signature FROM signature_detections WHERE state='RAW_PENDING'"))=={missing,'later-sibling'}
    db.close()
