"""Historical association/closure needs transaction-bound source evidence."""
import copy
import pytest
from mission_agent.meme.historical_accounts import observe_token_accounts,HistoricalAccountEvidenceError
from mission_agent.meme.wallet_pnl_evidence import wallet_movement
from test_meme_holder_ranks import key,MINT,P

OWNER=key(301);OTHER=key(302);ACCOUNT=key(600);SIG='fixture-transaction'


def tx(*,post=True,close=False):
    row={'accountIndex':1,'mint':MINT,'owner':OWNER,'programId':P,
         'uiTokenAmount':{'amount':'10','decimals':0}}
    value={'slot':100,'blockTime':1000,'transaction':{'signatures':[SIG],
        'message':{'accountKeys':[{'pubkey':OWNER,'source':'transaction'},{'pubkey':ACCOUNT,'source':'lookupTable'},{'pubkey':P,'source':'transaction'}],
                   'instructions':[]}},
        'meta':{'err':None,'preTokenBalances':[row],'postTokenBalances':[copy.deepcopy(row)] if post else [],
                'preBalances':[100,2039280,1],'postBalances':[100,2039280 if post else 0,1],'innerInstructions':[]}}
    if close:value['transaction']['message']['instructions']=[{'programId':P,'parsed':{'type':'closeAccount','info':{'account':ACCOUNT,'owner':OTHER,'destination':OTHER}}}]
    return value


def observe(value):return observe_token_accounts(value,SIG,MINT,OWNER,0)


def test_pre_and_post_balances_preserve_transaction_owner_and_source_hash():
    rows=observe(tx())
    assert [r['balance_phase'] for r in rows]==['pre','post']
    assert all(r['owner']==OWNER and r['account']==ACCOUNT and r['raw']=='10' for r in rows)
    assert all(r['slot']==100 and r['signature']==SIG and len(r['response_sha256'])==64 for r in rows)
    assert all(r['closure_at_transaction_end']=='NOT_PROVEN' for r in rows)


def test_absent_post_balance_alone_does_not_prove_closure():
    assert observe(tx(post=False))[0]['closure_at_transaction_end']=='NOT_PROVEN'


@pytest.mark.parametrize('scope,native,other_flow_group,unresolved', [
    ('inner', '-8', None, True),
    ('inner', '0', 2, True),
    ('inner', '0', 1, False),
    ('inner', '0', None, False),
    ('outer', '-8', None, False),
])
def test_ambiguous_exchange_gap_requires_target_cpi_and_opposing_wallet_movement(
    scope, native, other_flow_group, unresolved,
):
    value=tx()
    value['meta']['postTokenBalances'][0]['uiTokenAmount']['amount']='15'
    flows=[{'mint':MINT,'direction':'IN','scope':scope,'outer_index':2}]
    if other_flow_group is not None:
        flows.append({'mint':OTHER,'direction':'OUT','scope':'inner','outer_index':other_flow_group})
    event={'classification':'PASSIVE_TRANSFER','evidence':{
        'classification_evidence':{'dex_program_interaction':True,'swap_instruction_evidence':True},
        'wallet_token_transfer_flows':flows,'fee_adjusted_SOL_delta_lamports':native,
    }}
    movement=wallet_movement(value,SIG,100,OWNER,MINT,0,event,{})
    assert movement['unresolved'] is unresolved
    assert movement['side'] is movement['quote'] is None
    legacy=wallet_movement(value,SIG,100,OWNER,MINT,0,event,{},flag_ambiguous_passive=False)
    assert legacy['unresolved'] is False


def test_successful_token_close_with_zero_end_lamports_proves_only_that_transaction_end():
    row=observe(tx(post=False,close=True))[0]
    assert row['closure_at_transaction_end']=='CONFIRMED_CLOSED_AT_TRANSACTION_END'
    assert row['balance_phase']=='pre'
    assert 'current_owner' not in row and 'currently_closed' not in row


@pytest.mark.parametrize('mutation',['wrong_program','mismatched_token_program','nonzero_end','missing_lamports','post_recreated','wrong_account'])
def test_close_instruction_without_matching_end_state_is_not_confirmed(mutation):
    value=tx(post=False,close=True)
    ix=value['transaction']['message']['instructions'][0]
    if mutation=='wrong_program':ix['programId']=OWNER
    elif mutation=='mismatched_token_program':ix['programId']='TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb'
    elif mutation=='nonzero_end':value['meta']['postBalances'][1]=1
    elif mutation=='missing_lamports':value['meta'].pop('postBalances')
    elif mutation=='post_recreated':value['meta']['postTokenBalances']=copy.deepcopy(value['meta']['preTokenBalances'])
    elif mutation=='wrong_account':ix['parsed']['info']['account']=OWNER
    assert observe(value)[0]['closure_at_transaction_end']=='NOT_PROVEN'


