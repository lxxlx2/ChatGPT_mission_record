"""Generated, archived Solana transactions through the real scanner and V1 SQLite engine."""
import json
from pathlib import Path
import sqlite3

import pytest

from mission_agent.frank.rpc import WALLET
from mission_agent.signals.engine import Engine
from mission_agent.signals.policy import load_policy, USDC
from mission_agent.signals.scanner import Scanner
from mission_agent.signals.store import Ledger
from test_frank_fm import tx
from test_frank_v1 import POLICY


class Harness:
    def __init__(self, root):
        self.ledger = Ledger(root / 'isolated.sqlite')
        self.scanner = Scanner(self.ledger, {WALLET:'frank','other':'frank'},
                               root / 'raw', {WALLET:self,'other':self}, mode='LIVE')
        self.db = self.ledger.db
        self.engine = Engine(self.ledger,load_policy(POLICY),dry_run=False)
        self.drain = self.engine.drain_guarded
        self.records = {}

    def transaction(self, sig):
        return self.records.pop(sig)

    def pending(self, sig, slot, at, wallet=WALLET):
        self.db.execute("""INSERT OR IGNORE INTO signature_detections
            (wallet,signature,person_id,slot,block_time,seen_at,state) VALUES(?,?,'frank',?,?,1,'RAW_PENDING')""",
            (wallet,sig,slot,at))

    def capture(self, sig, slot, at, delta, quote, *, before=0, late=False, wallet=WALLET, mint='alpha', ata='ata'):
        raw = json.loads(json.dumps(tx()).replace(WALLET,wallet))
        raw.update(slot=slot,blockTime=at)
        raw['transaction']['signatures'] = [sig]
        raw['transaction']['message']['accountKeys'][1]['pubkey'] = ata
        for name, amount, paid in [('preTokenBalances',before,quote if delta>0 else 0),
                                   ('postTokenBalances',before+delta,quote if delta<0 else 0)]:
            token, stable = raw['meta'][name]
            token['mint'], stable['mint'] = mint, USDC
            for balance,n in [(token,amount),(stable,paid*10**6)]:
                balance['uiTokenAmount'].update(amount=str(n),uiAmount=n/10**6)
        self.records[sig] = raw
        self.pending(sig,slot,at,wallet)
        self.scanner._capture(wallet,dict(slot=slot,blockTime=at,signature=sig),late=late)
        return sig

    def state(self, mint='alpha'):
        return self.engine._state('frank',mint)

    def rows(self,table):
        return sorted(tuple(r) for r in self.db.execute('SELECT * FROM '+table))

    def immutable(self):
        return [self.rows(t) for t in ('signatures','signals','outbox','email_content')]

    def model(self):
        evaluations = []
        for *identity,body in self.rows('v1_evaluations'):
            result = json.loads(body)
            result.pop('signal_ids')  # Deliberately compare eligibility independently of delivery.
            evaluations.append((identity,result))
        return self.rows('v1_states'),self.rows('v1_episodes'),evaluations,self.clock()

    def clock(self):
        return dict(self.rows('v1_meta')).get('last_time')


def test_missing_first_buy_reopened_and_restored_matches_baseline_without_mail(tmp_path):
    ordered = [('left',200,403000,111,12900), ('middle',203,404220,136,12800), ('right',215,405870,142,4700)]
    control = Harness(tmp_path/'complete')
    for item in ordered:
        control.capture(*item)
    control.engine.drain(until=409900)
    assert len(control.rows('signals'))==2 and len(control.rows('outbox'))==3
    trial = Harness(tmp_path/'trial')
    trial.pending(*ordered[0][:3])
    for item in ordered[1:]:
        trial.capture(*item)
    status = trial.drain(until=406000)
    assert status['status']=='RAW_PENDING' and status['safe_until']==402999
    assert trial.state() is None and trial.rows('v1_seen')==[]
    trial.db.close()
    trial = Harness(tmp_path/'trial')
    assert trial.drain(until=427000)['status']=='RAW_PENDING'
    assert trial.state() is None and not trial.rows('signals')
    trial.capture(*ordered[0],late=True)
    before = trial.immutable()
    assert trial.drain(until=409900)['recovered']==3
    assert trial.model()==control.model()
    assert trial.state()['current_raw']=='389'
    assert trial.drain(until=419900)['processed']==0
    assert trial.immutable()==before and len(trial.rows('v1_recovered_stages'))==2


def test_guard_fences_same_slot_and_timestamp_across_wallets_then_allows_new_qualification(tmp_path):
    h = Harness(tmp_path)
    h.capture('earliest',300,512800,83,12900)
    h.pending('cross',306,513001,wallet='other')
    h.capture('same-time',305,513001,96,12900,before=83)
    h.capture('same-slot',306,513001,32,370,wallet=WALLET,mint='gamma')
    h.pending('later',309,513500)
    status = h.drain(until=530000)
    assert status['raw_pending']==2 and status['safe_until']==513000
    assert h.rows('v1_seen')==[(WALLET,'earliest')] and h.state('gamma') is None
    assert h.state()['current_raw']=='83'
    h.capture('cross',306,513001,132,12222,wallet='other',mint='beta',late=True)
    assert h.drain(until=530000)['raw_pending']==1
    assert h.state('gamma')['current_raw']=='32' and h.state('beta')['current_raw']=='132'
    assert not h.rows('outbox')
    h.capture('later',309,513500,87,100,late=True,mint='epsilon')
    h.capture('new',315,514006,42,14001,wallet='other',mint='beta',before=132)
    assert h.drain(until=514008)['status']=='CURRENT'
    assert [json.loads(t[-1])['triggering_signature'] for t in h.rows('signals')]==['new']
    assert len(h.rows('outbox'))==1 and h.rows('outbox')[0][1]=='local'


