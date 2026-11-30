"""Source-driven history drains real collector paths using offline RPC fixtures."""
import copy
import pytest
from mission_agent.meme import cluster
from mission_agent.meme.cluster import WalletClusterAnalyzer, Holder
from test_meme_wallet_cluster_pagination import PageRPC, rows
from test_meme_owner_account_history import analyzer, A, B, T1, T2, TZ, TB
from test_meme_holder_ranks import account, key, MINT, P


def test_buy_beyond_eighth_page_is_found_and_completed_window_is_not_restarted(monkeypatch):
    rpc=PageRPC([rows(i,1) for i in range(12)]+[[]])
    a=WalletClusterAnalyzer('Mint',rpc=rpc,exhaust_history=True)
    h=Holder('ta','A',100,0,'ORDINARY','fixture')
    monkeypatch.setattr(cluster,'classify',lambda sig,tx,owner:
        {'classification':'ACTIVE_TRADE','trade':{'mint':'Mint','direction':'BUY'}} if sig=='s-11' else {})
    first=a._scan_holder(h,{'ta':'A'},{'A'},1)
    assert first['signature']=='s-11'
    assert len(rpc.requests)==13 and len(rpc.transactions)==12
    state=a.history_attempts[0]
    assert state['page_limit'] is None
    assert state['stop_reason']=='PROVIDER_EMPTY_PAGE' and state['next_before']=='s-11'
    assert state['history_complete'] is False
    assert a._scan_holder(h,{'ta':'A'},{'A'},1)==first
    assert len(rpc.requests)==13 and len(rpc.transactions)==12


def test_interrupted_page_replays_without_losing_pending_signatures_or_cursor():
    rpc=PageRPC([rows(0,2),rows(0,2),rows(2,1),[]])
    a=WalletClusterAnalyzer('Mint',rpc=rpc,exhaust_history=True)
    h=Holder('ta','A',1,0,'ORDINARY','fixture')
    stream=a._signature_pages(h,'ta',2,1,'holder')
    assert next(stream)['signature']=='s-0'
    stream.close()
    assert a.history_attempts[0]['next_before'] is None
    assert [r['signature'] for r in a._signature_pages(h,'ta',2,1,'holder')]==['s-0','s-1','s-2']
    assert a.history_attempts[0]['signature_count']==3
    assert a.history_attempts[0]['stop_reason']=='PROVIDER_EMPTY_PAGE'
    assert len(a.history_attempts)==1


@pytest.mark.parametrize("error,limited",[
    (TimeoutError('https://private.invalid/SECRET'),False),
    (cluster.RPCError('HTTP_429'),True),
    (cluster.RPCError('RPC_RATE_LIMITED'),True),
    (cluster.RPCError('HTTP_429 https://private.invalid/SECRET'),False),
])
def test_source_failure_is_terminal_and_does_not_become_empty_or_leak_error(error,limited):
    rpc=PageRPC([rows(0,1),error])
    a=WalletClusterAnalyzer('Mint',rpc=rpc,exhaust_history=True)
    h=Holder('ta','A',1,0,'ORDINARY','fixture')
    assert len(list(a._signature_pages(h,'ta',1,1,'holder')))==1
    state=a.history_attempts[0]
    assert state['next_before']=='s-0' and state['stop_reason']=='SOURCE_UNAVAILABLE'
    assert state.get('source_error')==('RATE_LIMITED' if limited else None)
    assert state['provider_pagination_end_observed'] is False
    assert 'SECRET' not in str(state)
    assert list(a._signature_pages(h,'ta',1,1,'holder'))==[]
    assert len(rpc.requests)==2
    assert 'SECRET' not in str(a.tx_errors)


def test_repeated_page_still_stops_source_driven_history():
    rpc=PageRPC([rows(0,2),rows(0,2)])
    a=WalletClusterAnalyzer('Mint',rpc=rpc,exhaust_history=True)
    h=Holder('ta','A',1,0,'ORDINARY','fixture')
    assert len(list(a._signature_pages(h,'ta',2,1,'holder')))==2
    assert a.history_attempts[0]['stop_reason']=='CURSOR_STALLED'
    assert len(rpc.requests)==2


def test_same_historical_address_has_separate_owner_continuations():
    rpc=PageRPC([[],[]])
    a=WalletClusterAnalyzer('Mint',rpc=rpc,exhaust_history=True)
    for owner in ['A','B']:
        assert list(a._signature_pages(Holder('ta',owner,1,0,'ORDINARY','fixture'),'ta',1,1,'holder'))==[]
    assert len(a.history_attempts)==2
    assert {r['owner'] for r in a.history_attempts}=={'A','B'}