def test_owner_change_is_not_merged_into_lifetime_ownership():
    value=tx();value['meta']['postTokenBalances'][0]['owner']=OTHER
    assert [r['balance_phase'] for r in observe(value)]==['pre']
    rows=observe_token_accounts(value,SIG,MINT,OTHER,0)
    assert [r['balance_phase'] for r in rows]==['post']


@pytest.mark.parametrize('mutation',['failed','missing_err','wrong_signature','missing_slot','bool_index','negative_index','out_of_range','wrong_decimals','invalid_amount','missing_owner','duplicate_row','ambiguous_lookup'])
def test_invalid_or_ambiguous_context_never_yields_verified_association(mutation):
    value=tx();row=value['meta']['preTokenBalances'][0]
    if mutation=='failed':value['meta']['err']={'InstructionError':[0,'Custom']}
    elif mutation=='missing_err':value['meta'].pop('err')
    elif mutation=='wrong_signature':value['transaction']['signatures']=['another']
    elif mutation=='missing_slot':value.pop('slot')
    elif mutation=='bool_index':row['accountIndex']=True
    elif mutation=='negative_index':row['accountIndex']=-1
    elif mutation=='out_of_range':row['accountIndex']=99
    elif mutation=='wrong_decimals':row['uiTokenAmount']['decimals']=9
    elif mutation=='invalid_amount':row['uiTokenAmount']['amount']='-1'
    elif mutation=='missing_owner':row.pop('owner')
    elif mutation=='duplicate_row':value['meta']['preTokenBalances'].append(copy.deepcopy(row))
    elif mutation=='ambiguous_lookup':
        value['transaction']['message']['accountKeys']=[OWNER,ACCOUNT,P]
        value['transaction']['message']['addressTableLookups']=[{'accountKey':OTHER}]
    with pytest.raises(HistoricalAccountEvidenceError):observe(value)


def test_missing_block_time_keeps_slot_evidence_without_inventing_time():
    value=tx();value['blockTime']=None
    assert observe(value)[0]['block_time'] is None


def test_other_mint_and_other_owner_are_not_adopted():
    value=tx();value['meta']['preTokenBalances'][0]['mint']=OTHER
    value['meta']['postTokenBalances'][0]['owner']=OTHER
    assert observe(value)==[]


def test_inner_close_instruction_is_bound_to_same_successful_transaction():
    value=tx(post=False,close=True);ix=value['transaction']['message']['instructions'].pop()
    value['meta']['innerInstructions']=[{'index':0,'instructions':[ix]}]
    assert observe(value)[0]['closure_at_transaction_end']=='CONFIRMED_CLOSED_AT_TRANSACTION_END'


def test_signature_window_slot_conflict_is_not_silently_reconciled():
    with pytest.raises(HistoricalAccountEvidenceError,match='TRANSACTION_SLOT_CONFLICT'):
        observe_token_accounts(tx(),SIG,MINT,OWNER,0,expected_slot=99)


def ata_fixture(slot=100, sig=SIG, *, close=False, recreate=False):
    from mission_agent.meme.historical_accounts import canonical_token_account
    address=canonical_token_account(OWNER,MINT,P)
    value=tx(post=not close,close=close)
    value['slot']=slot
    value['transaction']['signatures']=[sig]
    message=value['transaction']['message']
    message['addressTableLookups']=[{'accountKey':OTHER}]
    message['accountKeys'][1]['pubkey']=address
    message['accountKeys'][0]['signer']=True
    if close:
        message['instructions'][0]['parsed']['info']['account']=address
    else:
        value['meta']['postTokenBalances'][0]['uiTokenAmount']['amount']='20'
    if recreate:
        value['meta']['preTokenBalances']=[]
        value['meta']['preBalances'][1]=0
    return address,value


def bind_ata(value,address,*,sig=SIG,slot=100):
    from mission_agent.meme.historical_accounts import bind_seeded_ata_transaction
    return bind_seeded_ata_transaction(value,sig,slot,OWNER,MINT,P,address,0)


def test_seeded_ata_matches_program_context_and_keeps_unrelated_optional_metadata_gaps():
    from mission_agent.meme.historical_accounts import canonical_token_account
    from test_meme_holder_ranks import P22
    address,value=ata_fixture()
    assert address!=canonical_token_account(OWNER,MINT,P22)
    assert canonical_token_account(OWNER,MINT,OTHER) is None
    value['meta']['preTokenBalances'].append({'accountIndex':2,'mint':OTHER})
    got=bind_ata(value,address)
    assert got['positive_owner_delta'] and not got['closed_at_transaction_end']
    assert got['unrelated_rows_with_optional_metadata_gaps']==1
    assert len(got['response_sha256'])==64


@pytest.mark.parametrize('mutation',['program_absent','owner_absent','different_owner','different_mint','balance_index_bad','lookup_missing','slot_mismatch'])
def test_seeded_ata_cannot_adopt_incomplete_or_conflicting_target_proof(mutation):
    address,value=ata_fixture()
    row=value['meta']['postTokenBalances'][0]
    if mutation=='program_absent':row.pop('programId')
    elif mutation=='owner_absent':row.pop('owner')
    elif mutation=='different_owner':row['owner']=OTHER
    elif mutation=='different_mint':row['mint']=OTHER
    elif mutation=='balance_index_bad':row['accountIndex']=99
    elif mutation=='lookup_missing':value['transaction']['message']['accountKeys']=[OWNER,P]
    elif mutation=='slot_mismatch':value['slot']+=1
    with pytest.raises(HistoricalAccountEvidenceError,match='ATA_'):
        bind_ata(value,address)


