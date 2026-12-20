"""The negative-only historical window must fail closed on conflicting receipts."""
import gzip
import hashlib
import json
from pathlib import Path
import sqlite3

import pytest

from mission_agent.meme.holder_ranks import _b58
from mission_agent.signals.policy import POLICY_SHA256
from mission_agent.signals.reconciliation import ReconciliationError, reconcile_snapshot
from test_frank_archive_receipt import original, SIG, AT, WALLET
from test_frank_rebuild_buys import config, AS_OF


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(',',':')).encode()


def fixture(tmp, edit=None):
    tx=dict(original(),transactionIndex=5)
    if edit:
        edit(tx)
    raw=encode(tx)
    (tmp/(SIG+'.json.gz')).write_bytes(gzip.compress(raw))
    def item(i):
        return dict(signature=SIG if i==18 else _b58(bytes([i])*64), slot=i,
                    blockTime=AT+i-18,err=None,transactionIndex=5,confirmationStatus='finalized')
    page=tmp/'page.json'
    page.write_bytes(encode(dict(id=1,jsonrpc='2.0',result=[item(19),item(18),item(17)])))
    evidence=dict(index=1, signature_sha256=sha(SIG.encode()), raw_sha256=sha(raw),slot=18,
                  block_time=AT,reason='MINT_IN',expected_classification='PASSIVE_TRANSFER',
                  active_market_exchange=False,expected_signals=[],expected_local=False,expected_email=False)
    event=dict(signature=SIG,slot=18,block_time=AT,raw_sha256=sha(raw),classification='PASSIVE_TRANSFER',
               expected_frank_buy=False,expected_signals=[],expected_email=False,expected_local=False,
               expectation_sha256=sha(encode(evidence)),proof_kind='MINT_IN')
    ref=dict(schema_version=1,chain='solana',commitment='finalized',complete=True,
             wallet=WALLET,person_id='frank',start_slot=18,end_slot=18,finalized_through_slot=19,
             capture_sha256=sha(page.read_bytes()),policy_sha256=POLICY_SHA256,
             proof_mode='FRANK_NONTRADE_V1',source_id='publicnode_solana',transactions=[event])
    return ref,page


def test_unknown_classification_needs_bound_replay_and_preserves_original(tmp_path):
    from mission_agent.signals.nontrade_window import verify_reference
    ref,page=fixture(tmp_path)
    assert verify_reference(ref,page,tmp_path)=={'MINT_IN':1}
    (tmp_path/(SIG+'.json.gz')).write_bytes(b'broken')
    with pytest.raises(ReconciliationError):
        verify_reference(ref,page,tmp_path)


@pytest.mark.parametrize('case',['signer','payment','no_authority','other_owner','amount',
                                  'duplicate_credit','tx_index','tx_time','tx_err','account_debit',
                                  'malformed_amount','extra_leg','inner_gap'])
def test_negative_classifier_checks_raw_even_if_resealed(tmp_path,case):
    from mission_agent.signals.nontrade_window import verify_reference
    def alter(t):
        msg=t['transaction']['message']
        i=msg['instructions'][0]['parsed']['info']
        m=t['meta']
        if case=='signer': msg['accountKeys'][2]['signer']=True
        if case=='payment': m['postBalances'][2]-=1
        if case=='no_authority': i['mintAuthority']=WALLET
        if case=='other_owner': m['postTokenBalances'][0]['owner']=i['mintAuthority']
        if case=='amount': i['tokenAmount']['amount']='1'
        if case=='duplicate_credit': msg['instructions']*=2
        if case=='tx_index': t['transactionIndex']=6
        if case=='tx_time': t['blockTime']+=1
        if case=='tx_err': m['err']='AccountInUse'
        if case=='account_debit': m['preTokenBalances'][0]['uiTokenAmount']['amount']='3000000'
        if case=='malformed_amount': i['tokenAmount']['amount']=True
        if case=='extra_leg': m['innerInstructions']=[dict(index=0,instructions=[
            dict(programId=msg['instructions'][0]['programId'],
                 parsed=dict(type='transfer',info=dict(source=i['account'],authority=i['mintAuthority'])))])]
        if case=='inner_gap': m['innerInstructions']=None
    ref,page=fixture(tmp_path,alter)
    with pytest.raises(ReconciliationError):
        verify_reference(ref,page,tmp_path)


