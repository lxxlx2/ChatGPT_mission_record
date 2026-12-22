"""PumpSwap raw account snapshots, injected RPC only; no executable quote."""
import base64
import copy
import json
import pytest
from mission_agent.meme.pool_vaults import collect_pool_vault_snapshot,PROGRAM,POOL_DISCRIMINATOR,MAX_RPC_BYTES
from mission_agent.meme.cluster import WalletClusterAnalyzer,RPCJobBudgetExceeded
from mission_agent.meme.independent_check import collect_pool_holder_same_slot
from test_meme_holder_ranks import key,P,P22

MINT=key(1000);QUOTE=key(2000);POOL=key(3000);BASE_VAULT=key(4000);QUOTE_VAULT=key(5000)


def k(n):return n.to_bytes(32,'big')


def pool():
    b=bytearray(287);b[:8]=POOL_DISCRIMINATOR;b[8]=255
    for offset,n in [(11,7000),(43,1000),(75,2000),(107,6000),(139,4000),(171,5000),(211,8000)]:b[offset:offset+32]=k(n)
    b[203:211]=(1000).to_bytes(8,'little')
    return b


def mint(decimals=0,program=P):
    b=bytearray(82);b[36:44]=(1000000).to_bytes(8,'little');b[44]=decimals;b[45]=1
    if program==P22:b.extend(bytes(83));b.append(1);b.extend(bytes(4))
    return b


def vault(token,raw,program=P):
    b=bytearray(165);b[:32]=k(token);b[32:64]=k(3000);b[64:72]=raw.to_bytes(8,'little');b[108]=1
    if program==P22:b.append(2);b.extend(bytes(4))
    return b


def account(owner,data):return {'owner':owner,'executable':False,'data':[base64.b64encode(data).decode(),'base64']}


class RPC:
    def __init__(self):
        self.requests=[];self.slot=101;self.budget=False
        self.discovery=account(PROGRAM,pool())
        self.values=[account(PROGRAM,pool()),account(P,vault(1000,100)),account(P,vault(2000,200)),account(P,mint()),account(P,mint())]
    def call(self,method,params,ttl=0):
        self.requests.append((method,params))
        if method=='getAccountInfo':return {'context':{'slot':100},'value':self.discovery}
        if self.budget:raise RPCJobBudgetExceeded('RPC_JOB_WIRE_BUDGET_EXHAUSTED')
        assert method=='getMultipleAccounts'
        return {'context':{'slot':self.slot},'value':self.values}


def market(reverse=False):
    return {'status':'OK','source':'DEXSCREENER_API','mint':QUOTE if reverse else MINT,'main_pair':{'pair_address':POOL,'base_address':QUOTE if reverse else MINT,'quote_address':MINT if reverse else QUOTE}}


def collect(rpc=None,reverse=False):return collect_pool_vault_snapshot(QUOTE if reverse else MINT,market(reverse),rpc or RPC())


def change_data(account,mutate):
    b=bytearray(base64.b64decode(account['data'][0]));mutate(b);account['data'][0]=base64.b64encode(b).decode()


@pytest.mark.parametrize('reverse',[False,True])
def test_pool_and_vaults_are_re_read_in_one_actual_context_not_pinned_to_discovery(reverse):
    rpc=RPC();out=collect(rpc,reverse)
    assert out['status']=='VAULT_BALANCE_SNAPSHOT'
    assert out['discovery_slot']==100 and out['snapshot_slot']==101
    assert rpc.requests[1][1][0]==[POOL,BASE_VAULT,QUOTE_VAULT,MINT,QUOTE]
    assert rpc.requests[1][1][1]['minContextSlot']==100
    assert out['target']['raw']==('200' if reverse else '100')
    assert out['quote']['raw']==('100' if reverse else '200')
    assert out['raw_vault_quote_per_target']==('0.5' if reverse else '2')
    assert out['price_usd']=='UNVERIFIED' and out['liquidity_usd']=='UNVERIFIED'
    assert out['executable_quote']=='NOT_COMPUTED'
    assert out['indexer_snapshot_parity']=='UNVERIFIED'
    assert len(out['response_sha256'])==64


