import json
import uuid
import pytest
from mission_agent.meme.cluster import RpcCache, SolanaReadOnlyRPC, WalletClusterAnalyzer, Holder
from mission_agent.meme.job_checkpoint import JobCheckpoint, CheckpointRPC, CheckpointError

OPTIONS={'commitment':'finalized','encoding':'jsonParsed','maxSupportedTransactionVersion':1}
TTL=3650*86400

class Response:
    def __init__(self,value):self.value=value
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def read(self,*args):return json.dumps(self.value).encode()

def rpc_with(wires,mode='normal'):
    def transport(req,timeout):
        q=json.loads(req.data);wires.append(q)
        if isinstance(q,list):
            rows=[{'jsonrpc':'2.0','id':x['id'],'result':{'signature':x['params'][0]}} for x in q][::-1]
            if mode=='duplicate':rows[0]['id']=rows[1]['id']
            if mode=='partial':rows[0]={'jsonrpc':'2.0','id':rows[0]['id'],'error':{'code':-32005,'message':'SECRET_PROVIDER_TEXT'}}
            if mode=='null':rows[0]['result']=None
            return Response(rows)
        return Response({'jsonrpc':'2.0','id':1,'result':{'signature':q['params'][0]}})
    return SolanaReadOnlyRPC('https://primary.invalid/SECRET',fallback_endpoints=[],open_url=transport,min_interval=0,sleep=lambda _:None)

def schedule(rpc,sigs):
    method=getattr(rpc,'prefetch_transactions',None)
    if method:method(sigs,ttl=TTL)

def test_four_transactions_use_one_wire_and_restore_out_of_order_ids():
    wires=[];rpc=rpc_with(wires);sigs=['s1','s2','s3','s4'];schedule(rpc,sigs)
    assert [rpc.call('getTransaction',[s,OPTIONS],ttl=TTL)['signature'] for s in sigs]==sigs
    assert len(wires)==rpc.calls==1

@pytest.mark.parametrize('count',[5,29,109])
def test_cold_and_reopened_warm_cache_preserve_every_signature_across_sizes(tmp_path,count):
    signatures=[f'fixture-{count}-{i}' for i in range(count)]
    def collect(rpc,batched):
        if batched:schedule(rpc,signatures)
        return [rpc.call('getTransaction',[s,OPTIONS],ttl=TTL) for s in signatures]

    baseline_calls=[]
    expected=collect(rpc_with(baseline_calls),False)
    assert len(baseline_calls)==count
    path=tmp_path/'rpc.sqlite'
    cold_calls=[]
    cold=rpc_with(cold_calls);cold.cache=RpcCache(path)
    assert collect(cold,True)==expected
    cold.cache.close()
    warm_calls=[]
    warm=rpc_with(warm_calls);warm.cache=RpcCache(path)
    assert collect(warm,True)==expected
    warm.cache.close()
    assert len(cold_calls)==(count+3)//4
    assert not warm_calls and warm.cache_hits==count

@pytest.mark.parametrize('mode',['duplicate','partial','null'])
def test_invalid_partial_or_null_batch_never_drops_a_transaction_or_leaks_source_text(mode):
    wires=[];rpc=rpc_with(wires,mode);sigs=['s1','s2','s3','s4'];schedule(rpc,sigs)
    assert [rpc.call('getTransaction',[s,OPTIONS],ttl=TTL)['signature'] for s in sigs]==sigs
    assert 'SECRET' not in str(getattr(rpc,'transaction_batch_stats',{}))
    assert len(wires)>1

def checkpoint(tmp_path, max_wire_attempts=None):
    binding={'source':'fixture'};budget={'max_wire_attempts':max_wire_attempts,'max_elapsed_seconds':None};job={'job_id':uuid.uuid4().hex,'mint':'Mint','preset':'standard','created_at':1000}
    JobCheckpoint.create(tmp_path,job,binding,budget,clock=lambda:1000)
    cp=JobCheckpoint(tmp_path,job['job_id'],clock=lambda:1000);cp.begin(binding,budget)
    return cp,binding,budget,job['job_id']