def test_all_verified_current_accounts_are_selected_without_four_account_cap(monkeypatch):
    records=[account(i,301,100 if i==1 else 0) for i in [1,2,3,5,6,7,8]]+[account(4,302,900)]
    a,rpc=analyzer(monkeypatch,records=records,windows={T1:['shared']},times={'shared':300},exhaust_history=True)
    a._scan_funding=lambda *args:None
    out=a.analyze()
    summary=next(r for r in out['coverage']['owner_account_history'] if r['owner']==A)
    assert len(summary['accounts_selected'])==7
    assert summary['accounts_not_selected']==0 and summary['account_selection_complete'] is True
    assert out['coverage']['history_scan_mode']=='SOURCE_END'
    for field in ['owner_history_account_limit','report_extra_history_account_limit','historical_account_frontier_limit','historical_account_observation_limit']:
        assert out['coverage'][field] is None
    assert out['coverage']['owners_not_scanned']==[]
    assert all(w['stop_reason']=='PROVIDER_EMPTY_PAGE' for w in out['coverage']['history_windows'])


def test_all_owners_and_extra_accounts_are_read_without_prefix_or_twelve_account_cap(monkeypatch):
    records=[];holders=[]
    for i in range(6):
        for j in range(4):records.append(account(100+i*4+j,400+i,10))
        holders.append(Holder(key(100+i*4),key(400+i),10,0,'UNRESOLVED','fixture'))
    a,rpc=analyzer(monkeypatch,records=records,windows={},times={},exhaust_history=True)
    a.deep_holders=1
    def sample():
        a._snapshot_slots={'supply':100,'largest_accounts':100,'account_batches':[100,100]}
        return 240,0,holders
    a.holders=sample;a._scan_funding=lambda *args:None
    out=a.analyze()
    assert len(out['coverage']['owner_account_history'])==6
    assert out['coverage']['additional_history_accounts_selected']==18
    assert len(rpc.history)==24
    assert out['coverage']['owners_not_scanned']==[]


def test_material_owner_split_across_accounts_below_top20_is_scanned(monkeypatch):
    sample_rows=[account(i,200+i,30) for i in range(1,21)]
    split_rows=[account(i,999,10) for i in range(101,141)]
    split_owner=key(999);other_account=key(140)
    a,rpc=analyzer(monkeypatch,records=sample_rows+split_rows,windows={other_account:['old-buy']},
                   times={'old-buy':7},exhaust_history=True)
    a.holders=lambda: (1000,0,[Holder(key(i),key(200+i),30,0,'ORDINARY','fixture') for i in range(1,21)])
    a._snapshot_slots={'supply':100,'largest_accounts':100,'account_batches':[100,100]}
    a._scan_funding=lambda *args:None
    out=a.analyze()
    assert len(out['holders'])==out['coverage']['owners_resolved']==20
    assert out['coverage']['owners_scanned']==20
    assert out['coverage']['additional_material_owners'][split_owner]['first_acquisition']['signature']=='old-buy'
    assert len({address for address,_ in rpc.history})==60
    assert 'GLOBAL_OWNER_HISTORY_NOT_SCANNED' not in out['coverage']['gaps']
    assert out['coverage']['scope']=='SOURCE_END_TOP20_AND_MATERIAL_OWNERS_OBSERVED_ACCOUNTS'


def raw_transaction(signature,slot,addresses):
    names=[A,*addresses,P]
    balances=[{'accountIndex':i+1,'owner':A,'mint':MINT,'programId':P,
               'uiTokenAmount':{'amount':'10','decimals':0}} for i in range(len(addresses))]
    return {'slot':slot,'blockTime':slot,'transaction':{'signatures':[signature],
        'message':{'accountKeys':[{'pubkey':n,'signer':n==A} for n in names],'instructions':[]}},
        'meta':{'err':None,'preTokenBalances':balances,'postTokenBalances':copy.deepcopy(balances),
                'preBalances':[1]*len(names),'postBalances':[1]*len(names),'innerInstructions':[]}}