@pytest.mark.parametrize('bad',['unsupported_program','discriminator','pair','duplicate_vault','layout','new_nonzero_tail'])
def test_unverified_pool_never_reads_untrusted_vault_addresses(bad):
    rpc=RPC()
    if bad=='unsupported_program':rpc.discovery['owner']=P
    else:
        def mutate(b):
            if bad=='discriminator':b[0]^=1
            elif bad=='pair':b[43:75]=k(99)
            elif bad=='duplicate_vault':b[171:203]=b[139:171]
            elif bad=='layout':del b[220:]
            elif bad=='new_nonzero_tail':b.extend(b'\x01')
        change_data(rpc.discovery,mutate)
    out=collect(rpc)
    assert out['status'] in {'INCOMPLETE_EVIDENCE','UNSUPPORTED'}
    assert len(rpc.requests)==1 and out.get('raw_vault_quote_per_target') is None


@pytest.mark.parametrize('bad',['missing','wrong_authority','wrong_mint','program_mismatch','uninitialized_vault','uninitialized_mint','slot_before_discovery','pool_replaced','bad_base64'])
def test_bad_batch_keeps_precision_unresolved(bad):
    rpc=RPC()
    if bad=='missing':rpc.values[1]=None
    elif bad=='program_mismatch':rpc.values[3]['owner']=P22
    elif bad=='slot_before_discovery':rpc.slot=99
    elif bad=='bad_base64':rpc.values[1]['data']=['bad','base64']
    else:
        index=0 if bad=='pool_replaced' else 3 if bad=='uninitialized_mint' else 1
        def mutate(b):
            if bad=='wrong_authority':b[32:64]=k(99)
            elif bad=='wrong_mint':b[:32]=k(99)
            elif bad=='uninitialized_vault':b[108]=0
            elif bad=='uninitialized_mint':b[45]=0
            elif bad=='pool_replaced':b[139:171]=k(99)
        change_data(rpc.values[index],mutate)
    out=collect(rpc)
    assert out['status']=='INCOMPLETE_EVIDENCE'
    assert out.get('raw_vault_quote_per_target') is None


def test_zero_target_balance_does_not_divide_or_fabricate_a_quote():
    rpc=RPC();rpc.values[1]=account(P,vault(1000,0))
    out=collect(rpc)
    assert out['target']['raw']=='0' and out['raw_vault_quote_per_target']=='UNRESOLVED'
    assert out['executable_quote']=='NOT_COMPUTED'


def test_precision_and_token2022_extensions_are_retained_without_claiming_tradability():
    rpc=RPC();rpc.values[1]=account(P22,vault(1000,100,P22));rpc.values[3]=account(P22,mint(6,P22));rpc.values[4]=account(P,mint(9))
    out=collect(rpc)
    assert out['status']=='VAULT_BALANCE_SNAPSHOT'
    assert out['target']['quantity']=='0.000100' and out['quote']['quantity']=='2.00E-7'
    assert out['raw_vault_quote_per_target']=='0.002'
    assert 'TOKEN_2022_ADJUSTMENTS_UNVERIFIED' in out['flags']


def test_virtual_reserves_fees_and_frozen_delegate_state_never_become_a_price():
    rpc=RPC()
    def pool_flags(b):
        b[245:261]=(500).to_bytes(16,'little',signed=True);b[271:279]=(10).to_bytes(8,'little');b[279:287]=(5).to_bytes(8,'little')
    change_data(rpc.values[0],pool_flags)
    def vault_flags(b):b[108]=2;b[72:76]=(1).to_bytes(4,'little')
    change_data(rpc.values[1],vault_flags)
    out=collect(rpc)
    assert out['pool_parameters']['virtual_quote_reserves']=='500'
    assert out['pool_parameters']['protocol_fees']=='10'
    assert out['raw_vault_quote_per_target']=='2'
    assert {'VIRTUAL_QUOTE_RESERVES_PRESENT','FROZEN_VAULT','VAULT_DELEGATE_PRESENT'}<=set(out['flags'])
    assert out['price_usd']=='UNVERIFIED'


def test_legacy_layout_keeps_optional_fields_unknown_instead_of_default_zero():
    rpc=RPC()
    for record in (rpc.discovery,rpc.values[0]):change_data(record,lambda b:b.__delitem__(slice(211,None)))
    out=collect(rpc)
    assert out['status']=='VAULT_BALANCE_SNAPSHOT'
    assert out['pool_parameters']['virtual_quote_reserves'] is None
    assert 'POOL_OPTIONAL_FIELDS_UNAVAILABLE' in out['flags']