def test_unknown_time_conflict_wrong_slot_and_failed_receipt(tmp_path):
    h = Harness(tmp_path)
    h.pending('unseen',401,None)
    h.capture('subsequent',403,620250,99,1000)
    assert h.drain(until=625000)['safe_until'] is None
    assert h.clock() is None and h.state() is None
    h.db.execute("""CREATE TABLE IF NOT EXISTS scanner_receipts(wallet TEXT,signature TEXT,slot INTEGER,
                 chain_state TEXT,attempts INTEGER,last_attempt REAL,PRIMARY KEY(wallet,signature))""")
    for slot, chain_state in [(400,'FAILED'),(401,'CONFLICT'),(401,'SUCCESS')]:
        h.db.execute("""INSERT OR REPLACE INTO scanner_receipts(wallet,signature,slot,chain_state,attempts,last_attempt)
                    VALUES(?,'unseen',?,?,1,2)""",(WALLET,slot,chain_state))
        assert h.drain(until=625000)['status']=='RAW_PENDING'
    h.db.execute("UPDATE scanner_receipts SET chain_state='FAILED' WHERE signature='unseen'")
    assert h.drain(until=625000)['status']=='CURRENT'
    assert h.state()['current_raw']=='99' and h.rows('v1_seen')==[(WALLET,'subsequent')]


def test_earlier_exit_rewinds_legacy_seen_event_and_preserves_delivery_records(tmp_path):
    h = Harness(tmp_path/'old')
    control = Harness(tmp_path/'ordered')
    first = [('from',501,801000,81,13500),('add',504,802360,99,13501),('prior',506,803850,31,5000)]
    for item in first:
        for db in (h,control):
            db.capture(*item)
    h.capture('other-mint',508,804010,20,20,mint='stable')
    control.capture('other-mint',508,804010,20,20,mint='stable')
    control.capture('close',509,804200,-211,32000,before=211)
    for db in (h,control):
        db.capture('reentry',511,804600,43,13450)
        db.engine.drain(until=807500)
    assert len(h.rows('email_content'))==1
    h.capture('close',509,804200,-211,32000,before=211,late=True)
    h.engine.drain()  # A pre-upgrade run marked this quarantined trade seen.
    before = h.immutable()
    assert h.state()['current_raw']=='254'
    assert h.drain(until=807500)['recovered']==1
    assert h.state()['current_raw']=='43' and h.model()==control.model()
    assert h.immutable()==before
    assert all(row[2]=='alpha' for row in h.rows('v1_superseded_evaluations'))
    assert not h.drain(until=807500)['recovered']
    h.capture('forward',515,807600,20,13001,before=43)
    h.drain(until=807601)
    assert len(h.rows('signals'))==3
    assert h.rows('email_content')==before[-1]


def test_same_slot_reordered_only_with_unique_bound_account_proof(tmp_path):
    h = Harness(tmp_path)
    h.capture('a-final',600,902400,213,2250,before=160)
    h.drain(until=903300)
    h.capture('z-first',600,902400,160,1350,late=True)
    assert h.drain(until=903300)['recovered']==1
    assert [e['signature'] for e in h.state()['events']]==['z-first','a-final']
    h.capture('independent',600,902400,175,1150,before=373,late=True,ata='second-account')
    before = h.model()
    assert h.drain(until=905000)['reason']=='SAME_SLOT_ACCOUNT_UNKNOWN'
    assert h.model()==before and len(h.rows('v1_seen'))==2


def test_same_slot_cross_wallet_no_assumed_order(tmp_path):
    h = Harness(tmp_path)
    h.capture('purchase',710,921050,69,1000)
    h.capture('sale',710,921050,-69,1030,before=69,wallet='other')
    assert h.drain(until=921400)['reason']=='SAME_SLOT_WALLET_ORDER_UNKNOWN'
    assert not h.rows('v1_seen') and not h.rows('signals')


def test_reconstruction_corrupt_raw_interrupted_commit_and_retry(tmp_path):
    h = Harness(tmp_path)
    h.capture('post',803,955100,170,13100)
    h.engine.drain(until=956700)
    h.capture('pre',801,954080,87,14100,late=True)
    path = Path(h.db.execute("SELECT raw_reference FROM signatures WHERE signature='pre'").fetchone()[0])
    saved = path.read_bytes()
    path.write_bytes(b'interrupted')
    before = h.model(),h.immutable()
    assert h.drain(until=956700)['reason']=='RECOVERY_RAW_UNAVAILABLE'
    assert (h.model(),h.immutable())==before
    path.write_bytes(saved)
    h.db.execute("""CREATE TRIGGER simulated_abort BEFORE INSERT ON v1_recovered_late
        BEGIN SELECT RAISE(ABORT,'power loss'); END""")
    with pytest.raises(sqlite3.IntegrityError,match='power loss'):
        h.drain(until=956700)
    assert (h.model(),h.immutable())==before and not h.rows('v1_superseded_evaluations')
    h.db.close()
    h = Harness(tmp_path)
    h.db.execute("DROP TRIGGER simulated_abort")
    assert h.drain(until=956700)['recovered']==1 and h.state()['current_raw']=='257'
    assert not h.rows('signals') and not h.rows('outbox')
