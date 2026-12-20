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