def test_closed_ata_address_can_reopen_without_implying_current_closure():
    address,closed=ata_fixture(close=True)
    _,reopened=ata_fixture(slot=101,sig='reopen',recreate=True)
    close=bind_ata(closed,address)
    reopen=bind_ata(reopened,address,sig='reopen',slot=101)
    assert close['closed_at_transaction_end'] is True and close['positive_owner_delta'] is False
    assert reopen['closed_at_transaction_end'] is False and reopen['positive_owner_delta'] is True
    reopened['transaction']['message']['accountKeys'][0]['signer']=False
    assert not bind_ata(reopened,address,sig='reopen',slot=101)['positive_owner_delta']


def test_focused_standard_ata_pages_through_source_end(monkeypatch):
    from mission_agent.meme.cluster import WalletClusterAnalyzer
    close_sig='8'*64;buy_sig='9'*64;other_sig='7'*64;older_sig='6'*64
    address,closed=ata_fixture(slot=103,sig=close_sig,close=True)
    _,bought=ata_fixture(slot=100,sig=buy_sig)
    _,passive=ata_fixture(slot=102,sig=other_sig)
    _,older=ata_fixture(slot=101,sig=older_sig)
    for value in (passive,older): value['transaction']['message']['accountKeys'][0]['signer']=False
    class RPC:
        def __init__(self):self.pages=0
        def call(self,method,params,ttl=0):
            if method=='getSignaturesForAddress':
                self.pages+=1
                assert params[0]==address and params[1]['limit']==25
                assert self.pages<=4
                if self.pages==1:return [{'signature':close_sig,'slot':103},{'signature':other_sig,'slot':102}]
                if self.pages==2:
                    assert params[1]['before']==other_sig
                    return [{'signature':older_sig,'slot':101}]
                if self.pages==3:
                    assert params[1]['before']==older_sig
                    return [{'signature':buy_sig,'slot':100}]
                assert params[1]['before']==buy_sig
                return []
            return {buy_sig:bought,close_sig:closed,other_sig:passive,older_sig:older}[params[0]]
    def classify(sig,transaction,owner):
        assert sig==buy_sig and owner==OWNER
        return {'classification':'ACTIVE_TRADE','trade':{'mint':MINT,'direction':'BUY'}}
    monkeypatch.setattr('mission_agent.meme.cluster.classify',classify)
    monkeypatch.setattr('mission_agent.meme.cluster.resolve_history_classification',lambda c,*args,**kwargs:c)
    rpc=RPC()
    a=WalletClusterAnalyzer(MINT,rpc=rpc,exhaust_history=True)
    out=a._scan_canonical_ata_window(OWNER,P)
    assert out['pages']==4 and out['stop_reason']=='PROVIDER_EMPTY_PAGE'
    assert out['scope']=='ONE_DERIVED_ATA_SOURCE_WINDOW_NOT_LIFETIME'
    assert out['history_complete'] is False and out['bound_transactions']==4
    assert out['earliest_observed_buy']['signature']==buy_sig and out['observed_close']['signature']==close_sig
    assert not a.trades and not a.edges


def test_focused_report_reads_absent_current_ata_but_preserves_current_balance_and_first_claims(monkeypatch):
    from mission_agent.meme.cluster import WalletClusterAnalyzer
    sig='5'*64
    address,value=ata_fixture(slot=100,sig=sig,close=True)
    class RPC:
        def call(self,method,params,ttl=0):
            if method=='getSignaturesForAddress':
                assert params[0]==address
                return [] if 'before' in params[1] else [{'signature':sig,'slot':100}]
            if method=='getTransaction':
                assert params[0]==sig
                return value
            raise AssertionError(method)
    monkeypatch.setattr('mission_agent.meme.cluster.classify',lambda *a:pytest.fail('closure is not a buy'))
    base={'mint':MINT,'decimals':0,'observed_at':1700000000,'token_profile':{'status':'OK','program_id':P},
          'holders':[]}
    report=WalletClusterAnalyzer(MINT,rpc=RPC(),query_scope='wallet',focus_owner=OWNER,wallet_base=base).analyze()
    assert report['focus_owner']==OWNER and report['holders']==[]
    detail=report['wallet_detail']
    assert detail['first_acquisition']['status']=='NOT_SCANNED'
    assert detail['raw'] is None and detail['canonical_ata_history']['observed_close']['signature']==sig
    assert detail['canonical_ata_history']['stop_reason']=='PROVIDER_EMPTY_PAGE'
    assert detail['canonical_ata_history']['history_complete'] is False