def test_newly_discovered_historical_accounts_are_drained_to_multiple_frontiers(monkeypatch):
    h1,h2,h3=[key(n) for n in (601,602,603)]
    txs={'s1':raw_transaction('s1',30,[T1,h1]),'s2':raw_transaction('s2',20,[h1,h2]),'s3':raw_transaction('s3',10,[h2,h3])}
    windows={T1:'s1',h1:'s2',h2:'s3'}
    class RPC:
        def __init__(self):self.requests=[];self.transactions=[]
        def call(self,method,params,ttl=0):
            if method=='getSignaturesForAddress':
                address,cfg=params;self.requests.append((address,dict(cfg)))
                sig=windows.get(address)
                return [] if cfg.get('before') or not sig else [{'signature':sig,'slot':txs[sig]['slot'],'blockTime':txs[sig]['blockTime']}]
            if method=='getTransaction':self.transactions.append(params[0]);return txs[params[0]]
            raise AssertionError(method)
    rpc=RPC();a=WalletClusterAnalyzer(MINT,rpc=rpc,enumerate_holder_ranks=True,exhaust_history=True)
    holder=Holder(T1,A,10,0,'ORDINARY','fixture')
    a._prepare_owner_account_history([holder],{})
    monkeypatch.setattr(cluster,'classify',lambda *args:{})
    firsts={A:a._scan_owner_history(holder,{T1:A},{A},2)}
    a._scan_historical_account_frontier(firsts,{T1:A},{A})
    assert {address for address,_ in rpc.requests}=={T1,h1,h2,h3}
    assert {r['account'] for r in a.historical_account_scans if r['selected']}=={h1,h2,h3}
    assert all(r['window_stop_reason']=='PROVIDER_EMPTY_PAGE' for r in a.historical_account_scans if r['selected'])
    assert rpc.transactions==['s1','s2','s3']
    assert all(r['history_complete'] is False for r in a.historical_account_scans)


def test_only_verified_protocol_account_is_skipped_unknown_program_owner_is_scanned(monkeypatch):
    a,rpc=analyzer(monkeypatch,exhaust_history=True)
    a._scan_funding=lambda *args:None
    a.special_role_snapshot=lambda *args:{'rankings':{'records':[
        {'owner':A,'token_account':T1,'role':'PROTOCOL_VAULT','classification':'CHAIN_ACCOUNT_ROLE'},
        {'owner':B,'token_account':TB,'role':'AMM_POOL','classification':'UNVERIFIED'}]}}
    out=a.analyze()
    assert T1 not in {address for address,_ in rpc.history}
    assert T2 in {address for address,_ in rpc.history} and TB in {address for address,_ in rpc.history}
    assert len(out['coverage']['protocol_history_exclusions'])==1
    summary=next(r for r in out['coverage']['owner_account_history'] if r['owner']==A)
    assert summary['protocol_accounts_not_applicable']==[T1]
    assert out['holders'][0]['first_acquisition']['status']!='NOT_APPLICABLE_PROTOCOL_POOL'
    assert out['holders'][0]['first_acquisition']['status']!='CONFIRMED_ACCOUNT_COMPLETE'


def test_owner_whose_every_verified_current_account_is_protocol_has_explicit_not_applicable(monkeypatch):
    records=[account(1,301,100),account(4,302,900)]
    a,rpc=analyzer(monkeypatch,records=records,exhaust_history=True)
    a._scan_funding=lambda *args:None
    a.special_role_snapshot=lambda *args:{'rankings':{'records':[{'owner':A,'token_account':T1,'role':'PROTOCOL_VAULT','classification':'CHAIN_ACCOUNT_ROLE'}]}}
    out=a.analyze()
    assert out['holders'][0]['first_acquisition']['status']=='NOT_APPLICABLE_PROTOCOL_POOL'
    assert T1 not in {address for address,_ in rpc.history}
    assert A not in out['coverage']['owners_not_scanned']


def selected_pool_snapshot():
    from mission_agent.meme.pool_vaults import PROGRAM
    return {
        'status':'VAULT_BALANCE_SNAPSHOT','source':'SOLANA_FINALIZED_RAW_ACCOUNTS',
        'pool_program':PROGRAM,'pool_address':A,'vault_authority':A,'mint':MINT,
        'snapshot_slot':103,'response_sha256':'e'*64,
        'target':{'mint':MINT,'vault':T1,'authority':A,'token_program':P,
                  'raw':'500','mint_supply_raw':'1000','decimals':0},
        'quote':{'mint':key(912)},
    }