def test_secondary_read_budget_exception_propagates():
    rpc=RPC();rpc.budget=True
    with pytest.raises(RPCJobBudgetExceeded):collect(rpc)


def test_bad_market_identity_does_not_initiate_any_rpc():
    rpc=RPC();source=market();source['mint']=QUOTE
    out=collect_pool_vault_snapshot(MINT,source,rpc)
    assert out['status']=='NOT_REQUESTED' and rpc.requests==[]


def test_actual_analyzer_standard_opt_in_and_overall_incomplete(monkeypatch):
    from mission_agent.mission_control.server import CLUSTER_PRESETS,CLUSTER_RPC_JOB_BUDGETS
    from mission_agent.meme.cluster import report_completeness
    assert CLUSTER_PRESETS['standard']['read_pool_vaults'] is True
    assert not CLUSTER_PRESETS['quick'].get('read_pool_vaults')
    assert CLUSTER_RPC_JOB_BUDGETS['standard']['max_wire_attempts'] is None
    a=WalletClusterAnalyzer(MINT,rpc=RPC(),read_pool_vaults=True)
    out=a.pool_vault_snapshot(market())
    assert out['status']=='VAULT_BALANCE_SNAPSHOT'
    assert report_completeness({'market':market(),'pool_vaults':out})['status']=='INCOMPLETE_EVIDENCE'

@pytest.mark.parametrize('bad',['mint_type','account_type','mint_padding','multisig','option','pool_bool','decoded_limit'])
def test_malformed_binary_layouts_are_explicitly_incomplete(bad):
    rpc=RPC()
    if bad in {'mint_type','account_type','mint_padding','multisig'}:
        rpc.values[1]=account(P22,vault(1000,100,P22));rpc.values[3]=account(P22,mint(6,P22))
    if bad=='mint_type':change_data(rpc.values[3],lambda b:b.__setitem__(165,2))
    elif bad=='account_type':change_data(rpc.values[1],lambda b:b.__setitem__(165,1))
    elif bad=='mint_padding':change_data(rpc.values[3],lambda b:b.__setitem__(83,1))
    elif bad=='multisig':change_data(rpc.values[1],lambda b:b.extend(bytes(355-len(b))))
    elif bad=='option':change_data(rpc.values[1],lambda b:b.__setitem__(72,2))
    elif bad=='pool_bool':change_data(rpc.values[0],lambda b:b.__setitem__(243,2))
    else:change_data(rpc.values[1],lambda b:b.extend(bytes(16385)))
    assert collect(rpc)['status']=='INCOMPLETE_EVIDENCE'


def test_native_mint_zero_supply_does_not_invalidate_real_vault_amount():
    rpc=RPC();change_data(rpc.values[4],lambda b:b.__setitem__(slice(36,44),bytes(8)))
    out=collect(rpc)
    assert out['status']=='VAULT_BALANCE_SNAPSHOT' and out['quote']['mint_supply_raw']=='0'


def test_tiny_balance_ratio_never_rounds_to_zero():
    rpc=RPC();rpc.values[3]=account(P,mint(0));rpc.values[4]=account(P,mint(255))
    assert Decimal(collect(rpc)['raw_vault_quote_per_target'])==Decimal('2E-255')


from decimal import Decimal


def test_raw_transport_response_limit_is_bounded_nonretryable_and_not_cached():
    from mission_agent.meme.cluster import SolanaReadOnlyRPC,RPCError
    reads=[];requests=[]
    class Response:
        def __enter__(self):return self
        def __exit__(self,*args):return False
        def read(self,n):reads.append(n);return b' '*n
    def open_url(*args,**kwargs):requests.append(1);return Response()
    rpc=SolanaReadOnlyRPC('https://fixture.test',open_url=open_url,sleep=lambda *_:None,min_interval=0)
    for _ in range(2):
        with pytest.raises(RPCError,match='RPC_POOL_RESPONSE_LIMIT'):
            rpc.call('getMultipleAccounts',[[POOL],{'encoding':'base64','commitment':'finalized'}])
    assert reads==[MAX_RPC_BYTES+1]*2 and len(requests)==2


