"""Complete mint-account enumeration and owner ranking, synthetic RPC only."""
import copy
import pytest
from mission_agent.meme import holder_ranks as ranks

P='TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA'
P22='TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb'

def key(n):
    alphabet='123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'
    data=n.to_bytes(32,'big');out=''
    while n:n,r=divmod(n,58);out=alphabet[r]+out
    return '1'*(len(data)-len(data.lstrip(b'\0')))+out

# Funded PDAs can be system-owned too. These ten Ed25519 public keys
# were generated with OpenSSL and need no runtime signing dependency.
SIGNER_IDS = tuple(int(h, 16) for h in (
    "e210c6b94e4f304c9c23d5d2beb0c23e385747443fdebab74d1b3aa1c204efce",
    "78c29fb57a5ad8ea189216daa841e3f208fccc39f934ed6ab352a6bbbbf2d194",
    "043c737ad7e2183e4c4582449258d7cb8bb34a3b117c67c604a60584c4e78342",
    "1680b44154d9dbb1cdf063f8d02be92ec934e67e84027e87a87390a319843adc",
    "3e84f19bda2e7e1d238f7290c7e32268593aa26936f2fa245e5de4f42c9b1ab6",
    "9b0fda8dea701cc6bc5f06cf6d7f9ee1874b57e0ae4c4e782ebe20583ca14054",
    "8cda47bfe63cdf1b1d13e2a2d7651045c41c9ae2a100c2710b9cf884964588de",
    "8b3b27aab2df4122dd84b841ddc834d58309bc14cf50288d9b0b09f6d9bb1a9e",
    "4fe73164aad42068ee6084ed39eea95752a700fa557dc3814b0c1a7dead99320",
    "ede75b12be1f0a174b607774edd67337477ae18eed577e498a205271260ca97a",
))

MINT=key(1000)

def account(n,owner,amount,program=P):
    return {'pubkey':key(n),'account':{'owner':program,'executable':False,'data':{'parsed':{'type':'account','info':{'mint':MINT,'owner':key(owner),'state':'initialized','tokenAmount':{'amount':str(amount),'decimals':0}}}}}}

class RPC:
    def __init__(self,records,slot=100):self.records=records;self.slot=slot;self.requests=[]
    def call(self,method,params,ttl=0):
        self.requests.append((method,params))
        if method=='getProgramAccounts':return {'context':{'slot':self.slot},'value':self.records}
        if method=='getMultipleAccounts':return {'context':{'slot':100},'value':[{'owner':'11111111111111111111111111111111'} for _ in params[0]]}
        raise AssertionError(method)

def run(records,**kwargs):
    rpc=RPC(records,slot=kwargs.pop('slot',100))
    report=ranks.collect_mint_holder_ranks(MINT,P,1000,0,100,rpc,lambda owner,info:('LP','fixture') if owner==key(200) else ('ORDINARY','fixture'),normalization_declared=True,**kwargs)
    return report,rpc


def test_lp_heavy_ranks_beyond_raw_twenty_find_the_actual_eligible_owner_top10():
    records=[account(i,200,40) for i in range(1,21)]
    records += [account(30+i,300+i,20) for i in range(10)]
    out,rpc=run(records)
    assert out['status']=='COMPLETE_SNAPSHOT'
    assert out['account_count']==30 and out['nonzero_owner_count']==11
    assert out['metrics']['GLOBAL_OWNER_TOP10_PCT']=='98.0000'
    assert out['metrics']['GLOBAL_EX_LP_OWNER_TOP10_PCT']=='20.0000'
    assert len(out['owners'])==11
    assert out['owners'][0]['raw']=='800' and out['owners'][0]['account_count']==20
    opts=rpc.requests[0][1][1]
    assert opts['withContext'] is True and opts['encoding']=='base64' and opts['dataSlice']=={'offset':0,'length':166}
    assert opts['filters']==[{'dataSize':165},{'memcmp':{'offset':0,'bytes':MINT}}]
    assert opts['minContextSlot']==100


def test_owner_aggregation_precedes_ranking_even_when_each_account_is_small():
    records=[account(i,100+i,40) for i in range(1,21)]
    records += [account(30+i,500,20) for i in range(10)]
    out,_=run(records)
    assert out['owners'][0]['owner']==key(500)
    assert out['owners'][0]['raw']=='200'
    assert out['metrics']['GLOBAL_OWNER_TOP10_PCT']=='56.0000'


@pytest.mark.parametrize('change',['mint','program','amount','decimals','owner','type','duplicate','unparsed'])
def test_invalid_or_duplicate_account_rows_never_produce_global_ranks(change):
    records=[account(1,301,1000)]
    row=records[0];info=row['account']['data']['parsed']['info']
    if change=='mint':info['mint']=key(999)
    elif change=='program':row['account']['owner']=P22
    elif change=='amount':info['tokenAmount']['amount']='-1'
    elif change=='decimals':info['tokenAmount']['decimals']=9
    elif change=='owner':info['owner']='invalid'
    elif change=='type':row['account']['data']['parsed']['type']='mint'
    elif change=='duplicate':records.append(copy.deepcopy(row))
    elif change=='unparsed':row['account']['data']=['AA==','base64']
    with pytest.raises(ranks.HolderRankSourceError):run(records)


def test_account_limit_rejects_instead_of_truncating_and_promoting():
    with pytest.raises(ranks.HolderRankSourceError,match='ACCOUNT_LIMIT'):run([account(1,301,1000)],max_accounts=0)


def test_sum_mismatch_cannot_be_complete_even_when_rpc_returns_valid_json():
    out,_=run([account(1,301,900)])
    assert out['status']=='INCOMPLETE_EVIDENCE'
    assert out['reason']=='SUPPLY_SUM_MISMATCH'
    assert out['metrics']['GLOBAL_OWNER_TOP10_PCT']=='UNRESOLVED'


def test_different_slots_do_not_upgrade_a_matching_total_to_exact_percentages():
    out,_=run([account(1,301,1000)],slot=101)
    assert out['status']=='INCOMPLETE_EVIDENCE'
    assert out['reason']=='SNAPSHOT_SLOT_UNRECONCILED'
    assert out['owners'][0]['raw']=='1000'
    assert out['owners'][0]['supply_pct']=='UNRESOLVED'


def test_unknown_normalization_preserves_raw_global_rank_but_not_exclusion_claims():
    rpc=RPC([account(1,301,1000)])
    out=ranks.collect_mint_holder_ranks(MINT,P,1000,0,100,rpc,lambda *args:('UNRESOLVED','fixture'),normalization_declared=False)
    assert out['status']=='COMPLETE_SNAPSHOT'
    assert out['metrics']['GLOBAL_OWNER_TOP10_PCT']=='100.0000'
    assert out['metrics']['GLOBAL_EX_LP_OWNER_TOP10_PCT']=='UNRESOLVED'


