import unittest
from miner_routes import CATALOG,GATEWAY,FEEDS,discover,quotes
from liquidity import UNIT
class MinerRoutesTests(unittest.TestCase):
    def test_quote_expiration_and_identity(self):
        a=CATALOG[0]['miner']
        doc={'data':[{'id':'qwen/qwen3-8b','x-flop':{'price_sources':[{'miner':a,'expires_at':1100}]}}]}
        self.assertEqual(quotes(doc,1000),{(a,'qwen/qwen3-8b')})
        self.assertEqual(quotes(doc,1100),set())
        q=doc['data'][0]['x-flop']['price_sources'][0]
        q.update(expires_at=87400,effective_at=900)
        self.assertEqual(quotes(doc,1000),{(a,'qwen/qwen3-8b')})
        q['effective_at']=1001
        self.assertEqual(quotes(doc,1000),set())
        self.assertIsNone(quotes({'data':[{'id':'x'}]},1000))
        self.assertIsNone(quotes({'data':[{'id':'x','x-flop':{'price_sources':[{'unrecognized':a,'expires_at':1100}]}}]},1000))
    def test_approved_pair_minimum_and_quality(self):
        a=CATALOG[6]
        doc={'data':[{'id':a['model'],'x-flop':{'price_sources':[{'miner':a['miner'],'expires_at':1100}]}}]}
        row={'miner':a['miner'],'endpoint':a['endpoint'],'model':a['model'],'min_escrow_flop':'1.2','waiting':0,'in_progress':1}
        def fetch(url):
            return doc if url==GATEWAY else {'miners':[row]} if url==FEEDS[a['operator']] else []
        routes,report=discover(fetch=fetch,now=1000)
        self.assertEqual(len(routes),1);self.assertEqual(routes[0]['minimum_raw'],12*UNIT//10)
        row['endpoint']='https://127.0.0.1'
        self.assertEqual(discover(fetch=fetch,now=1000)[0],[])
        row['endpoint']=a['endpoint'];row['min_escrow_flop']='4'
        self.assertTrue(discover(fetch=fetch,now=1000)[0][0]['high_budget_verified'])
    def test_multi_operator_feed_and_rejection_evidence(self):
        a=CATALOG[6]
        doc={'data':[{'id':a['model'],'x-flop':{'price_sources':[{'miner_address':a['miner'],'expires_at':87400,'effective_at':900}]}}]}
        row={'miner':a['miner'],'endpoint':a['endpoint'],'model':a['model'],'minEscrowFlop':'1.2','waiting':0}
        def fetch(url):
            return doc if url==GATEWAY else {'miners':[row]} if url==FEEDS['mesh'] else []
        routes,report=discover(fetch=fetch,now=1000)
        self.assertEqual(len(routes),1)
        self.assertEqual(report['active_gateway_pairs'],1)
        self.assertEqual(len(report['excluded']),len(CATALOG)-1)
        row['gasPaused']=True
        routes,report=discover(fetch=fetch,now=1000)
        self.assertEqual(routes,[])
        self.assertEqual(next(x['reason'] for x in report['excluded'] if x['miner']==a['miner']),'OPERATOR_NOT_READY')
    def test_expanded_catalog_and_current_model_with_large_escrow(self):
        self.assertEqual(len(CATALOG),94)
        self.assertEqual(len({x['endpoint'] for x in CATALOG}),94)
        a=next(x for x in CATALOG if x['endpoint']=='https://m03.flopmesh.com')
        model='qwen/qwen3-8b'
        doc={'data':[{'id':model,'x-flop':{'price_sources':[{'miner_address':a['miner'],'expires_at':87400,'effective_at':900}]}}]}
        row={'miner':a['miner'],'endpoint':a['endpoint'],'model':model,'minEscrowFlop':'4.5','waiting':0,'ready':True,'capacity_free_slots':2}
        track={'address':a['miner'],'successRate24h':0.8,'settled1h':2,'waiting':0}
        def fetch(url):
            return doc if url==GATEWAY else [row] if url==FEEDS['mesh'] else [track] if url==FEEDS['tracking'] else []
        routes,report=discover(fetch=fetch,now=1000)
        self.assertEqual(len(routes),1)
        self.assertEqual(routes[0]['model'],model)
        self.assertEqual(routes[0]['minimum_raw'],45*UNIT//10)
        self.assertTrue(routes[0]['high_budget_verified'])
        track['successRate24h']=0.2
        self.assertTrue(discover(fetch=fetch,now=1000)[0][0]['recovery_ready'])
        track['settled1h']=0
        self.assertFalse(discover(fetch=fetch,now=1000)[0][0]['recovery_ready'])
        track['settled1h']=2
        row['waiting']=1
        self.assertTrue(discover(fetch=fetch,now=1000)[0][0]['live_terms'])
        row['waiting']=0
        row['ready']=False
        self.assertEqual(discover(fetch=fetch,now=1000)[0],[])
        row['ready']=True
        row['minEscrowFlop']='5.1'
        self.assertEqual(discover(fetch=fetch,now=1000)[0],[])
    def test_fallback_and_updated_tensor_floor(self):
        routes,report=discover(fetch=lambda _: {},now=1000)
        self.assertEqual(len(routes),4)
        self.assertEqual(next(r for r in routes if r['miner']==CATALOG[0]['miner'])['minimum_raw'],35*UNIT//10)
        self.assertEqual(report['gateway'],'UNVERIFIED_SCHEMA_OR_UNAVAILABLE')
    def test_low_success_and_wrong_model(self):
        a=CATALOG[2]
        doc={'data':[{'id':a['model'],'x-flop':{'price_sources':[{'miner':a['miner'],'expires_at':1100}]}}]}
        def fetch(url):
            if url==GATEWAY:return doc
            if url==FEEDS['tracking']:return [{'miner':a['miner'],'success_rate_24h':0.6}]
            return []
        self.assertEqual(discover(fetch=fetch,now=1000)[0],[])
if __name__=='__main__':unittest.main()