def test_wrapper_masks_rpc_errors_but_keeps_budget_exceptions_terminal():
    from mission_agent.meme.cluster import RPCError
    class FailingRPC:
        def call(self,*a,**kw):raise RPCError('SECRET')
    out=WalletClusterAnalyzer(MINT,rpc=FailingRPC(),read_pool_vaults=True).pool_vault_snapshot(market())
    assert out['reason']=='RPC_UNAVAILABLE' and 'SECRET' not in json.dumps(out)
    assert WalletClusterAnalyzer(MINT,rpc=FailingRPC()).pool_vault_snapshot(market())['status']=='NOT_REQUESTED'


def test_markdown_retains_raw_snapshot_with_explicit_nonpricing_scope():
    from mission_agent.meme.cluster import markdown
    text=markdown({'mint':MINT,'pool_vaults':collect(),'metrics':{},'assessment':{},'coverage':{},'holders':[]})
    assert 'Raw selected-pool vault balance evidence' in text and 'VAULT_BALANCE_SNAPSHOT' in text
    assert 'not price or executable quote' in text


def test_analyze_persists_the_opted_in_raw_pool_snapshot():
    from test_meme_wallet_cluster import analyzer
    a=analyzer();a.mint=MINT;a.rpc=RPC();a.read_pool_vaults=True
    a.market_snapshot=lambda:market()
    a._scan_holder=lambda *args,**kwargs:None
    report=a.analyze()
    assert report['pool_vaults']['snapshot_slot']==101
    assert report['pool_vaults']['target']['raw']=='100'
    from mission_agent.meme.cluster import report_completeness
    assert report_completeness(report)['status']=='INCOMPLETE_EVIDENCE'


def holder(quote_side=False, *, program=P, owner=8000, raw=37):
    data = vault(2000 if quote_side else 1000, raw, program)
    data[32:64] = k(owner)
    return account(program, data)


def joint_sources(*, reverse=False, program=P, size=1):
    primary = RPC()
    target_vault_index, target_mint_index = (2, 4) if reverse else (1, 3)
    primary.values[target_vault_index] = account(program, vault(2000 if reverse else 1000, 200, program))
    primary.values[target_mint_index] = account(program, mint(program=program))
    pool_snapshot = collect(primary, reverse)
    assert pool_snapshot["status"] == "VAULT_BALANCE_SNAPSHOT"
    primary.requests.clear()
    if reverse:
        primary.values = [primary.values[i] for i in (0, 2, 1, 4, 3)]
    primary.values.extend(holder(reverse, program=program, owner=8000 + i) for i in range(size))
    return pool_snapshot, primary, copy.deepcopy(primary)


@pytest.mark.parametrize("reverse,program", [(False, P), (True, P22)])
def test_joint_bank_uses_one_batch_per_provider_with_pool_and_five_holders(reverse, program):
    pool_snapshot, first, second = joint_sources(reverse=reverse, program=program, size=5)
    target, quote = (QUOTE, MINT) if reverse else (MINT, QUOTE)
    tv, qv = (QUOTE_VAULT, BASE_VAULT) if reverse else (BASE_VAULT, QUOTE_VAULT)
    holders = [key(i) for i in range(6000, 6007)]
    result = collect_pool_holder_same_slot(target, pool_snapshot, [tv, target, holders[0], *holders], first, second)
    assert result["status"] == "SAME_SLOT_ALL_MATCH" and result["pool_match"] is True
    assert result["matches"] == result["holder_account_count"] == 5
    expected = ("getMultipleAccounts", [[POOL, tv, qv, target, quote, *holders[:5]],
                {"encoding": "base64", "commitment": "finalized", "minContextSlot": 101}])
    assert first.requests == second.requests == [expected]
    assert result["primary_response_sha256"] == result["secondary_response_sha256"]
    assert "provided_account_set_compared" not in result


@pytest.mark.parametrize("case,status,match_counts,pool_match", [
    ("different_slot", "DIFFERENT_SLOTS", (1, 0, 0), True),
    ("different_holder", "SAME_SLOT_DIFFERENCE", (0, 1, 0), True),
    ("different_vault", "SAME_SLOT_DIFFERENCE", (1, 0, 0), False),
    ("missing_both", "SAME_SLOT_DIFFERENCE", (0, 0, 1), True),
])
def test_joint_bank_keeps_slot_identity_and_reports_observed_differences(case, status, match_counts, pool_match):
    snapshot, first, second = joint_sources()
    if case == "different_slot":
        first.slot, second.slot = 105, 106
    elif case == "different_holder":
        second.values[-1] = holder(raw=999)
    elif case == "different_vault":
        second.values[2] = account(P, vault(2000, 1000))
    else:
        first.values[-1] = second.values[-1] = None
    result = collect_pool_holder_same_slot(MINT, snapshot, [key(6000)], first, second)
    assert result["status"] == status and result["pool_match"] is pool_match
    assert tuple(result[k] for k in ("matches", "differences", "missing")) == match_counts
    assert second.requests[0][1][1]["minContextSlot"] == result["primary_slot"]
    assert result["secondary_slot"] == second.slot