def test_batch_results_remain_individual_hash_chained_reads_and_replay_without_socket(tmp_path):
    wires=[];cp,_,_,job=checkpoint(tmp_path);rpc=CheckpointRPC(cp,rpc_with(wires));sigs=['s1','s2','s3','s4'];schedule(rpc,sigs)
    values=[rpc.call('getTransaction',[s,OPTIONS],ttl=TTL) for s in sigs]
    assert len(cp.entries)==4 and cp.meta['wire_used']==1 and len(wires)==1
    cp.assert_can_publish();cp.finish('DONE');cp.close()
    cp=JobCheckpoint(tmp_path,job,readonly=True,clock=lambda:1000);denied=[]
    def no_source(*a,**k):denied.append(True);raise AssertionError('NO_SOURCE')
    raw=SolanaReadOnlyRPC('https://primary.invalid',fallback_endpoints=[],open_url=no_source,min_interval=0)
    replay=CheckpointRPC(cp,raw);schedule(replay,sigs)
    assert [replay.call('getTransaction',[s,OPTIONS],ttl=TTL) for s in sigs]==values
    replay.assert_can_publish();assert cp.replayed==4 and not denied;cp.close()

def test_resume_replays_durable_prefix_and_refetches_only_lost_volatile_suffix(tmp_path):
    wires=[];cp,binding,budget,job=checkpoint(tmp_path);rpc=CheckpointRPC(cp,rpc_with(wires));sigs=['s1','s2','s3','s4'];schedule(rpc,sigs)
    for s in sigs[:2]:rpc.call('getTransaction',[s,OPTIONS],ttl=TTL)
    cp.finish('ERROR');cp.close();assert len(wires)==1
    cp=JobCheckpoint(tmp_path,job,clock=lambda:1000);cp.begin(binding,budget);rpc=CheckpointRPC(cp,rpc_with(wires));schedule(rpc,sigs)
    assert [rpc.call('getTransaction',[s,OPTIONS],ttl=TTL)['signature'] for s in sigs[:2]]==sigs[:2]
    assert cp.replayed==2 and len(wires)==1
    assert [rpc.call('getTransaction',[s,OPTIONS],ttl=TTL)['signature'] for s in sigs[2:]]==sigs[2:]
    assert len(cp.entries)==4 and cp.meta['wire_used']==3 and len(wires)==3
    assert [r['params'][0] for r in wires[1:]]==sigs[2:];rpc.assert_can_publish();cp.close()

def test_changed_replay_sequence_and_failed_reservation_cannot_start_batch_wire(tmp_path):
    wires=[];cp,_,_,_=checkpoint(tmp_path);rpc=CheckpointRPC(cp,rpc_with(wires));schedule(rpc,['s1','s2'])
    rpc.call('getTransaction',['s1',OPTIONS],ttl=TTL);cp.index=0
    schedule(rpc,['wrong','s2'])
    with pytest.raises(CheckpointError,match='READ_SEQUENCE_CHANGED'):
        rpc.call('getTransaction',['wrong',OPTIONS],ttl=TTL)
    assert len(wires)==1;cp.close()
    wires=[];rpc=rpc_with(wires);schedule(rpc,['s1','s2'])
    def denied(endpoint):raise CheckpointError('CA_CHECKPOINT_STORAGE_UNAVAILABLE')
    rpc.before_wire=denied
    with pytest.raises(CheckpointError):rpc.call('getTransaction',['s1',OPTIONS],ttl=TTL)
    assert not wires and rpc.calls==0

def test_source_end_large_pages_preserve_all_signatures_and_empty_end():
    class RPC:
        supports_transaction_batches=True
        def __init__(self):self.requests=[];self.plans=[]
        def call(self,method,params,**kwargs):
            assert method=='getSignaturesForAddress';opts=params[1];self.requests.append(opts)
            start=int(opts['before'].split('-')[1])+1 if 'before' in opts else 0
            return [{'signature':f's-{i}','slot':2000-i,'blockTime':2000-i} for i in range(start,min(1500,start+opts['limit']))]
        def prefetch_transactions(self,signatures,*,ttl):self.plans.append(signatures)
    rpc=RPC();a=WalletClusterAnalyzer('Mint',rpc=rpc,exhaust_history=True)
    got=list(a._signature_pages(Holder('ta','owner',1,0,'ORDINARY','fixture'),'owner',8,1,'funding'))
    assert len(got)==len({x['signature'] for x in got})==1500
    assert [x['limit'] for x in rpc.requests]==[1000,1000,1000]
    assert [len(x) for x in rpc.plans]==[1000,500]
    assert a.history_attempts[0]['stop_reason']=='PROVIDER_EMPTY_PAGE'