def test_token2022_does_not_use_165_byte_filter_that_would_exclude_extensions():
    rpc=RPC([account(1,301,1000,P22)])
    out=ranks.collect_mint_holder_ranks(MINT,P22,1000,0,100,rpc,lambda *args:('ORDINARY','fixture'))
    assert out['status']=='COMPLETE_SNAPSHOT'
    assert rpc.requests[0][1][1]['filters']==[{'memcmp':{'offset':0,'bytes':MINT}}]


def test_owner_metadata_batches_never_exceed_rpc_hundred_account_limit():
    records=[account(i,1000+i,1) for i in range(1,201)]+[account(300,2000,800)]
    _,rpc=run(records)
    batches=[params[0] for method,params in rpc.requests if method=='getMultipleAccounts']
    assert [len(b) for b in batches]==[100,100,1]


@pytest.mark.parametrize('result',[[],{'value':[]},{'context':{'slot':100},'value':[],'hasMore':True}])
def test_missing_context_or_nonstandard_truncation_envelope_is_rejected(result):
    rpc=RPC([]);rpc.call=lambda *args,**kwargs:result
    with pytest.raises(ranks.HolderRankSourceError):ranks.collect_mint_holder_ranks(MINT,P,1000,0,100,rpc,lambda *args:('ORDINARY','fixture'))


def test_same_slot_top20_disagreement_prevents_complete_global_claim():
    out,_=run([account(1,301,1000)],expected_top_accounts={key(1):900},largest_slot=100)
    assert out['status']=='INCOMPLETE_EVIDENCE' and out['reason']=='TOP20_RECONCILIATION_MISMATCH'
    assert out['metrics']['GLOBAL_OWNER_TOP10_PCT']=='UNRESOLVED'


def profile():return {'status':'OK','program_id':P,'is_initialized':True,'mint_authority':None,'freeze_authority':None}


def test_actual_analyzer_adds_full_owner_rank_without_replacing_top20_history_sample():
    from mission_agent.meme.cluster import Holder,WalletClusterAnalyzer
    records=[account(i,200,40) for i in range(1,21)]+[account(30+i,SIGNER_IDS[i],20) for i in range(10)]
    a=WalletClusterAnalyzer(MINT,rpc=RPC(records),enumerate_holder_ranks=True,special_registry={'normalization_complete':True,'addresses':{key(200):{'role':'LP','source':'fixture'}}})
    def sample():
        a._snapshot_slots={'supply':100,'largest_accounts':100,'account_batches':[100,100]}
        a._largest_account_snapshot={key(i):40 for i in range(1,21)}
        return 1000,0,[Holder(key(i),key(200),40,0,'LP','fixture') for i in range(1,21)]
    a.holders=sample;a.token_profile=profile;a.market_snapshot=lambda:{'status':'UNAVAILABLE'}
    a._scan_holder=lambda *args:None;a._scan_funding=lambda *args:None
    out=a.analyze()
    assert out['analysis_completeness']['status']=='INCOMPLETE_EVIDENCE'
    assert 'wallet_history' in out['analysis_completeness']['missing_required']
    assert len(out['holders'])==20
    assert out['holder_rankings']['account_count']==30
    assert out['coverage']['eligible_owner_rank_complete'] is True
    assert out['coverage']['sample_owner_rank_complete'] is False
    assert 'ELIGIBLE_OWNER_RANKS_INCOMPLETE' not in out['coverage']['gaps']
    assert out['metrics']['GLOBAL_EX_LP_OWNER_TOP10_PCT']=='20.0000'
    assert out['metrics']['EX_LP_TOP10_PCT']=='UNRESOLVED'
    assert 'GLOBAL_OWNER_HISTORY_NOT_SCANNED' in out['coverage']['gaps']
    assert out['assessment']['cluster_status']=='WALLET_CLUSTER_UNRESOLVED'


def test_source_failure_preserves_safe_reason_instead_of_provider_text():
    from mission_agent.meme.cluster import WalletClusterAnalyzer
    rpc=RPC([])
    def failed(*args,**kwargs):raise TimeoutError('https://private.invalid/SECRET')
    rpc.call=failed
    a=WalletClusterAnalyzer(MINT,rpc=rpc,enumerate_holder_ranks=True)
    out=a._holder_ranks(profile(),1000,0)
    assert out['status']=='UNAVAILABLE' and out['reason']=='SOURCE_UNAVAILABLE'
    assert 'SECRET' not in str(out)


def test_new_enumeration_is_opted_in_only_by_standard_worker_plan():
    from mission_agent.mission_control.server import CLUSTER_PRESETS,CLUSTER_RPC_JOB_BUDGETS
    from mission_agent.meme.cluster import WalletClusterAnalyzer
    a=WalletClusterAnalyzer(MINT,rpc=RPC([]))
    assert a._holder_ranks(profile(),1000,0)['status']=='NOT_REQUESTED'
    assert a.rpc.requests==[]
    assert CLUSTER_PRESETS['standard']['enumerate_holder_ranks'] is True
    assert CLUSTER_RPC_JOB_BUDGETS['standard']=={'max_wire_attempts':None,'max_elapsed_seconds':None}


@pytest.mark.parametrize('cfg',[{}, {'encoding':'jsonParsed','commitment':'finalized','withContext':True,'filters':[]}])
def test_unfiltered_program_scan_rejected_before_wire_request(cfg):
    from mission_agent.meme.cluster import SolanaReadOnlyRPC
    rpc=SolanaReadOnlyRPC('https://fixture.example',fallback_endpoints=[],open_url=lambda *a,**k:pytest.fail('NO_WIRE'))
    with pytest.raises(ValueError,match='HOLDER_ENUMERATION_QUERY_INVALID'):rpc.call('getProgramAccounts',[P,cfg])
    assert rpc.calls==0


def test_enumeration_response_byte_cap_stops_without_retry_or_cache(monkeypatch):
    from mission_agent.meme import cluster, provider_pacing
    monkeypatch.setattr(provider_pacing,'MAX_RESPONSE_BYTES',32)
    sizes=[]
    class Response:
        def __enter__(self):return self
        def __exit__(self,*args):return False
        def read(self,size):sizes.append(size);return b'x'*size
    rpc=cluster.SolanaReadOnlyRPC('https://fixture.example',fallback_endpoints=[],open_url=lambda *a,**k:Response(),min_interval=0)
    with pytest.raises(cluster.RPCError,match='RPC_HOLDER_RANK_RESPONSE_LIMIT'):
        rpc.call('getProgramAccounts',[P,{'encoding':'jsonParsed','commitment':'finalized','withContext':True,'filters':[{'dataSize':165},{'memcmp':{'offset':0,'bytes':MINT}}]}])
    assert sizes==[33] and rpc.calls==1