@pytest.mark.parametrize("malformed", ["pool_vault", "holder_mint", "short", "before_floor"])
def test_joint_bank_does_not_claim_parity_from_malformed_secondary(malformed):
    snapshot, first, second = joint_sources()
    if malformed == "pool_vault":
        change_data(second.values[0], lambda b: b.__setitem__(slice(139, 171), k(99)))
    elif malformed == "holder_mint":
        second.values[-1] = holder(quote_side=True)
    elif malformed == "short":
        second.values.pop()
    else:
        first.slot = 105
    result = collect_pool_holder_same_slot(MINT, snapshot, [key(6000)], first, second)
    assert result["status"] == "UNAVAILABLE" and result["failure_phase"] == "SECONDARY"
    assert "pool_match" not in result and "secondary_slot" not in result


def test_joint_checks_do_not_read_invalid_bindings_or_vault_only_batches():
    snapshot, first, second = joint_sources()
    invalid = {**snapshot, "mint": QUOTE}
    assert collect_pool_holder_same_slot(MINT, invalid, [key(6000)], first, second)["status"] == "UNAVAILABLE"
    assert collect_pool_holder_same_slot(MINT, snapshot, [MINT, POOL, BASE_VAULT], first, second)["status"] == "UNAVAILABLE"
    assert first.requests == second.requests == []


def test_joint_bank_checkpoint_replays_identical_response_without_wire(tmp_path):
    from test_ca_secondary_checkpoint import Response, rpc
    from test_ca_unlimited_free_jobs import JOB, UNLIMITED, create
    from mission_agent.meme.job_checkpoint import CheckpointRPC, CheckpointSecondaryRPC, JobCheckpoint

    snapshot, first, second = joint_sources()
    create(tmp_path)
    checkpoint = JobCheckpoint(tmp_path, JOB, clock=lambda: 100.)
    checkpoint.begin("binding", UNLIMITED)

    def transport(source):
        def open_url(req, timeout):
            request = json.loads(req.data)
            return Response(source.call(request["method"], request["params"]))
        return open_url

    got = collect_pool_holder_same_slot(MINT, snapshot, [key(6000)],
        CheckpointRPC(checkpoint, rpc(transport(first))), CheckpointSecondaryRPC(checkpoint, rpc(transport(second))))
    assert got["status"] == "SAME_SLOT_ALL_MATCH"
    assert [entry["request"]["channel"] for entry in checkpoint.entries] == ["rpc", "secondary_rpc"]
    checkpoint.finish("ERROR")
    checkpoint.close()
    checkpoint = JobCheckpoint(tmp_path, JOB, clock=lambda: 100.)
    try:
        checkpoint.begin("binding", UNLIMITED)
        denied = lambda *_a, **_k: pytest.fail("checkpoint must not hit the wire")
        again = collect_pool_holder_same_slot(MINT, snapshot, [key(6000)],
            CheckpointRPC(checkpoint, rpc(denied)), CheckpointSecondaryRPC(checkpoint, rpc(denied)))
        assert again == got
        checkpoint.assert_can_publish()
        assert checkpoint.replayed == 2
    finally:
        checkpoint.close()