def test_funding_skips_only_known_finalized_failures_and_keeps_failed_page_tail():
    def signature(name, slot, **error):
        return {'signature': name, 'slot': slot, 'confirmationStatus': 'finalized', **error}

    pages = {
        'acquisition': [
            signature('transfer', 18, err=None),
            signature('failed-tail', 17, err={'InstructionError': [3, {'Custom': 6001}]}),
        ],
        'failed-tail': [
            signature('unknown', 16),
            signature('malformed', 15, err={'InstructionError': []}),
            {**signature('unconfirmed', 14, err={'InsufficientFundsForRent': {'account_index': 0}}),
             'confirmationStatus': 'confirmed'},
            signature('failed-rent', 13, err={'InsufficientFundsForRent': {'account_index': 0}}),
        ],
        'failed-rent': [],
    }

    class RPC:
        supports_transaction_batches = True

        def __init__(self):
            self.cursors = []
            self.plans = []
            self.reads = []

        def call(self, method, params, **kwargs):
            if method == 'getSignaturesForAddress':
                cursor = params[1]['before']
                self.cursors.append(cursor)
                return pages[cursor]
            assert method == 'getTransaction'
            sig = params[0]
            self.reads.append(sig)
            return {
                'meta': {'err': None}, 'slot': 18 if sig == 'transfer' else None,
                'blockTime': 180 if sig == 'transfer' else None,
                'transaction': {'message': {'instructions': [{'parsed': {
                    'type': 'transfer',
                    'info': {'source': 'funder', 'destination': 'owner', 'lamports': 100},
                }}] if sig == 'transfer' else []}},
            }

        def prefetch_transactions(self, signatures, *, ttl):
            self.plans.append(signatures)

    rpc = RPC()
    analyzer = WalletClusterAnalyzer('Mint', rpc=rpc, exhaust_history=True)
    holder = Holder('ta', 'owner', 1, 0, 'ORDINARY', 'fixture')
    analyzer._scan_funding(holder, {'signature': 'acquisition', 'slot': 19, 'block_time': 190}, set())

    assert rpc.cursors == ['acquisition', 'failed-tail', 'failed-rent']
    assert rpc.plans == [['transfer'], ['unknown', 'malformed', 'unconfirmed']]
    assert rpc.reads == ['transfer', 'unknown', 'malformed', 'unconfirmed']
    assert [(item['signature'], item['asset'], item['amount_raw']) for item in analyzer.funding] == [
        ('transfer', 'SOL', '100'),
    ]
    window, = analyzer.history_attempts
    assert window['signature_count'] == 6
    assert window['source_failed_signatures'] == 2
    assert window['next_before'] == 'failed-rent'
    assert window['stop_reason'] == 'PROVIDER_EMPTY_PAGE'


def test_holder_prefetch_plans_only_next_consumer_reads_in_same_order_and_keeps_cursor():
    class RPC:
        supports_transaction_batches=True
        def __init__(self):
            self.requests=[];self.plans=[]
        def call(self,method,params,**kwargs):
            assert method=='getSignaturesForAddress'
            self.requests.append(params[1])
            if 'before' in params[1]:return []
            return [{'signature':f's{i}','slot':20-i} for i in range(4)]
        def prefetch_transactions(self,signatures,*,ttl):
            self.plans.append((signatures,ttl))

    rpc=RPC();a=WalletClusterAnalyzer('Mint',rpc=rpc,exhaust_history=True)
    a._classified_holder_transactions[('owner','s1')]=None
    a._classified_holder_transactions[('different-owner','s2')]=None
    holder=Holder('ta','owner',1,0,'ORDINARY','fixture')
    rows=list(a._signature_pages(holder,'ta',4,1,'holder'))
    assert [r['signature'] for r in rows]==['s0','s1','s2','s3']
    assert rpc.plans==[(['s0','s2','s3'],TTL)]
    assert [r['limit'] for r in rpc.requests]==[4,4] and rpc.requests[1]['before']=='s3'
    assert a.history_attempts[0]['stop_reason']=='PROVIDER_EMPTY_PAGE'