def test_verified_selected_vault_skips_only_its_personal_history_when_global_roles_unresolved(monkeypatch):
    a,rpc=analyzer(monkeypatch,exhaust_history=True)
    pool=selected_pool_snapshot()
    a.pool_vault_snapshot=lambda market:pool
    a.special_role_snapshot=lambda *args:{'status':'INCOMPLETE_EVIDENCE','rankings':{'records':[]}}
    a._scan_funding=lambda *args:None

    result=a.analyze()

    addresses={address for address,_ in rpc.history}
    assert addresses=={T2,TZ,TB}
    coverage=result['coverage']
    assert coverage['protocol_history_exclusions']==[
        {'owner':A,'token_account':T1,'role':'PROTOCOL_VAULT','classification':'CHAIN_ACCOUNT_ROLE',
         'scope':'EXACT_VAULT_PERSONAL_HISTORY_ONLY',
         'basis':'PROGRAM_DISCRIMINATOR_STORED_VAULT_AND_TOKEN_AUTHORITY',
         'pool_slot':103,'pool_response_sha256':'e'*64}]
    assert any(row['token_account']==T1 for row in result['holders'])
    assert result['pool_vaults']==pool
    assert result['special_address_roles']['status']=='INCOMPLETE_EVIDENCE'
    assert result['pool_holder_roles']['metric_status']=='UNRESOLVED'


def test_selected_vault_identity_missing_or_contradictory_keeps_history(monkeypatch):
    a,rpc=analyzer(monkeypatch,exhaust_history=True)
    a._scan_funding=lambda *args:None
    pool=selected_pool_snapshot()
    pool['target']['authority']=B
    a.pool_vault_snapshot=lambda market:pool

    result=a.analyze()

    assert T1 in {address for address,_ in rpc.history}
    assert result['coverage']['protocol_history_exclusions']==[]

    a,rpc=analyzer(monkeypatch,exhaust_history=True)
    a._apply_protocol_history_exclusions({},selected_pool_snapshot(),{'status':'SAME_SLOT_CONTRADICTION'})
    assert (A,T1) not in a._protocol_pool_accounts


@pytest.mark.parametrize("verified", [True, False])
def test_pump_verified_curve_skips_only_its_canonical_vault_history(monkeypatch, verified):
    from mission_agent.meme.historical_accounts import canonical_token_account
    from mission_agent.meme.launch_identity import PUMP_PROGRAM, pump_bonding_curve_address

    curve, _ = pump_bonding_curve_address(MINT)
    vault = canonical_token_account(curve, MINT, cluster.TOKEN_2022_PROGRAM)
    a, rpc = analyzer(monkeypatch, exhaust_history=True, read_launch_identity=True, read_launch_flow=True)
    profile = a.token_profile()
    a.token_profile = lambda: {**profile, "program_id": cluster.TOKEN_2022_PROGRAM}
    pump = {"status": "VERIFIED_CHAIN_STATE" if verified else "UNAVAILABLE",
            "program": PUMP_PROGRAM, "bonding_curve": curve, "slot": 100}
    a.launch_snapshot = lambda _: {"pump": pump}
    a.holders = lambda: (1000, 0, [
        Holder(vault, curve, 500, 0, "PROTOCOL_VAULT", "fixture"),
        Holder(T2, curve, 100, 0, "UNRESOLVED", "fixture"),
        Holder(TB, B, 400, 0, "ORDINARY", "fixture"),
    ])
    a._holder_ranks = lambda *args: {"requested": True, "status": "UNAVAILABLE"}
    opening_calls = []
    a._opening_overview = lambda launch, *args: (opening_calls.append(launch) or {}, {})

    result = a.analyze()

    assert opening_calls == [{"pump": pump}]
    assert {address for address, _ in rpc.history} == ({T2, TB} if verified else {vault, T2, TB})
    assert any(row["token_account"] == vault and row["raw"] == "500" for row in result["holders"])
    exclusions = result["coverage"]["protocol_history_exclusions"]
    assert [(row["owner"], row["token_account"]) for row in exclusions] == ([(curve, vault)] if verified else [])