@pytest.mark.parametrize('case',['policy','missing_boundary','hidden_signature','duplicate','raw_hash',
                                  'signals','email','local','hash','proof','capture','classification','buy'])
def test_wrong_denominator_or_forced_empty_expectation_rejected(tmp_path,case):
    from mission_agent.signals.nontrade_window import verify_reference
    ref,page=fixture(tmp_path)
    event=ref['transactions'][0]
    data=json.loads(page.read_bytes())
    if case=='policy': ref['policy_sha256']='a'*64
    if case=='missing_boundary': data['result'].pop()
    if case=='hidden_signature': data['result'].insert(1,dict(data['result'][1],
        signature=_b58(b'a'*64),transactionIndex=6))
    if case=='duplicate': data['result'].insert(1,data['result'][1])
    if case=='raw_hash': event['raw_sha256']='a'*64
    if case=='email': event['expected_email']=True
    if case=='local': event['expected_local']=True
    if case=='signals': event['expected_signals']=[dict(type='FRANK_ACCUMULATION_SIGNAL',channels=['local'])]
    if case=='hash': event['expectation_sha256']='b'*64
    if case=='proof': event['proof_kind']='EMPTY_ATA'
    if case=='classification': event['classification']='ACTIVE_TRADE'
    if case=='buy': event['expected_frank_buy']=WALLET
    page.write_bytes(encode(data))
    if case!='capture': ref['capture_sha256']=sha(page.read_bytes())
    else: page.write_bytes(page.read_bytes()+b' ')
    with pytest.raises(ReconciliationError):
        verify_reference(ref,page,tmp_path)


def test_strict_reference_cannot_run_as_unsigned_legacy(tmp_path):
    ref,_=fixture(tmp_path)
    file=tmp_path/'ref.json'
    file.write_bytes(encode(ref))
    db=tmp_path/'ledger.sqlite'
    with sqlite3.connect(db) as c:
        c.executescript('CREATE TABLE signatures(wallet,signature,slot);CREATE TABLE cursors(wallet,slot);')
    with pytest.raises(ReconciliationError,match='NEGATIVE_WINDOW'):
        reconcile_snapshot(db,sha(db.read_bytes()),file,sha(file.read_bytes()),scanner_source_id='primary')