def test_holder_reads_remain_ordered_and_checkpoint_replay_skips_every_wire(tmp_path):
    wires=[];cp,_,_,job=checkpoint(tmp_path)
    rows=[{'signature':f's{i}','slot':20-i} for i in range(7)]
    def transport(req,timeout):
        q=json.loads(req.data);wires.append(q)
        if isinstance(q,list):
            return Response([{'jsonrpc':'2.0','id':r['id'],'result':{'signature':r['params'][0]}} for r in q][::-1])
        assert q['method']=='getSignaturesForAddress'  # No individual transaction wires.
        return Response({'jsonrpc':'2.0','id':1,'result':[] if 'before' in q['params'][1] else rows})
    raw=SolanaReadOnlyRPC('https://primary.invalid',fallback_endpoints=[],open_url=transport,min_interval=0,sleep=lambda _:None)
    rpc=CheckpointRPC(cp,raw)
    def read(rpc):
        analyzer=WalletClusterAnalyzer('Mint',rpc=rpc,exhaust_history=True)
        analyzer._classified_holder_transactions[('owner','s1')]=None
        holder=Holder('ta','owner',1,0,'ORDINARY','fixture')
        return [rpc.call('getTransaction',[row['signature'],OPTIONS],ttl=TTL)['signature']
                for row in analyzer._signature_pages(holder,'ta',7,1,'holder')
                if ('owner',row['signature']) not in analyzer._classified_holder_transactions]
    expected=['s0','s2','s3','s4','s5','s6']
    assert read(rpc)==expected
    assert [len(w) for w in wires if isinstance(w,list)]==[4,2]
    assert cp.meta['wire_used']==4 and len(cp.entries)==8
    cp.assert_can_publish();cp.finish('DONE');cp.close()
    cp=JobCheckpoint(tmp_path,job,readonly=True,clock=lambda:1000)
    before=len(wires);replay=CheckpointRPC(cp,raw)
    assert read(replay)==expected
    replay.assert_can_publish();assert cp.replayed==8 and len(wires)==before;cp.close()


@pytest.mark.parametrize('exhaust,budget',[(False,{}),(True,{'max_wire_attempts':20}),(True,{'max_elapsed_seconds':60})])
def test_holder_with_bounded_mode_or_job_budget_keeps_individual_transport(exhaust,budget):
    wires=[]
    def transport(req,timeout):
        q=json.loads(req.data);wires.append(q)
        assert isinstance(q,dict)
        if q['method']=='getSignaturesForAddress':
            result=[] if 'before' in q['params'][1] else [{'signature':str(i),'slot':15-i} for i in range(4)]
        else:
            result={'signature':q['params'][0]}
        return Response({'jsonrpc':'2.0','id':1,'result':result})
    rpc=SolanaReadOnlyRPC('https://primary.invalid',fallback_endpoints=[],open_url=transport,
                          min_interval=0,sleep=lambda _:None,**budget)
    a=WalletClusterAnalyzer('Mint',rpc=rpc,exhaust_history=exhaust)
    holder=Holder('ta','owner',1,0,'ORDINARY','fixture')
    rows=[rpc.call('getTransaction',[r['signature'],OPTIONS],ttl=TTL)['signature']
          for r in a._signature_pages(holder,'ta',4,1,'holder')]
    assert rows==['0','1','2','3']
    assert len(wires)==(6 if exhaust else 5)
    assert rpc.transaction_batch_stats['http_batch_attempts']==0