def test_budget_cannot_be_swallowed_while_reading_full_rank_owner_metadata():
    import json
    from mission_agent.meme import cluster
    class Response:
        def __enter__(self):return self
        def __exit__(self,*args):return False
        def read(self,size):return json.dumps({'result':{'context':{'slot':100},'value':[account(1,301,1000)]}}).encode()
    rpc=cluster.SolanaReadOnlyRPC('https://fixture.example',fallback_endpoints=[],open_url=lambda *a,**k:Response(),min_interval=0,max_wire_attempts=1)
    a=cluster.WalletClusterAnalyzer(MINT,rpc=rpc,enumerate_holder_ranks=True);a._snapshot_slots={'supply':100}
    with pytest.raises(cluster.RPCJobBudgetExceeded):a._holder_ranks(profile(),1000,0)
    assert rpc.calls==1
    with pytest.raises(cluster.RPCJobBudgetExceeded):rpc.assert_can_publish()


def test_owner_role_slot_drift_keeps_exclusions_unverified_but_preserves_raw_owner_rank():
    rpc=RPC([account(1,301,1000)])
    original=rpc.call
    def call(method,params,ttl=0):
        out=original(method,params,ttl)
        if method=='getMultipleAccounts':out['context']['slot']=101
        return out
    rpc.call=call
    out=ranks.collect_mint_holder_ranks(MINT,P,1000,0,100,rpc,lambda *args:('ORDINARY','fixture'),normalization_declared=True)
    assert out['status']=='COMPLETE_SNAPSHOT'
    assert out['owners'][0]['role_slot']==101
    assert out['metrics']['GLOBAL_OWNER_TOP10_PCT']=='100.0000'
    assert out['metrics']['GLOBAL_EX_LP_OWNER_TOP10_PCT']=='UNRESOLVED'
    assert out['normalization_complete'] is False


def test_owner_identity_failure_preserves_verified_raw_ranks_and_stops_metadata_work():
    from mission_agent.meme.cluster import WalletClusterAnalyzer
    rpc=RPC([account(1,301,1000)])
    original=rpc.call
    def call(method,params,ttl=0):
        if method=='getMultipleAccounts':raise TimeoutError('PRIVATE_PROVIDER_MESSAGE')
        return original(method,params,ttl)
    rpc.call=call
    a=WalletClusterAnalyzer(MINT,rpc=rpc,enumerate_holder_ranks=True)
    a._snapshot_slots={'supply':100}
    out=a._holder_ranks(profile(),1000,0)
    assert out['status']=='COMPLETE_SNAPSHOT'
    assert out['metrics']['GLOBAL_OWNER_TOP10_PCT']=='100.0000'
    assert out['metrics']['GLOBAL_EX_LP_OWNER_TOP10_PCT']=='UNRESOLVED'
    assert out['owner_metadata_reason']=='OWNER_METADATA_UNAVAILABLE'
    assert 'PRIVATE_PROVIDER' not in str(out)


def _raw(n):
    import base64
    return n.to_bytes(32,'big')

def binary_account(n,owner,amount,program=P22,space=170,state=1,account_type=2,mint=None):
    import base64
    from mission_agent.meme.holder_ranks import _b58
    mint_bytes=_raw(1000)
    b=bytearray(166 if space>165 else 165)
    b[0:32]=mint_bytes if mint is None else mint;b[32:64]=_raw(owner);b[64:72]=amount.to_bytes(8,'little');b[108]=state
    if space>165:b[165]=account_type
    return {'pubkey':key(n),'account':{'owner':program,'executable':False,'space':space,'data':[base64.b64encode(bytes(b)).decode(),'base64']}}


def test_binary_slice_rows_decode_owner_and_amount_for_token2022_extensions():
    rpc=RPC([binary_account(1,301,600),binary_account(2,302,400,space=165)])
    out=ranks.collect_mint_holder_ranks(MINT,P22,1000,0,100,rpc,lambda *a:('ORDINARY','fixture'))
    assert out['status']=='COMPLETE_SNAPSHOT' and out['encoding']=='base64'
    assert [(r['owner'],r['raw']) for r in out['owners']]==[(key(301),'600'),(key(302),'400')]


@pytest.mark.parametrize('kw',[{'mint':_raw(999)},{'state':0},{'account_type':1},{'space':166+0,'account_type':3}])
def test_binary_rows_with_wrong_mint_state_or_account_type_are_rejected(kw):
    with pytest.raises(ranks.HolderRankSourceError,match='ACCOUNT_ROW_INVALID'):
        ranks.collect_mint_holder_ranks(MINT,P22,1000,0,100,RPC([binary_account(1,301,1000,**kw)]),lambda *a:('ORDINARY','fixture'))


def test_legacy_program_rejects_extended_binary_rows():
    with pytest.raises(ranks.HolderRankSourceError):
        ranks.collect_mint_holder_ranks(MINT,P,1000,0,100,RPC([binary_account(1,301,1000,program=P)]),lambda *a:('ORDINARY','fixture'))


def test_unsliced_or_wrong_slice_binary_query_rejected_before_wire():
    base={'encoding':'base64','commitment':'finalized','withContext':True,'filters':[{'memcmp':{'offset':0,'bytes':MINT}}]}
    assert not ranks.valid_enumeration_query([P22,base])
    assert not ranks.valid_enumeration_query([P22,{**base,'dataSlice':{'offset':0,'length':72}}])
    assert ranks.valid_enumeration_query([P22,{**base,'dataSlice':{'offset':0,'length':166}}])
    assert not ranks.valid_enumeration_query([P22,{**base,'encoding':'jsonParsed','dataSlice':{'offset':0,'length':166}}])


def test_supply_bracket_upgrades_only_with_fixed_supply_and_equal_later_reading():
    rows=[binary_account(1,301,1000)]
    ok=ranks.collect_mint_holder_ranks(MINT,P22,1000,0,90,RPC(rows,slot=100),lambda *a:('ORDINARY','fixture'),mint_authority_slot=90,supply_recheck=lambda:(1000,105))
    assert ok['status']=='COMPLETE_SNAPSHOT' and ok['supply_bracket']['after_slot']==105
    for kw in [dict(mint_authority_slot=91,supply_recheck=lambda:(1000,105)),dict(mint_authority_slot=90,supply_recheck=lambda:(999,105)),
               dict(mint_authority_slot=90,supply_recheck=lambda:(1000,99)),dict(mint_authority_slot=90,supply_recheck=lambda:None)]:
        out=ranks.collect_mint_holder_ranks(MINT,P22,1000,0,90,RPC(rows,slot=100),lambda *a:('ORDINARY','fixture'),**kw)
        assert out['status']=='INCOMPLETE_EVIDENCE' and out['reason']=='SNAPSHOT_SLOT_UNRECONCILED'