def run_snapshot(tmp_path, fault):
    from mission_agent.signals.classifier import classify
    ref,page=fixture(tmp_path)
    tx=json.loads(gzip.decompress((tmp_path/(SIG+'.json.gz')).read_bytes()))
    body=classify(SIG,tx,WALLET)
    assert body['classification']=='UNKNOWN_NEEDS_REVIEW'
    body.update(person_id='frank',signal_ids=[])
    cfg=tmp_path/'qual.json'
    config(cfg)
    raw_hash=ref['transactions'][0]['raw_sha256']
    path=tmp_path/'snapshot.sqlite'
    db=sqlite3.connect(path)
    db.executescript('''
        CREATE TABLE cursors(wallet,slot);
        CREATE TABLE v1_seen(wallet,signature);
        CREATE TABLE v1_meta(key,value);
        CREATE TABLE signature_detections(wallet,signature,person_id,slot,block_time,seen_at,state);
        CREATE TABLE signatures(wallet,signature,person_id,slot,block_time,raw_hash,body,alert_state,seen_at);
        CREATE TABLE trades(wallet,signature,side,mint,body);
        CREATE TABLE signals(signal_id,person_id,signal_type,stage,content_hash,body);
        CREATE TABLE outbox(signal_id,channel,status);
        CREATE TABLE email_content(signal_id);
        CREATE TABLE gmail_delivery(signal_id,message_type,delivery_mode);
        CREATE TABLE v1_evaluations(signature,person_id,body);
    ''')
    db.execute('INSERT INTO cursors VALUES(?,100)',(WALLET,))
    db.execute('INSERT INTO v1_seen VALUES(?,?)',(WALLET,SIG))
    db.execute("INSERT INTO v1_meta VALUES('policy_hash',?)",(POLICY_SHA256,))
    db.execute("INSERT INTO signature_detections VALUES(?,?,'frank',18,?,?,'CLASSIFIED_DURABLE')",
               (WALLET,SIG,AT,AT+5))
    if fault == 'authority':
        body['frank_is_authority'] = True
    if fault == 'digest':
        body['evidence']['evidence_sha256'] = 'b' * 64
    if fault in ('wallet_is_signer', 'wallet_is_fee_payer', 'wallet_authority'):
        from mission_agent.hashing import digest
        ev = body['evidence']
        target = ev['classification_evidence'] if fault == 'wallet_authority' else ev
        target[fault] = True
        ev.pop('evidence_sha256')
        ev['evidence_sha256'] = digest(ev)
    if fault=='active':
        body['classification']='ACTIVE_TRADE'
    if fault=='extra_leg':
        body['trade_legs']=[{'direction':'SELL'}]
    if fault=='raw':
        raw_hash='c'*64
    db.execute("INSERT INTO signatures VALUES(?,?,'frank',18,?,?,?,'NO',?)",
               (WALLET,SIG,AT,raw_hash,json.dumps(body),AT+5))
    errors={
        'pending':"UPDATE signature_detections SET state='RAW_PENDING'",
        'time':"UPDATE signature_detections SET block_time=123",
        'email':"INSERT INTO gmail_delivery VALUES('orphan','FRANK_MULTIPLE_SIGNAL','LIVE')",
        'dropped':"DROP TABLE email_content",
        'policy':"UPDATE v1_meta SET value='"+'e'*64+"'",
        'trade':"INSERT INTO trades SELECT wallet,signature,'SELL','other','{}' FROM signatures",
    }
    if fault in errors:
        db.execute(errors[fault])
    db.commit()
    db.close()
    source=tmp_path/'reference.json'
    source.write_bytes(encode(ref))
    original_sha=sha(path.read_bytes())
    result=reconcile_snapshot(path,original_sha,source,sha(source.read_bytes()),
        scanner_source_id='primary',buy_archive_root=tmp_path,negative_window_page=page,
        buy_qualifications=(cfg,sha(cfg.read_bytes()),AS_OF))
    assert sha(path.read_bytes())==original_sha
    return result


def test_resolved_label_is_separate_from_frozen_classification(tmp_path):
    report=run_snapshot(tmp_path,None)
    assert report['status']==report['negative_window']['status']=='MATCHED_WITHIN_SUPPLIED_WINDOW'
    assert report['stages']['classification']['MATCH']==1
    assert report['negative_window']['recorded_unknown']==1
    assert report['negative_window']['archive_resolved']==1
    assert report['negative_window']['notifications']['MATCH']==1
    row=report['rows'][0]
    assert row['stored_classification']=='UNKNOWN_NEEDS_REVIEW'
    assert row['stages']['classification']['reason']=='BOUND_THIRD_PARTY_MINT_CREDIT'
    assert row['notification_audit']['delivery_count']==0


@pytest.mark.parametrize('fault',['active','extra_leg','raw','pending','time','email','dropped','policy','trade'])
def test_incomplete_or_contradictory_ledger_still_blocks(tmp_path,fault):
    result=run_snapshot(tmp_path,fault)
    assert result['status']==result['negative_window']['status']
    assert result['status'] in ('GAPS','PARTIAL')


@pytest.mark.parametrize('fault', ['authority', 'wallet_is_signer', 'wallet_is_fee_payer', 'wallet_authority', 'digest'])
def test_recorded_evidence_must_not_contradict_passive_credit(tmp_path, fault):
    report = run_snapshot(tmp_path, fault)
    assert report['status'] == 'GAPS'
    assert report['stages']['classification']['CONFLICT'] == 1