def test_full_analyzer_attaches_joint_sample_without_reopening_secondary():
    from mission_agent.meme.cluster import Holder
    from test_meme_wallet_cluster import analyzer

    observed = key(6000)
    owner = key(8000)

    class Sources(RPC):
        def call(self, method, params, ttl=0):
            if method == "getMultipleAccounts" and params[1]["encoding"] == "jsonParsed":
                self.requests.append((method, params))
                assert params[0] == [MINT, observed]
                values = [
                    {"type": "mint", "info": {"supply": "1000000", "decimals": 0, "isInitialized": True}},
                    {"type": "account", "info": {"mint": MINT, "owner": owner, "state": "initialized",
                                                 "tokenAmount": {"amount": "37", "decimals": 0}}},
                ]
                return {"context": {"slot": 101}, "value": [
                    {"owner": P, "executable": False, "data": {"parsed": value}} for value in values]}
            result = super().call(method, params, ttl)
            if method == "getMultipleAccounts" and len(params[0]) == 6:
                assert params[0][-1] == observed
                return {**result, "value": [*result["value"], holder()]}
            return result

    primary, secondary = Sources(), Sources()
    initialized = []

    def independent():
        initialized.append(True)
        return secondary

    runner = analyzer()
    runner.mint = MINT
    runner.rpc = primary
    runner.read_pool_vaults = True
    runner.independent_rpc = independent
    runner.market_snapshot = market
    runner.holders = lambda: (1000000, 0, [Holder(observed, owner, 37, 0, "ORDINARY", "fixture")])
    runner._scan_holder = lambda *_a, **_k: None
    report = runner.analyze()
    proof = report["independent_balance_check"]
    assert proof["accounts_compared"] == 2
    assert proof["pool_holder_same_slot"]["status"] == "SAME_SLOT_ALL_MATCH"
    assert proof["pool_holder_same_slot"]["holder_account_count"] == 1
    assert initialized == [True]
    assert [len(params[0]) for _, params in secondary.requests] == [2, 6]


def _exact_lp_fixture():
    from mission_agent.meme.holder_ranks import b58decode32, find_program_address
    lp, _ = find_program_address([b'pool_lp_mint', k(3000)], PROGRAM)
    rpc = RPC()
    for row in (rpc.discovery, rpc.values[0]):
        change_data(row, lambda b: b.__setitem__(slice(107,139),b58decode32(lp)))
    lp_mint = mint(9, P22)
    lp_mint[36:44] = (687).to_bytes(8,'little')
    rpc.values.append(account(P22, lp_mint))
    return rpc, lp


def test_pumpswap_lp_mint_and_counter_use_the_same_finalized_batch():
    rpc, lp = _exact_lp_fixture()
    # Discovery and finalized batch may see different counters. Use the latter.
    change_data(rpc.discovery, lambda b: b.__setitem__(slice(203,211),(777).to_bytes(8,'little')))
    out = collect(rpc)
    assert out['status'] == 'VAULT_BALANCE_SNAPSHOT'
    assert rpc.requests[1][1][0] == [POOL, BASE_VAULT, QUOTE_VAULT, MINT, QUOTE, lp]
    assert len(rpc.requests) == 2
    assert out['lp_supply_evidence'] == {
        'version':1, 'status':'SUPPLY_OBSERVED', 'pool_address':POOL, 'snapshot_slot':101,
        'scope':'SAME_FINALIZED_SLOT_SUPPLY_OBSERVATION_NOT_BURN_OR_LOCK',
        'burn_attribution':'UNVERIFIED', 'lock_status':'UNVERIFIED',
        'response_sha256':out['response_sha256'], 'lp_mint':lp, 'token_program':P22,
        'pool_counter_raw':'1000', 'mint_supply_raw':'687', 'counter_minus_mint_supply_raw':'313',
        'decimals':9, 'layout_reference_blob':'d907b16a91f035aeb3c3182bfa0972a91bf23a86',
    }
    assert out['target']['raw'] == '100' and out['quote']['raw'] == '200'
    assert out['flags'] == []  # The optional LP leg does not change trading-vault flags.


@pytest.mark.parametrize('problem,reason',[
    ('declared_not_pda','LP_MINT_PDA_MISMATCH'), ('rebound','LP_MINT_PDA_MISMATCH'),
    ('null','LP_MINT_ACCOUNT_UNAVAILABLE'), ('omitted','LP_MINT_ACCOUNT_UNAVAILABLE'),
    ('legacy_token','LP_MINT_ACCOUNT_INVALID'), ('wrong_type','LP_MINT_ACCOUNT_INVALID'),
    ('uninitialized','LP_MINT_ACCOUNT_INVALID'),
])
def test_missing_or_unrelated_lp_leg_keeps_other_vault_facts(problem, reason):
    rpc, lp = _exact_lp_fixture()
    if problem in ('declared_not_pda','rebound'):
        change_data(rpc.discovery if problem == 'declared_not_pda' else rpc.values[0],
                    lambda b: b.__setitem__(slice(107,139), k(4000)))
    if problem == 'null':
        rpc.values[-1] = None
    if problem in ('omitted','declared_not_pda'):
        rpc.values.pop()
    if problem == 'legacy_token':
        rpc.values[-1] = account(P,mint())
    if problem in ('wrong_type','uninitialized'):
        offset, value = (165,2) if problem == 'wrong_type' else (45,0)
        change_data(rpc.values[-1], lambda b: b.__setitem__(offset,value))
    out = collect(rpc)
    assert out['status'] == 'VAULT_BALANCE_SNAPSHOT'
    assert out['raw_vault_quote_per_target'] == '2'
    assert out['lp_supply_evidence']['reason'] == reason
    assert out['lp_supply_evidence']['status'] == 'UNVERIFIED'
    assert 'lp_mint' not in out['lp_supply_evidence']
    if problem == 'declared_not_pda':
        assert rpc.requests[1][1][0] == [POOL, BASE_VAULT, QUOTE_VAULT, MINT, QUOTE]
    else:
        assert rpc.requests[1][1][0][-1] == lp