def test_curve_check_separates_keypairs_from_pdas():
    assert ranks.on_ed25519_curve('6hSjCsmRARbo6nszzGUN8L8j86JWprnqQXKSBfQeNDc4') is True
    assert ranks.on_ed25519_curve('2B8tftZ5ww8TREMr3pgkgERLNjJyJxEAPWMENViGMsL4') is False
    assert ranks.on_ed25519_curve('FcFu24r8M8TuTAhEjBSJsqhrPxeumUsKg7ZGzXAi4h9M') is False
    assert ranks.on_ed25519_curve('not-a-key') is None


@pytest.mark.parametrize(("program","mint_slot","extensions","has_authority_field","expected","recheck"),[
    (P,90,[],True,"COMPLETE_SNAPSHOT",True),
    (P,95,[],True,"COMPLETE_SNAPSHOT",True),
    (P,101,[],True,"UNAVAILABLE",False),
    (P,90,[],False,"INCOMPLETE_EVIDENCE",False),
    (P22,90,[{"extension":"metadataPointer","state":{}}],True,"COMPLETE_SNAPSHOT",True),
    (P22,90,[{"extension":"mintCloseAuthority","state":{"closeAuthority":key(222)}}],True,"INCOMPLETE_EVIDENCE",False),
    (P22,90,[{"extension":"unparseableExtension"}],True,"INCOMPLETE_EVIDENCE",False),
    (P22,90,[],True,"INCOMPLETE_EVIDENCE",False),
])
def test_analyzer_anchors_cross_slot_supply_to_proven_mint_state(program,mint_slot,extensions,has_authority_field,expected,recheck):
    from mission_agent.meme.cluster import WalletClusterAnalyzer

    class FixtureRPC(RPC):
        def call(self,method,params,ttl=0):
            if method=="getTokenSupply":
                self.requests.append((method,params))
                return {"context":{"slot":105},"value":{"amount":"1000","decimals":0}}
            if method=="getAccountInfo":
                self.requests.append((method,params))
                info={"isInitialized":True,"supply":"1000","decimals":0,
                      "mintAuthority":None,"freezeAuthority":None,"extensions":extensions}
                return {"context":{"slot":mint_slot},"value":{"owner":program,"executable":False,
                    "space":82 if program==P else 234,"data":{"parsed":{"type":"mint","info":info}}}}
            return super().call(method,params,ttl)

    rpc=FixtureRPC([account(1,301,1000,program)])
    analyzer=WalletClusterAnalyzer(MINT,rpc=rpc,enumerate_holder_ranks=True)
    mint_profile=analyzer.token_profile()
    if not has_authority_field:
        del mint_profile["mint_authority"]
    analyzer._snapshot_slots["supply"]=90
    result=analyzer._holder_ranks(mint_profile,1000,0)
    assert result["status"]==expected
    assert any(method=="getTokenSupply" for method,_ in rpc.requests) is recheck
    if recheck:
        assert result["supply_bracket"]["before_slot"]==max(mint_slot,90)
        assert result["supply_bracket"]["mint_authority_slot"]==mint_slot
    elif expected=="UNAVAILABLE":
        assert result["reason"]=="ENVELOPE_INVALID"
        assert not result["owners"] and not result["metrics"]
    else:
        assert result["metrics"]["GLOBAL_OWNER_TOP10_PCT"]=="UNRESOLVED"


def test_failed_owner_metadata_batch_does_not_hide_later_available_evidence():
    records=[account(i,400+i,1) for i in range(1,102)]
    rpc=RPC(records)
    batches=[]

    def read_owners(addresses,slot):
        batches.append(addresses)
        if len(batches)==1:
            return None
        return {"context":{"slot":slot},"value":[{"owner":key(0)} for _ in addresses]}

    report=ranks.collect_mint_holder_ranks(MINT,P,101,0,100,rpc,
        lambda owner,info:("ORDINARY","fixture") if info["value"] else ("UNRESOLVED","fixture"),
        owner_reader=read_owners,normalization_declared=True)
    assert [len(batch) for batch in batches]==[100,1]
    assert report["owner_metadata_reason"]=="OWNER_METADATA_UNAVAILABLE"
    assert report["status"]=="COMPLETE_SNAPSHOT"
    assert report["normalization_complete"] is False
    assert {row["owner"] for row in report["owners"] if row["role"]=="ORDINARY"}==set(batches[1])


def test_missing_owner_account_is_ordinary_only_when_on_curve():
    from mission_agent.meme.cluster import WalletClusterAnalyzer
    a=WalletClusterAnalyzer(MINT,rpc=RPC([]))
    assert a._role('6hSjCsmRARbo6nszzGUN8L8j86JWprnqQXKSBfQeNDc4',{'value':None})==('ORDINARY','RPC_NO_ACCOUNT_ON_CURVE_KEYPAIR')
    assert a._role('2B8tftZ5ww8TREMr3pgkgERLNjJyJxEAPWMENViGMsL4',{'value':None})==('UNRESOLVED','RPC_NO_ACCOUNT_OFF_CURVE_PDA')
    assert a._role('6hSjCsmRARbo6nszzGUN8L8j86JWprnqQXKSBfQeNDc4',None)==('UNRESOLVED','ACCOUNT_INFO_UNAVAILABLE')


def test_verified_pool_exclusion_uses_only_bound_self_authority_pools(monkeypatch):
    monkeypatch.setattr(ranks,'discover_owner_pool_hint',lambda mint,owner,*a:{'authority':owner,'pair_address':owner,'target_vault':'v'} if owner==key(200) else None)
    records=[account(1,200,500),account(2,301,300),account(3,302,200)]
    out,_=run(records)
    assert out['verified_pool_authorities']==[key(200)]
    assert out['metrics']['GLOBAL_OWNER_TOP10_PCT']=='100.0000'
    assert out['metrics']['GLOBAL_EX_VERIFIED_POOLS_OWNER_TOP10_PCT']=='50.0000'


def test_no_bound_pool_keeps_verified_pool_metric_unresolved():
    out,_=run([account(1,301,1000)])
    assert out['metrics']['GLOBAL_EX_VERIFIED_POOLS_OWNER_TOP10_PCT']=='UNRESOLVED'


@pytest.mark.parametrize('code,expected', [('HTTP_429','RATE_LIMITED'),
    ('RPC_RATE_LIMITED','RATE_LIMITED'),('HTTP_403',None),('HTTP_429 private-source-text',None)])
