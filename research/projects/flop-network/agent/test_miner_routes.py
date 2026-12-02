import unittest
from miner_routes import CATALOG,GATEWAY,FEEDS,discover,quotes
from liquidity import UNIT
class MinerRoutesTests(unittest.TestCase):
    def test_quote_expiration_and_identity(self):
        a=CATALOG[0]['miner']
        doc={'data':[{'id':'qwen/qwen3-8b','x-flop':{'price_sources':[{'miner':a,'expires_at':1100}]}}]}
        self.assertEqual(quotes(doc,1000),{(a,'qwen/qwen3-8b')})
        self.assertEqual(quotes(doc,1100),set())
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