def test_supply_difference_stays_signed_and_is_never_a_burn_percentage():
    rpc, _ = _exact_lp_fixture()
    change_data(rpc.values[-1], lambda b: b.__setitem__(slice(36,44),(1300).to_bytes(8,'little')))
    out = collect(rpc)['lp_supply_evidence']
    assert out['counter_minus_mint_supply_raw'] == '-300'
    assert out['burn_attribution'] == out['lock_status'] == 'UNVERIFIED'
    assert not any('percent' in k for k in out)


def test_pumpswap_lp_pda_matches_upstream_documented_pool():
    from mission_agent.meme.pool_vaults import _pump_lp_address
    # Pump's PUMP_SWAP_README.md public Pool example; not a live RPC snapshot.
    public_pool = 'GseMAnNDvntR5uFePZ51yZBXzNSn7GdFPkfHwfr6d77J'
    public_lp = '6dpnPD6UWDw5hbJEuPQwnCCMba1JYwHANKuL6GQ6otAH'
    assert _pump_lp_address(public_pool, {'lp_mint':public_lp}, {public_pool}) == public_lp
    assert _pump_lp_address(public_pool, {'lp_mint':public_lp}, {public_pool,public_lp}) is None


def _damm_v2_raw(total=143634367777540396383832646846, locked=0, version=1, flip=False):
    b=bytearray(1112)
    b[:8]=POOL_DISCRIMINATOR  # shared discriminator, not shared program
    a,z=(2000,1000) if flip else (1000,2000)
    b[168:200]=k(a)
    b[200:232]=k(z)
    b[232:264]=k(4000)
    b[264:296]=k(5000)
    b[360:376]=total.to_bytes(16,'little')
    b[552:568]=locked.to_bytes(16,'little')
    b[696]=version
    return b


@pytest.mark.parametrize('layout,locked,flip',[(0,0,False),(1,(1<<86)+501,True)])
def test_meteora_uses_native_permanent_lock_pool_state_without_vault_claim(layout,locked,flip):
    from mission_agent.meme.pool_vaults import METEORA_DAMM_V2
    rpc=RPC()
    rpc.discovery=account(METEORA_DAMM_V2,_damm_v2_raw(locked=locked,version=layout,flip=flip))
    out=collect(rpc)
    assert [name for name,_ in rpc.requests]==['getAccountInfo']
    assert rpc.requests[0][1][1]['commitment']=='finalized'
    assert out['status']=='INCOMPLETE_EVIDENCE'
    assert out['reason']=='VAULTS_NOT_VERIFIED_FOR_METEORA_DAMM_V2'
    assert not {'target','quote','raw_vault_quote_per_target'} & out.keys()
    lock=out['pool_lock_evidence']
    assert lock['snapshot_slot']==100 and lock['status']=='PERMANENT_LOCK_AGGREGATE_OBSERVED'
    assert lock['pool_address']==POOL and lock['target_mint']==MINT and lock['quote_mint']==QUOTE
    assert lock['liquidity_raw']=='143634367777540396383832646846'
    assert lock['permanent_lock_liquidity_raw']==str(locked) and lock['layout_version']==layout
    assert len(lock['response_sha256'])==64
    assert lock['scope']=='NATIVE_POOL_LIQUIDITY_UNITS_NOT_VAULT_BALANCES_OR_POSITION_RIGHTS'