def test_holder_ranks_labels_only_confirmed_throttling_without_claiming_coverage(code, expected):
    from mission_agent.meme.cluster import RPCError, WalletClusterAnalyzer

    class FailedEnumeration(RPC):
        def call(self, method, params, ttl=0):
            assert method == 'getProgramAccounts'
            raise RPCError(code)

    analyzer = WalletClusterAnalyzer(MINT, rpc=FailedEnumeration([]), enumerate_holder_ranks=True)
    analyzer._snapshot_slots['supply'] = 90
    rank = analyzer._holder_ranks({'status':'OK','program_id':P,'is_initialized':True}, 1000, 0)
    assert rank['status'] == 'UNAVAILABLE'
    assert rank['reason'] == 'SOURCE_UNAVAILABLE' and rank.get('source_error') == expected
    assert not rank['metrics'] and not rank['owners']
    assert 'private-source-text' not in str(rank)


def test_paged_holder_source_drains_short_pages_and_rejects_mixed_slots():
    class PagedRPC(RPC):
        supports_paged_holder_scan = True

        def __init__(self, second_slot):
            super().__init__([])
            self.second_slot = second_slot

        def call(self, method, params, ttl=0):
            if method != 'getProgramAccounts':
                return super().call(method, params, ttl)
            self.requests.append((method, params))
            options = params[1]
            assert options['minContextSlot'] == 100
            assert ttl == 0
            if 'pageKey' not in options:
                assert ranks.valid_enumeration_query(params)
                slot, rows, cursor = 100, [account(1,301,700)], 'next-a'
            elif options['pageKey'] == 'next-a':
                assert ranks.valid_paged_enumeration_query(params)
                slot, rows, cursor = self.second_slot, [], 'next-b'
            else:
                assert ranks.valid_paged_enumeration_query(params)
                assert options['pageKey'] == 'next-b'
                slot, rows, cursor = 100, [account(2,302,300)], None
            return {'context':{'slot':slot},'value':rows,'pageKey':cursor}

    for second_slot in (100, 101):
        rpc = PagedRPC(second_slot)
        if second_slot == 100:
            result = ranks.collect_mint_holder_ranks(MINT,P,1000,0,100,rpc,lambda *args:('ORDINARY','fixture'))
            assert result['status'] == 'COMPLETE_SNAPSHOT'
            assert result['account_count'] == 2
        else:
            with pytest.raises(ranks.HolderRankSourceError,match='HOLDER_ENUMERATION_SLOT_CHANGED'):
                ranks.read_mint_account_set(MINT,P,0,100,rpc)
        assert [args[1].get('pageKey') for method,args in rpc.requests if method=='getProgramAccounts'] == [None,'next-a','next-b']


@pytest.mark.parametrize('retry_after,attempts,slept', [(None,2,[1.5]),('30',1,[])])
def test_holder_429_does_not_wait_through_exponential_backoff(retry_after, attempts, slept):
    from urllib.error import HTTPError
    from mission_agent.meme.cluster import SolanaReadOnlyRPC, RPCError

    read = []
    delays = []

    def throttled(request, timeout):
        read.append(request)
        headers = {'Retry-After':retry_after} if retry_after else {}
        raise HTTPError(request.full_url,429,'fixture',headers,None)

    rpc = SolanaReadOnlyRPC('https://fixture.alchemy.com', fallback_endpoints=[], open_url=throttled,
                            monotonic=lambda:10, sleep=delays.append, min_interval=0)
    with pytest.raises(RPCError, match='^HTTP_429$'):
        ranks.read_mint_account_set(MINT,P,0,100,rpc)
    assert len(read) == attempts
    assert delays == slept
    if retry_after:
        assert rpc._effective_cooldown(rpc.endpoint) == 40


def test_single_page_holder_snapshot_must_respect_requested_minimum_slot():
    with pytest.raises(ranks.HolderRankSourceError, match="ENVELOPE_INVALID"):
        ranks.read_mint_account_set(MINT, P, 0, 100, RPC([account(1, 301, 1000)], slot=99))


@pytest.mark.parametrize("excluded_count,expected_role_batches", [(1, 1), (105, 2)])
def test_opening_ranks_aggregate_every_page_and_classify_only_required_prefix(
        excluded_count, expected_role_batches):
    from mission_agent.meme.pump_mayhem import MAYHEM_SOL_VAULT
    from mission_agent.meme.special_roles import apply_sufficient_top10

    # No individual whale account enters the ranking of largest accounts.
    # The same owner appears on both pages and ranks first once aggregated.
    first = [account(1+i, 30_000+i, 1000) for i in range(excluded_count)]
    first[0]["account"]["data"]["parsed"]["info"]["owner"] = MAYHEM_SOL_VAULT
    first += [account(500+i, 50_000, 10) for i in range(30)]
    second = [account(200+i, 40_000+i, 200) for i in range(30)]
    second += [account(600+i, 50_000, 10) for i in range(30)]
    second += [account(1_100+i, 60_000+i, 1) for i in range(1100)]

    class PagedRPC(RPC):
        supports_paged_holder_scan = True

        def call(self, method, params, ttl=0):
            if method != "getProgramAccounts":
                return super().call(method, params, ttl)
            self.requests.append((method, params))
            if params[1].get("pageKey") == "remaining":
                return {"context": {"slot": 100}, "value": second}
            return {"context": {"slot": 100}, "value": first, "pageKey": "remaining"}

    rpc = PagedRPC([])
    excluded = {row["account"]["data"]["parsed"]["info"]["owner"] for row in first[:excluded_count]}
    vaults_except_mayhem = excluded - {MAYHEM_SOL_VAULT}
    observed_role = lambda owner, _: ("LP" if owner in vaults_except_mayhem else "ORDINARY", "fixture")
    supply = excluded_count * 1000 + 600 + 6000 + 1100

    result = ranks.collect_mint_holder_ranks(
        MINT, P, supply, 0, 100, rpc, observed_role, top10_roles_only=True)
    apply_sufficient_top10(result)
    assert result["status"] == "COMPLETE_SNAPSHOT"
    assert result["account_count"] == len(first) + len(second)
    assert result["total_raw"] == str(supply)
    assert result["nonzero_owner_count"] == excluded_count + 1131
    assert [params[1].get("pageKey") for method, params in rpc.requests
            if method == "getProgramAccounts"] == [None, "remaining"]
    assert sum(method == "getMultipleAccounts" for method, _ in rpc.requests) == expected_role_batches
    assert result["owners"][-1]["role_source"] == "OUTSIDE_TOP10_ROLE_PREFIX"

    policy = "GLOBAL_EX_SPECIAL_OWNER_TOP10_PCT"
    proof = result["role_sufficient_top10"]["prefix"][policy]
    assert proof["blocker"] is None
    assert set(proof["excluded_owners"]) == excluded
    expected_ties = sorted(key(40_000+i) for i in range(30))[:9]
    ranked_wallets = [row for row in result["owners"][:proof["owners_scanned"]]
                      if row["owner"] not in excluded]
    assert [(row["owner"], int(row["raw"])) for row in ranked_wallets] == [
        (key(50_000), 600), *((owner, 200) for owner in expected_ties)]
    assert result["metrics"][policy] != "UNRESOLVED"


