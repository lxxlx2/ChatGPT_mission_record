import hashlib,json,unittest
import grant_accounting as a
class AccountingTests(unittest.TestCase):
    def test_exact_grant_and_unique_settlement(self):
        w='5'+'A'*47
        k='initial-faucet-'+hashlib.sha256((a.GENESIS+':'+w).encode()).hexdigest()[:24]
        g={'address':w,'genesis':a.GENESIS,'status':'CHAIN_FINALIZED','tx_hash':'0x'+'1'*64,'amount_raw':str(20*a.UNIT),'block_number':100}
        kv={'wallet_address':w,k:json.dumps(g),'faucet_policy_supported':'true','faucet_refill_flop':'10','faucet_rolling_cap_flop':'1000','faucet_refill_multiplier':'2','faucet_minimum_spend_flop':'0.425','faucet_limits_asof':'1970-01-01T00:01:40+00:00'}
        j={'state':'VOUCHER_VERIFIED','wallet':w,'genesis':a.GENESIS,'grant_key':k,'channel':'0x'+'2'*64,'budget_raw':str(15*a.UNIT),'output_tokens':'128',
           'evidence':{'state':'VOUCHER_VERIFIED','channel':'0x'+'2'*64,'tx':'0x'+'3'*64,'block':101,'spent_raw':str(15*a.UNIT),'issued_raw':str(15*a.UNIT),'miner_paid_raw':str(12*a.UNIT),'terminal_fee_agent_raw':'0'}}
        x=a.report(kv,[j],now=100)
        self.assertEqual(x['grant_raw'],str(20*a.UNIT));self.assertEqual(x['spent_raw'],str(15*a.UNIT))
        self.assertEqual(x['refill_scenario_raw'],str(30*a.UNIT))
        self.assertEqual(x['known_output_tokens'],128)
        self.assertNotIn('refill_scenario_raw',a.report(kv,[j],now=401))
        self.assertIsNone(a.report(kv,[j,j],now=100))
        self.assertIsNone(a.report(kv,[{**j,'wallet':'other'}],now=100))
        self.assertEqual(a.report(kv,[{**j,'evidence':{**j['evidence'],'terminal_fee_agent_raw':None}}],now=100)['unknown_terminal_fee_sessions'],1)
    def test_previous_grant_not_lost_after_refill(self):
        w='5'+'A'*47
        key='initial-faucet-'+hashlib.sha256((a.GENESIS+':'+w).encode()).hexdigest()[:24]
        g={'address':w,'genesis':a.GENESIS,'status':'CHAIN_FINALIZED','tx_hash':'0x'+'1'*64,'amount_raw':str(10*a.UNIT),'block_number':100}
        kv={'wallet_address':w,key:json.dumps(g),key+'-cycle-1':json.dumps({**g,'block_number':200,'tx_hash':'0x'+'4'*64,'amount_raw':str(20*a.UNIT)})}
        j={'state':'VOUCHER_VERIFIED','wallet':w,'genesis':a.GENESIS,'grant_key':key,'channel':'0x'+'2'*64,'budget_raw':str(a.UNIT),
           'evidence':{'state':'VOUCHER_VERIFIED','channel':'0x'+'2'*64,'tx':'0x'+'3'*64,'block':101,'spent_raw':str(a.UNIT),'issued_raw':str(a.UNIT)}}
        hist=a.recent_grants(kv,[j])
        self.assertEqual([x['sessions'] for x in hist],[1,0])
        self.assertEqual(hist[0]['spent_raw'],str(a.UNIT))
        self.assertEqual(hist[1]['grant_raw'],str(20*a.UNIT))
        self.assertEqual(a.recent_grants(kv,[{**j,'evidence':{**j['evidence'],'block':201}}]),[])
if __name__=='__main__':unittest.main()