@pytest.mark.parametrize('case', ['wrong_owner','executable','layout','length','discriminator','pair','over_total'])
def test_meteora_lock_fails_closed_on_invalid_scope_layout_or_identity(case):
    from mission_agent.meme.pool_vaults import METEORA_DAMM_V2
    rpc=RPC()
    raw=_damm_v2_raw(total=100,locked=200 if case=='over_total' else 15)
    if case=='layout':raw[696]=2
    if case=='length':raw.append(0)
    if case=='discriminator':raw[0]^=1
    if case=='pair':raw[200:232]=k(6000)
    rpc.discovery=account(PROGRAM if case=='wrong_owner' else METEORA_DAMM_V2,raw)
    if case=='executable':rpc.discovery['executable']=True
    out=collect(rpc)
    assert len(rpc.requests)==1
    assert 'pool_lock_evidence' not in out and out['status']=='INCOMPLETE_EVIDENCE'


def _damm_bound_rpc(*,flip=False):
    from mission_agent.meme.pool_vaults import METEORA_DAMM_V2,METEORA_DAMM_V2_AUTHORITY
    from mission_agent.meme.holder_ranks import find_program_address,b58decode32
    rpc=RPC();raw=_damm_v2_raw(locked=17,flip=flip)
    a,b=(QUOTE,MINT) if flip else (MINT,QUOTE)
    va,vb=[find_program_address([b'token_vault',b58decode32(m),b58decode32(POOL)],METEORA_DAMM_V2)[0] for m in (a,b)]
    raw[232:264]=b58decode32(va);raw[264:296]=b58decode32(vb)
    rpc.discovery=account(METEORA_DAMM_V2,raw)
    later=bytearray(raw);later[552:568]=(23).to_bytes(16,'little')
    v=[]
    for m in (a,b):
        t=vault(1000 if m==MINT else 2000,100 if m==MINT else 200)
        t[32:64]=b58decode32(METEORA_DAMM_V2_AUTHORITY)
        v.append(account(P,t))
    rpc.values=[account(METEORA_DAMM_V2,later),*v,account(P,mint()),account(P,mint())]
    return rpc,va,vb


@pytest.mark.parametrize('flip',[False,True])
def test_damm_v2_actual_pda_and_shared_authority_bind_raw_vaults_not_full_owner(flip):
    from mission_agent.meme.pool_holder_roles import selected_pool_vault_binding
    rpc,va,vb=_damm_bound_rpc(flip=flip)
    result=collect(rpc)
    assert result['status']=='VAULT_BALANCE_SNAPSHOT' and result['shared_vault_authority'] is True
    assert result['target']['raw']=='100' and result['quote']['raw']=='200'
    assert result['target']['vault']==(vb if flip else va)
    assert result['raw_vault_quote_per_target']=='2'
    assert result['effective_reserves']['status']=='NOT_COMPUTED'
    assert result['pool_lock_evidence']['permanent_lock_liquidity_raw']=='23'
    assert result['pool_lock_evidence']['snapshot_slot']==result['snapshot_slot']==101
    assert result['pool_lock_evidence']['response_sha256']==result['response_sha256']
    assert selected_pool_vault_binding(MINT,result) is None  # shared authority is not exclusive pool owner
    assert len(rpc.requests)==2


@pytest.mark.parametrize('case',['wrong_token_authority','changed_vault','rpc_failure'])
def test_damm_v2_bad_vault_binding_preserves_only_verified_lock(case):
    from mission_agent.meme.cluster import RPCError
    rpc,_,_=_damm_bound_rpc()
    if case=='wrong_token_authority':
        change_data(rpc.values[1],lambda b:b.__setitem__(slice(32,64),k(3000)))
    elif case=='changed_vault':
        change_data(rpc.values[0],lambda b:b.__setitem__(slice(232,264),k(4000)))
    else:
        original=rpc.call
        def unavailable(method,params,ttl=0):
            if method=='getMultipleAccounts':raise RPCError('UNAVAILABLE')
            return original(method,params,ttl)
        rpc.call=unavailable
    result=collect(rpc)
    assert result['status']=='INCOMPLETE_EVIDENCE' and 'target' not in result
    assert result['reason']=='VAULTS_NOT_VERIFIED_FOR_METEORA_DAMM_V2'
    assert result['pool_lock_evidence']['permanent_lock_liquidity_raw']=='17'
    assert result['pool_lock_evidence']['snapshot_slot']==100
    assert result.get('vault_binding_reason')