def test_opening_stops_role_lookups_when_the_first_metadata_batch_is_unavailable():
    from mission_agent.meme.cluster import WalletClusterAnalyzer
    from mission_agent.meme.special_roles import apply_sufficient_top10

    records = [account(n, 300+n, 1) for n in range(1, 202)]
    rpc = RPC(records)
    explorer = WalletClusterAnalyzer(MINT, rpc=rpc)
    reads = []

    def read_owners(addresses, slot):
        reads.append((addresses, slot))
        return None

    report = ranks.collect_mint_holder_ranks(MINT, P, len(records), 0, 100, rpc,
        explorer._role, owner_reader=read_owners, top10_roles_only=True)
    apply_sufficient_top10(report)
    assert len(reads) == 1
    assert report["status"] == "COMPLETE_SNAPSHOT"
    assert report["nonzero_owner_count"] == 201
    policy = "GLOBAL_EX_SPECIAL_OWNER_TOP10_PCT"
    assert report["role_sufficient_top10"]["metrics"][policy] == "UNRESOLVED"
    assert report["role_sufficient_top10"]["prefix"][policy]["blocker"]["owner"] == report["owners"][0]["owner"]


class IndexedRPC(RPC):
    supports_indexed_holder_snapshot = True

    def __init__(self, records, indexed):
        super().__init__(records)
        self.indexed = indexed

    def call(self, method, params, ttl=0):
        if method != ranks.INDEXED_HOLDER_METHOD:
            return super().call(method, params, ttl)
        assert params == {"mint": MINT, "slot": 100, "limit": 10_000, "sortBy": "balance_desc"}
        self.requests.append((method, params))
        return self.indexed


def indexed_result():
    return {"mint": MINT, "slot": 100, "sortBy": "balance_desc", "holders": [
        {"holder": key(2), "owner": key(302), "balanceRaw": "400"},
        {"holder": key(1), "owner": key(301), "balanceRaw": "350"},
        {"holder": key(3), "owner": key(301), "balanceRaw": "250"},
    ]}


def test_missing_supply_still_pages_at_largest_slot_without_certifying_shares():
    class Pages(IndexedRPC):
        def call(self, method, params, ttl=0):
            if method != ranks.INDEXED_HOLDER_METHOD:
                return super().call(method, params, ttl)
            assert params["slot"] == 100 and params["mint"] == MINT
            self.requests.append((method, params))
            rows = self.indexed["holders"]
            if "pageKey" not in params:
                return {**self.indexed, "holders":rows[:2], "pageKey":"tail"}
            assert params["pageKey"] == "tail"
            return {**self.indexed, "holders":rows[2:]}

    rpc = Pages([], indexed_result())
    report = ranks.collect_mint_holder_ranks(
        MINT, P22, 0, 0, None, rpc, lambda *_: ("ORDINARY", "fixture"),
        expected_top_accounts={key(2):400}, largest_slot=100,
    )
    assert report["status"] == "INCOMPLETE_EVIDENCE" and report["reason"] == "SUPPLY_UNAVAILABLE"
    assert report["supply_slot"] is None and report["snapshot_slot"] == 100
    assert report["source_page_count"] == 2 and report["top20_reconciled"] is True
    assert [(r["owner"],r["raw"]) for r in report["owners"]] == [(key(301),"600"),(key(302),"400")]
    assert all(r["supply_pct"] == "UNRESOLVED" for r in report["owners"])
    assert set(report["metrics"].values()) == {"UNRESOLVED"}
    assert [method for method,_ in rpc.requests] == [ranks.INDEXED_HOLDER_METHOD]*2 + ["getMultipleAccounts"]


def test_same_slot_index_reconciles_full_positive_supply_without_gpa():
    from mission_agent.meme.special_roles import apply_sufficient_top10

    rpc = IndexedRPC([], indexed_result())
    report = ranks.collect_mint_holder_ranks(
        MINT, P22, 1000, 0, 100, rpc, lambda *_: ("ORDINARY", "fixture"),
        expected_top_accounts={key(4): 0, key(2): 400}, largest_slot=100, top10_roles_only=True,
    )
    apply_sufficient_top10(report)
    assert report["source"] == ranks.INDEXED_HOLDER_SOURCE
    assert report["status"] == "COMPLETE_SNAPSHOT"
    assert report["snapshot_slot"] == report["supply_slot"] == 100
    assert report["account_count"] == report["nonzero_accounts"] == 3
    assert report["nonzero_owner_count"] == 2
    assert [(r["owner"], r["raw"]) for r in report["owners"]] == [(key(301), "600"), (key(302), "400")]
    assert report["role_sufficient_top10"]["metrics"]["GLOBAL_EX_SPECIAL_OWNER_TOP10_PCT"] == "100.0000"
    assert [method for method, _ in rpc.requests] == [ranks.INDEXED_HOLDER_METHOD, "getMultipleAccounts"]


@pytest.mark.parametrize("defect", ["truncated", "wrong_mint", "wrong_slot", "duplicate", "bad_order", "conflict"])
def test_incomplete_or_conflicting_index_falls_back_to_current_full_source(defect):
    result = indexed_result()
    if defect == "truncated": result["holders"].pop()
    if defect == "wrong_mint": result["mint"] = key(987)
    if defect == "wrong_slot": result["slot"] = 99
    if defect == "duplicate": result["holders"][2]["holder"] = key(1)
    if defect == "bad_order": result["holders"].reverse()
    if defect == "conflict":
        result["holders"][0]["balanceRaw"] = "401"
        result["holders"][1]["balanceRaw"] = "349"
    rpc = IndexedRPC([account(1,301,350), account(2,302,400), account(3,301,250)], result)
    report = ranks.collect_mint_holder_ranks(
        MINT, P, 1000, 0, 100, rpc, lambda *_: ("ORDINARY", "fixture"),
        expected_top_accounts={key(2): 400}, largest_slot=100,
    )
    assert report["status"] == "COMPLETE_SNAPSHOT" and report["source"] == "SOLANA_FINALIZED_GET_PROGRAM_ACCOUNTS"
    expected = [ranks.INDEXED_HOLDER_METHOD]
    if defect == "duplicate":
        expected.append("getMultipleAccounts")
    assert [method for method, _ in rpc.requests] == expected + ["getProgramAccounts", "getMultipleAccounts"]