@pytest.mark.parametrize('additional_bytes', [0, 1, 8192])
def test_batch_response_bound_before_decoding_and_durable_fallback(tmp_path, additional_bytes):
    import io
    from mission_agent.meme import transaction_batch

    limit = transaction_batch.MAX_BATCH_RESPONSE_BYTES
    signatures = [f'response-limit-{i}' for i in range(6)]
    read_sizes, wires, returned_bytes = [], [], []
    class BoundedResponse(io.BytesIO):
        # Neither a missing nor an inaccurate advertised size can bypass the read bound.
        headers = {'Content-Length': '1'}
        def read(self, size=-1):
            read_sizes.append(size)
            result = super().read(size)
            returned_bytes.append(len(result))
            return result

    def transport(req, timeout):
        q = json.loads(req.data)
        wires.append(q)
        if isinstance(q, list):
            rows = [{'jsonrpc': '2.0', 'id': row['id'], 'result': {'signature': row['params'][0]}}
                    for row in reversed(q)]
            raw = json.dumps(rows).encode()
            return BoundedResponse(raw.ljust(limit + additional_bytes, b' '))
        return Response({'jsonrpc': '2.0', 'id': 1, 'result': {'signature': q['params'][0]}})

    cp, _, _, job = checkpoint(tmp_path)
    raw = SolanaReadOnlyRPC('https://primary.invalid', fallback_endpoints=[], open_url=transport,
                            min_interval=0, sleep=lambda _: None)
    rpc = CheckpointRPC(cp, raw)
    schedule(rpc, signatures)
    assert [rpc.call('getTransaction', [s, OPTIONS], ttl=TTL)['signature'] for s in signatures] == signatures
    if additional_bytes:
        assert read_sizes == [limit + 1] and returned_bytes == [limit + 1]
        assert len(wires) == 7 and all(isinstance(q, dict) for q in wires[1:])
        assert raw.transaction_batch_stats['fallbacks'] == 1
    else:
        assert read_sizes == [limit + 1, limit + 1] and returned_bytes == [limit, limit]
        assert len(wires) == 2 and [len(q) for q in wires] == [4, 2]
        assert raw.transaction_batch_stats['fallbacks'] == 0
    assert len(cp.entries) == len(signatures) and cp.meta['wire_used'] == len(wires)
    cp.assert_can_publish()
    cp.finish('DONE')
    cp.close()

    archived = JobCheckpoint(tmp_path, job, readonly=True, clock=lambda: 1000)
    def forbidden(*args, **kwargs):
        pytest.fail('CHECKPOINT_MUST_NOT_CONTACT_TRANSPORT')
    replay = CheckpointRPC(archived, SolanaReadOnlyRPC(
        'https://primary.invalid', fallback_endpoints=[], open_url=forbidden, min_interval=0))
    schedule(replay, signatures)
    assert [replay.call('getTransaction', [s, OPTIONS], ttl=TTL)['signature'] for s in signatures] == signatures
    replay.assert_can_publish()
    assert archived.replayed == len(signatures)
    archived.close()


def test_oversized_batch_preserves_first_wire_budget_failure(tmp_path, monkeypatch):
    import io
    from mission_agent.meme import transaction_batch
    monkeypatch.setattr(transaction_batch, 'MAX_BATCH_RESPONSE_BYTES', 128)
    wires = []
    def transport(req, timeout):
        wires.append(json.loads(req.data))
        return io.BytesIO(b'[' + b' ' * 128)

    cp, _, _, _ = checkpoint(tmp_path, max_wire_attempts=1)
    raw = SolanaReadOnlyRPC('https://primary.invalid', fallback_endpoints=[], open_url=transport,
                            min_interval=0, sleep=lambda _: None)
    rpc = CheckpointRPC(cp, raw)
    schedule(rpc, ['first', 'second'])
    with pytest.raises(CheckpointError, match='CA_CHECKPOINT_WIRE_BUDGET_EXHAUSTED'):
        rpc.call('getTransaction', ['first', OPTIONS], ttl=TTL)
    assert len(wires) == cp.meta['wire_used'] == 1 and raw.last_wire_error_code == 'RPC_BATCH_RESPONSE_LIMIT'
    with pytest.raises(CheckpointError, match='CA_CHECKPOINT_WIRE_BUDGET_EXHAUSTED'):
        rpc.assert_can_publish()
    cp.close()