@pytest.mark.parametrize("terminal", ["PROVIDER_EMPTY_PAGE", "SOURCE_UNAVAILABLE"])
def test_full_token_account_uses_larger_pages_without_losing_acquisitions(monkeypatch, terminal):
    archived = rows(0, 205)
    cursors = {row["signature"]: i + 1 for i, row in enumerate(archived)}
    requested = []

    class ReplayRPC(PageRPC):
        def call(self, method, params, ttl=0):
            if method != "getSignaturesForAddress":
                return super().call(method, params, ttl)
            address, opts = params
            assert address == "ta" and opts["commitment"] == "finalized"
            requested.append((opts["limit"], opts.get("before")))
            start = cursors[opts["before"]] if "before" in opts else 0
            if start == len(archived) and terminal == "SOURCE_UNAVAILABLE":
                raise TimeoutError("fixture")
            return archived[start:start + opts["limit"]]

    monkeypatch.setattr(cluster, "classify", lambda sig, tx, owner:
        {"classification": "ACTIVE_TRADE", "trade": {"mint": "Mint", "direction": "BUY"}}
        if sig in {"s-19", "s-204"} else {})
    h = Holder("ta", "A", 1, 0, "ORDINARY", "fixture")
    results = []
    for override, page_count in [(None, 19), (100, 4)]:
        requested.clear()
        rpc = ReplayRPC([])
        a = WalletClusterAnalyzer("Mint", rpc=rpc, exhaust_history=True,
                                  source_end_holder_page_size=override)
        first = a._scan_holder(h, {"ta": "A"}, {"A"}, 12)
        state = a.history_attempts[0]
        assert len(requested) == page_count
        assert state["stop_reason"] == terminal
        assert state["provider_pagination_end_observed"] == (terminal == "PROVIDER_EMPTY_PAGE")
        assert state["history_complete"] is False
        assert state["next_before"] == "s-204"
        assert rpc.transactions == [row["signature"] for row in archived]
        assert first["signature"] == "s-204"
        if override:
            assert requested == [(100, None), (100, "s-99"), (100, "s-199"), (100, "s-204")]
        results.append(first)
    assert results[0] == results[1]


@pytest.mark.parametrize("scope,exhaust,phase,width", [
    ("full", True, "holder", 100),
    ("full", True, "ata_history", 25),
    ("full", True, "funding", 25),
    ("full", False, "holder", 25),
    ("wallet", True, "holder", 25),
    ("wallet", True, "ata_history", 25),
])
def test_holder_page_override_does_not_widen_other_windows(scope, exhaust, phase, width):
    rpc = PageRPC([[]])
    selection = {"focus_owner": A, "wallet_base": {"mint": MINT}} if scope == "wallet" else {}
    a = WalletClusterAnalyzer(MINT, rpc=rpc, exhaust_history=exhaust, query_scope=scope,
                              source_end_holder_page_size=100, **selection)
    h = Holder(T1, A, 1, 0, "ORDINARY", "fixture")
    assert list(a._signature_pages(h, T1, 25, 2, phase)) == []
    assert rpc.requests == [(T1, {"commitment": "finalized", "limit": width})]
    assert a.history_attempts[0]["page_size"] == width


def test_checkpoint_replays_confirmed_window_throttle_and_keeps_verified_prefix(tmp_path):
    from mission_agent.meme.job_checkpoint import JobCheckpoint

    binding = {'source': 'fixture'}
    budget = {'max_wire_attempts': None, 'max_elapsed_seconds': None}
    job = {'job_id': '6' * 32, 'mint': 'Mint', 'preset': 'standard', 'created_at': 1000}
    JobCheckpoint.create(tmp_path, job, binding, budget, clock=lambda: 1000)
    saved = JobCheckpoint(tmp_path, job['job_id'], clock=lambda: 1000)
    saved.begin(binding, budget)
    h = Holder('ta', 'A', 1, 0, 'ORDINARY', 'fixture')
    before = rows(0, 1)
    queries = [{'commitment':'finalized','limit':1}, {'commitment':'finalized','limit':1,'before':'s-0'}]

    def throttle():
        raise cluster.RPCError('HTTP_429')

    saved.invoke('rpc','getSignaturesForAddress',[['ta',queries[0]]],{'ttl':300},lambda: before)
    with pytest.raises(cluster.RPCError, match='HTTP_429'):
        saved.invoke('rpc','getSignaturesForAddress',[['ta',queries[1]]],{'ttl':300},throttle)
    saved.finish('DONE')
    saved.close()
    archive = JobCheckpoint(tmp_path, job['job_id'], readonly=True, clock=lambda: 1000)

    class Replay:
        def call(self, method, params, *, ttl):
            return archive.invoke('rpc', method, [params], {'ttl':ttl},
                                  lambda: pytest.fail('REPLAY_MUST_NOT_CONTACT_SOURCE'))

    a = WalletClusterAnalyzer('Mint', rpc=Replay(), exhaust_history=True)
    assert list(a._signature_pages(h,'ta',1,1,'holder')) == before
    state = a.history_attempts[0]
    assert state['source_error'] == 'RATE_LIMITED' and state['next_before'] == 's-0'
    assert state['provider_pagination_end_observed'] is False and state['signature_count'] == 1
    assert archive.replayed == 2
    archive.close()