def test_holder_index_transport_requires_alchemy_and_exact_read_only_shape():
    from mission_agent.meme import cluster

    options = dict(mint=MINT, slot=100, limit=10_000, sortBy="balance_desc")
    for endpoint, params in [
        ("https://api.mainnet-beta.solana.com", options),
        ("https://solana-mainnet.g.alchemy.com/v2/fixture", {**options, "slot": True}),
        ("https://solana-mainnet.g.alchemy.com/v2/fixture", {**options, "limit": 1}),
    ]:
        def wire(*args, **kwargs):
            pytest.fail("unauthorized transport call")
        rpc = cluster.SolanaReadOnlyRPC(endpoint, fallback_endpoints=[], open_url=wire)
        with pytest.raises(ValueError, match="INDEXED_HOLDER_QUERY_INVALID"):
            rpc.call(ranks.INDEXED_HOLDER_METHOD, params)
        assert not rpc.calls


def test_self_owned_off_curve_token_account_has_proved_special_role():
    from mission_agent.meme.cluster import WalletClusterAnalyzer
    from mission_agent.meme.special_roles import apply_sufficient_top10

    address = "9nyDhmzfepABe7gj4YRBVJbYAX9nShCe77DfUDMiRMMd"
    mint = MINT
    view = WalletClusterAnalyzer(mint, rpc=None)
    info = {"mint": mint, "owner": address, "state": "initialized"}
    parsed = {"owner": P22, "executable": False, "data": {"parsed": {"type":"account", "info":info}}}
    role, source = view._role(address, {"value": parsed})
    assert role == "SELF_OWNED_TOKEN_ACCOUNT"
    assert source == "RPC_OFF_CURVE_TOKEN_ACCOUNT_OWNS_ITSELF"

    report = {"status":"COMPLETE_SNAPSHOT","supply_raw":"1000","owners":[
        {"owner":address,"raw":"600","role":role}, {"owner":key(1),"raw":"400","role":"ORDINARY"},
    ]}
    apply_sufficient_top10(report)
    assert report["metrics"]["GLOBAL_EX_SPECIAL_OWNER_TOP10_PCT"] == "40.0000"
    for change in [{"owner":key(1)}, {"mint":key(5)}]:
        info.update(change)
        assert view._role(address, {"value":parsed})[0] == "TOKEN_ACCOUNT_OWNER_UNRESOLVED"
        info.update(owner=address,mint=mint)
    on_curve = "6hSjCsmRARbo6nszzGUN8L8j86JWprnqQXKSBfQeNDc4"
    info["owner"] = on_curve
    assert view._role(on_curve, {"value":parsed})[0] == "TOKEN_ACCOUNT_OWNER_UNRESOLVED"


def test_indexed_pages_resume_failed_cursor_and_merge_split_owner(tmp_path):
    import io
    import json
    from mission_agent.meme.cluster import SolanaReadOnlyRPC
    from mission_agent.meme.job_checkpoint import JobCheckpoint, CheckpointRPC, CheckpointError

    rows = indexed_result()['holders']
    pages = {None: {**indexed_result(), 'holders': rows[:2], 'pageKey': 'next'},
             'next': {**indexed_result(), 'holders': rows[1:], 'pageKey': None}}
    wire = []

    def read(request, timeout):
        body = json.loads(request.data)
        assert body['method'] == ranks.INDEXED_HOLDER_METHOD
        params = body['params']
        assert ranks.valid_indexed_holder_query(params)
        cursor = params.get('pageKey')
        wire.append(cursor)
        response = ({'error': {'code': -32005, 'message': 'temporarily unavailable'}}
                    if wire == [None, 'next'] else {'result': pages[cursor]})
        return io.BytesIO(json.dumps(response).encode())

    job = {'job_id': 'a'*32, 'mint': MINT, 'preset': 'standard', 'created_at': 1}
    JobCheckpoint.create(tmp_path, job, 'fixture', {'max_wire_attempts': None, 'max_elapsed_seconds': None})
    for resumed in (False, True):
        cp = JobCheckpoint(tmp_path, job['job_id'])
        cp.begin('fixture')
        base = SolanaReadOnlyRPC('https://solana-mainnet.g.alchemy.com/v2/fixture',
            fallback_endpoints=[], open_url=read, min_interval=0)
        rpc = CheckpointRPC(cp, base)
        def run_index():
            return ranks.collect_mint_holder_ranks(MINT,P,1000,0,100,rpc,lambda *_:('ORDINARY','fixture'),
                owner_reader=lambda owners,slot:{'context':{'slot':slot}, 'value':[None]*len(owners)})
        try:
            if not resumed:
                with pytest.raises(CheckpointError, match='HOLDER_PAGE_INTERRUPTED'):
                    run_index()
                cp.finish('PAUSED')
            else:
                result = run_index()
                assert result['nonzero_owner_count'] == 2
                assert result['account_count'] == 3
                assert [(row['owner'],row['raw']) for row in result['owners']] == [(key(301),'600'),(key(302),'400')]
                cp.assert_can_publish()
        finally:
            cp.close()
    assert wire == [None, 'next', 'next']


def test_index_pages_have_no_aggregate_account_cap():
    count=200_001
    class LargeIndex:
        supports_indexed_holder_snapshot=True
        def call(self, method, params, ttl=0):
            start=int(params.get('pageKey', '0'))
            end=min(start+ranks.INDEXED_HOLDER_LIMIT,count)
            return {'mint':MINT,'slot':100,'sortBy':'balance_desc',
                    'holders':[{'holder':key(n+1),'owner':MINT,'balanceRaw':'1'} for n in range(start,end)],
                    'pageKey':str(end) if end<count else None}
    result=ranks.collect_mint_holder_ranks(MINT,P,count,0,100,LargeIndex(),lambda *_:('ORDINARY','fixture'),
        owner_reader=lambda owners,slot:{'context':{'slot':slot}, 'value':[None]})
    assert result['account_count']==count and result['nonzero_owner_count']==1
    assert result['owners'][0]['raw']==str(count)


