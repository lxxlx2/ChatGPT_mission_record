import unittest
from miner_routes import CATALOG,GATEWAY,FEEDS,discover,quotes,timestamp,DIRECT_REVIEW_TTL
from liquidity import UNIT
class MinerRoutesTests(unittest.TestCase):
    def test_exact_catalog_identity_and_offer_failed_rate(self):
        from miner_routes import model_identities,failure_fraction
        model={'id':'m','x-flop':{'model_hash':'0x'+'a'*64,'precision':2}}
        self.assertEqual(model_identities({'data':[model]}),{'m':('0x'+'a'*64,2)})
        self.assertEqual(model_identities({'data':[model,{**model,'x-flop':{'model_hash':'0x'+'b'*64,'precision':2}}]}),{})
        self.assertEqual(failure_fraction([{'opened24h':100,'offerFailed24h':19}]),(.19,100,19))
        for row in ({'opened24h':1,'offerFailed24h':1},{'opened24h':10,'offerFailed24h':11},{'opened24h':'10','offerFailed24h':1},{}):
            self.assertEqual(failure_fraction([row]),(None,None,None))
    def test_official_empty_catalog_distinguished_from_unknown(self):
        doc={'object':'list','data':[],'total_count':0,'links':{'next':None}}
        self.assertEqual(quotes(doc,1000),set())
        self.assertIsNone(quotes({'data':[]},1000))
        self.assertIsNone(quotes({**doc,'total_count':1},1000))
        self.assertIsNone(quotes({**doc,'links':{'next':'next'}},1000))
        _,report=discover(fetch=lambda u:doc if u==GATEWAY else [],now=1000)
        self.assertEqual(report['gateway_detail'],'VERIFIED_EMPTY_CATALOG')
        self.assertEqual(report['active_gateway_pairs'],0)
        def broken(u):
            if u==GATEWAY:raise TimeoutError()
            return []
        _,report=discover(fetch=broken,now=1000)
        self.assertEqual(report['gateway_detail'],'SOURCE_FETCH_FAILED')
        self.assertEqual(report['source_errors']['gateway'],'TimeoutError')
    def test_surf_requires_current_operator_terms_and_preserves_floor(self):
        a=next(x for x in CATALOG if x['operator']=='surf')
        self.assertEqual(sum(x['operator']=='surf' for x in CATALOG),24)
        now=timestamp('2026-12-12T06:00:00Z')
        empty={'object':'list','data':[],'total_count':0,'links':{'next':None}}
        row={'miner':a['miner'],'endpoint':a['endpoint'],'model':a['model'],'minEscrowFlop':'0.01','ready':True}
        def select():
            return [x for x in discover(fetch=lambda u:empty if u==GATEWAY else [row] if u==FEEDS['surf'] else [],now=now)[0] if x['miner']==a['miner']]
        route=select()[0]
        self.assertTrue(route['direct_terms'])
        self.assertFalse(route['quote_verified'])
        self.assertFalse(route['high_budget_verified'])
        self.assertEqual(route['minimum_raw'],95*UNIT//100)
        row['ready']=False
        self.assertEqual(select(),[])
        row['ready']=True
        row['minEscrowFlop']='4'
        self.assertEqual(select(),[])
        row['minEscrowFlop']='0.01'
        row['model']='wrong/model'
        self.assertEqual(select(),[])
        row['model']=a['model']
        row['endpoint']='https://wrong.invalid'
        self.assertEqual(select(),[])
        row['endpoint']=a['endpoint']
        self.assertFalse(any(x['miner']==a['miner'] for x in discover(fetch=lambda u:empty if u==GATEWAY else [row] if u==FEEDS['surf'] else [],now=now+DIRECT_REVIEW_TTL)[0]))
        self.assertFalse(any(x['miner']==a['miner'] for x in discover(fetch=lambda u:empty if u==GATEWAY else [],now=now)[0]))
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
        self.assertEqual(len(CATALOG),122)
        self.assertEqual(len({x['endpoint'] for x in CATALOG}),122)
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
        self.assertEqual(discover(fetch=fetch,now=1000)[0][0]['minimum_raw'],51*UNIT//10)
    def test_direct_force_route_when_gateway_has_no_active_quote(self):
        now=timestamp('2026-12-08T09:00:00Z')
        doc={'data':[{'id':'qwen/qwen3-14b','x-flop':{'price_sources':[]}}]}
        routes,report=discover(fetch=lambda u:doc if u==GATEWAY else [],now=now)
        self.assertEqual(report['active_gateway_pairs'],0)
        self.assertEqual(report['direct_candidates'],4)
        self.assertTrue(all(r['direct_terms'] and not r['quote_verified'] and not r['high_budget_verified'] for r in routes))
        fourb=next(r for r in routes if r['endpoint']=='https://tn.fourb.app')
        self.assertEqual(fourb['minimum_raw'],UNIT//2)
        self.assertFalse(fourb['live_terms'])
        self.assertFalse(any(r['miner']==fourb['miner'] for r in discover(fetch=lambda u:doc if u==GATEWAY else [],now=now,wallet=fourb['miner'])[0]))
        self.assertEqual(discover(fetch=lambda u:doc if u==GATEWAY else [],now=now+DIRECT_REVIEW_TTL)[0],[])
    def test_direct_route_respects_operator_negative_and_higher_floor(self):
        now=timestamp('2026-12-08T09:00:00Z')
        a=next(x for x in CATALOG if x['endpoint']=='https://tn.fourb.app')
        doc={'data':[{'id':a['model'],'x-flop':{'price_sources':[]}}]}
        row={'miner':a['miner'],'endpoint':a['endpoint'],'model':a['model'],'minEscrowFlop':'1.2','ready':True}
        def fetch(u):return doc if u==GATEWAY else [row] if u==FEEDS['mesh'] else []
        def selected():return [r for r in discover(fetch=fetch,now=now)[0] if r['miner']==a['miner']]
        self.assertEqual(selected()[0]['minimum_raw'],12*UNIT//10)
        row['ready']=False
        self.assertEqual(selected(),[])
        row['ready']=True;row['minEscrowFlop']='4'
        self.assertEqual(selected(),[])
        row['minEscrowFlop']='1';row['model']='wrong/model'
        self.assertEqual(selected(),[])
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
    def test_public_settlement_timestamp_is_advisory(self):
        from miner_routes import recent_settlement_age,settlement_signal
        now=1797000000
        self.assertEqual(recent_settlement_age([{'recentPaidSettlementAt':now-10}],now),10)
        self.assertEqual(recent_settlement_age([{'recentPaidSettlementAt':(now-20)*1000}],now),20)
        for stamp in (None,'bad',now+1,now-3601):
            self.assertIsNone(recent_settlement_age([{'recentPaidSettlementAt':stamp}],now))
        self.assertLess(settlement_signal({'recent_settlement_age_s':10}),settlement_signal({'settled1h':3}))
        self.assertLess(settlement_signal({'settled1h':3}),settlement_signal({}))

if __name__=='__main__':unittest.main()