@pytest.mark.parametrize('later_change', [False, True])
def test_reassigned_index_account_checks_only_the_related_owners_at_snapshot(later_change):
    # Former owners can keep stale balances on their other token accounts.
    rows = [{'holder':key(a),'owner':key(o),'balanceRaw':str(raw)}
            for a,o,raw in [(1,41,500),(2,42,300),(3,43,200),(4,42,80),(4,43,60),(5,43,40)]]
    first = {**indexed_result(), 'holders':rows[:4], 'pageKey':'tail'}
    tail = {**indexed_result(), 'holders':rows[4:]}
    original = [account(1,41,500), account(2,42,300), account(3,43,200)]
    calls=[]
    class ChangedOwners:
        supports_indexed_holder_snapshot=True
        def call(self, method, params, ttl=0):
            calls.append((method,params))
            if method==ranks.INDEXED_HOLDER_METHOD: return tail if 'pageKey' in params else first
            if method=='getProgramAccounts': return {'context':{'slot':100},'value':original}
            if method=='getMultipleAccounts':
                assert params[0]==[key(n) for n in (2,3,4,5)]
                return {'context':{'slot':150},'value':[original[1]['account'],original[2]['account'],None,account(5,44,0)['account']]}
            assert method=='getSignaturesForAddress'
            assert params[1]=={'commitment':'finalized','minContextSlot':150,'limit':1}
            return [{'slot':101 if later_change else 90,'signature':'fixture','confirmationStatus':'finalized'}]
    report=ranks.collect_mint_holder_ranks(MINT,P,1000,0,100,ChangedOwners(),lambda *_:('ORDINARY','fixture'),
        owner_reader=lambda owners,slot:{'context':{'slot':slot},'value':[None]*len(owners)})
    assert report['total_raw']=='1000' and report['nonzero_owner_count']==3
    assert report['source']==('SOLANA_FINALIZED_GET_PROGRAM_ACCOUNTS' if later_change else ranks.INDEXED_HOLDER_SOURCE)
    if not later_change:
        assert report['indexed_account_reconciliation']['accounts_checked']==4
        assert report['indexed_account_reconciliation']['rows_replaced_or_removed']==2
        assert report['source_page_count']==2
        assert [p[0] for m,p in calls if m=='getSignaturesForAddress']==[key(n) for n in (2,3,4,5)]


def test_vault_authorities_match_protocol_derivations_not_nearby_wallets():
    from mission_agent.meme.cluster import WalletClusterAnalyzer
    mint='cbbtcf3aa214zXHbiAZQwf4122FBYbraNdFqgw4iMij'
    jupiter='7s1da8DduuBFqGra5bJBjpnvL5E9mGzCuMk1Qkh4or2Z'
    hylo='7mxHjVnX6BdWo9Zv4t67ZSKkqpe98PNXV9Afgi9n8Cmy'
    view=WalletClusterAnalyzer(mint,rpc=None)
    assert view._role(jupiter,{})==('PROTOCOL_VAULT','JUPITER_LEND_LIQUIDITY_PDA')
    assert view._role(hylo,{})==('PROTOCOL_VAULT','HYLO_COLLATERAL_VAULT_PDA')
    other=WalletClusterAnalyzer(MINT,rpc=None)
    assert other._role(hylo,{})[0]=='UNRESOLVED'
    assert other._role(key(23),{'value':{'owner':ranks.JUPITER_LEND_PROGRAM}})[0]!='PROTOCOL_VAULT'


def test_meteora_dbc_authority_is_not_a_personal_wallet_even_in_old_system_owned_reports():
    from mission_agent.meme.cluster import WalletClusterAnalyzer
    from mission_agent.meme.dbc_history_payment import PROGRAM
    from mission_agent.meme.special_roles import apply_sufficient_top10

    vault = ranks.find_program_address([b"pool_authority"], PROGRAM)[0]
    assert vault == 'FhVo3mqL8PW5pH5U2CN4XE33DokiyZnUwuGpH2hmHLuM'
    system = {'value': {'owner': '1' * 32, 'executable': False}}
    analyzer = WalletClusterAnalyzer(MINT, rpc=RPC([]))
    expected = ('PROTOCOL_VAULT', 'METEORA_DBC_POOL_AUTHORITY_PDA')
    assert analyzer._role(vault, system) == analyzer._role(vault, None) == expected
    assert analyzer._role(key(SIGNER_IDS[0]), system)[0] == 'ORDINARY'
    rows = [dict(owner=vault, raw='900', role='ORDINARY', token_account=key(2)),
            dict(owner=key(SIGNER_IDS[0]), raw='100', role='ORDINARY', token_account=key(3))]
    old = dict(holders=rows, decimals=0, supply_raw='1000',
               holder_rankings=dict(status='COMPLETE_SNAPSHOT', supply_raw='1000',
                                    nonzero_owner_count=2, owners=rows, metrics={}))
    apply_sufficient_top10(old['holder_rankings'])
    metric = 'GLOBAL_EX_SPECIAL_OWNER_TOP10_PCT'
    assert old['holder_rankings']['metrics'][metric] == '100.0000'
    snapshot = analyzer._bound_snapshot(old)
    sample, ranked = snapshot[6:8]
    assert (sample[0].role, sample[0].role_source) == expected
    assert ranked['owners'][0]['role'] == expected[0]
    assert ranked['nonzero_owner_count'] == 2
    assert ranked['metrics'][metric] == '10.0000'
    assert ranked['role_sufficient_top10']['prefix'][metric]['excluded_owners'] == [vault]
    assert old['holder_rankings']['metrics'][metric] == '100.0000'
    assert old['holders'][0]['role'] == 'ORDINARY'
    assert not analyzer.rpc.requests


def test_shared_meteora_damm_authority_cannot_displace_tenth_wallet_on_resume():
    from mission_agent.meme.cluster import WalletClusterAnalyzer
    from mission_agent.meme.pool_vaults import METEORA_DAMM_V2_AUTHORITY as vault
    from mission_agent.meme.special_roles import apply_sufficient_top10

    analyzer = WalletClusterAnalyzer(MINT, rpc=RPC([]))
    assert analyzer._role(vault, {'value': {'owner': '1'*32}}) == (
        'PROTOCOL_VAULT', 'METEORA_DAMM_V2_POOL_AUTHORITY_PDA')
    owners = [dict(owner=vault,raw='934',role='ORDINARY')]
    owners.extend(dict(owner=key(i),raw=str(12-i),role='ORDINARY') for i in range(1,12))
    ranks_old = dict(status='COMPLETE_SNAPSHOT',supply_raw='1000',owners=owners,metrics={})
    apply_sufficient_top10(ranks_old)
    metric = 'GLOBAL_EX_SPECIAL_OWNER_TOP10_PCT'
    assert ranks_old['metrics'][metric] == '99.7000'
    snapshot = analyzer._bound_snapshot(dict(supply_raw='1000',holder_rankings=ranks_old))
    assert snapshot[7]['metrics'][metric] == '6.5000'
    assert snapshot[7]['role_sufficient_top10']['prefix'][metric]['owners_scanned'] == 11
    assert ranks_old['owners'][0]['role'] == 'ORDINARY'
    assert not analyzer.rpc.requests


def test_launchlab_authority_is_excluded_regardless_of_system_account():
    from mission_agent.meme.cluster import WalletClusterAnalyzer

    analyzer = WalletClusterAnalyzer(MINT, rpc=RPC([]))
    vault = 'WLHv2UAZm6z4KyaaELi5pjdbJh6RESMva1Rnn8pJVVh'
    assert analyzer._role(vault, {'value': {'owner': '1'*32}}) == (
        'PROTOCOL_VAULT', 'RAYDIUM_LAUNCHLAB_VAULT_PDA')
    assert analyzer._role(vault, None)[0] == 'PROTOCOL_VAULT'
    assert not analyzer.rpc.requests
