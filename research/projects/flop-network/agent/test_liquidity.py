import unittest
from liquidity import UNIT,FEE,GRANT_CAP,plan,reserve,claim_priority,retry_delay,choose,consecutive_grants,failure_policy

class LiquidityTests(unittest.TestCase):
    def test_refill_first_uses_smallest_reviewed_escrow(self):
        from liquidity import recovery_budget,RECOVERY_MIN,LIVE_CAP
        free=8402533073565019462
        self.assertEqual(recovery_budget(free,0,1,True,UNIT//2,UNIT//2),RECOVERY_MIN)
        self.assertEqual(recovery_budget(free,0,1,True,UNIT,UNIT//2),UNIT)
        self.assertEqual(recovery_budget(free,0,1,True,35*UNIT//10,UNIT//2),35*UNIT//10)
        self.assertEqual(recovery_budget(free,0,1,True,45*UNIT//10,UNIT//2,limit=LIVE_CAP),0)
        self.assertEqual(recovery_budget(20*UNIT,0,1,True,45*UNIT//10,UNIT//2,limit=LIVE_CAP),45*UNIT//10)
        self.assertEqual(recovery_budget(free,9*UNIT,1,True,RECOVERY_MIN,UNIT//10),0)
        self.assertEqual(recovery_budget(free,0,1,True,RECOVERY_MIN,2815029322061361304),0)

    def test_refill_first_exact_fee_lower_bound(self):
        from liquidity import recovery_budget,RECOVERY_MIN
        floor=35*UNIT//10
        fee=UNIT
        threshold=floor+RECOVERY_MIN+2*fee
        self.assertEqual(recovery_budget(threshold,0,1,True,RECOVERY_MIN,fee),RECOVERY_MIN)
        self.assertEqual(recovery_budget(threshold-1,0,1,True,RECOVERY_MIN,fee),0)
        self.assertEqual(recovery_budget(floor+RECOVERY_MIN+FEE-1,0,1,True,RECOVERY_MIN,1),0)
        with self.assertRaises(ValueError):recovery_budget(10*UNIT,0,1,True,RECOVERY_MIN,0)

    def test_current_balance_pending_refill(self):
        free=8962865372539587222;spent=950000000000000000
        payments=[]
        while True:
            b=plan(free,spent,1,True,950000000000000000)
            if not b:break
            payments.append(b);free-=b+UNIT//100;spent+=b
        self.assertEqual(len(payments),2)
        self.assertGreaterEqual(free,reserve(1,True))
        self.assertLessEqual(spent,GRANT_CAP)
        self.assertGreater(spent,5*UNIT)
    def test_refill_failure_never_depletes(self):
        for count in (1,2,3,4,20):
            self.assertEqual(plan(37*UNIT//10,0,count,True,UNIT//2),0)
            self.assertEqual(reserve(count,True),35*UNIT//10)
    def test_multiple_refills_relax_floor(self):
        self.assertEqual(reserve(2,False),35*UNIT//10)
        self.assertEqual(reserve(3,False),15*UNIT//10)
        self.assertEqual(reserve(4,False),UNIT//2)
        free=10*UNIT;spent=0
        for _ in range(20):
            b=plan(free,spent,4,False,95*UNIT//100)
            if not b:break
            free-=b+UNIT//100;spent+=b
        self.assertGreater(spent,9*UNIT)
        self.assertGreaterEqual(free,UNIT//2)
    def test_conditional_larger_session_preserves_reserve_and_grant_cap(self):
        from liquidity import LIVE_CAP
        minimum=45*UNIT//10
        self.assertEqual(plan(14*UNIT,0,1,True,minimum),0)
        self.assertEqual(plan(14*UNIT,0,1,True,minimum,limit=LIVE_CAP),5*UNIT)
        self.assertEqual(plan(8*UNIT,0,1,True,minimum,limit=LIVE_CAP),0)
        self.assertEqual(plan(14*UNIT,5*UNIT,1,True,minimum,limit=LIVE_CAP),minimum)
        with self.assertRaises(ValueError):plan(14*UNIT,0,1,True,minimum,limit=10*UNIT)
    def test_amount_and_grant_cap(self):
        self.assertEqual(plan(100*UNIT,GRANT_CAP,4,False,UNIT),0)
        self.assertEqual(plan(100*UNIT,0,4,False,UNIT),35*UNIT//10)
        with self.assertRaises(ValueError):plan(-1,0,1,True,UNIT)
    def test_receipt_and_retry_priority(self):
        self.assertTrue(claim_priority({'tx_hash':'0x1'},False,False,0))
        self.assertFalse(claim_priority({'retry_at':100},True,False,99))
        self.assertTrue(claim_priority({'retry_at':100},True,False,100))
        self.assertFalse(claim_priority({'status':'REFUSED_NO_AUTO_RETRY'},True,False,100))
        self.assertTrue(claim_priority({'status':'CHAIN_FINALIZED'},True,True,100))
        self.assertFalse(claim_priority({'status':'CHAIN_FINALIZED'},True,False,100))
    def test_backoff_formats_and_limits(self):
        self.assertEqual(retry_delay({'retry_after_seconds':7200}),7200)
        self.assertEqual(retry_delay({'retryAfterSeconds':1},1),900)
        self.assertEqual(retry_delay({'status':429},1),3600)
        self.assertEqual(retry_delay({'status':403},1),3600)
        self.assertEqual(retry_delay({},99),3600)
        busy={'status':503,'reason':'faucet_busy','code':'FAUCET_REFUSED','retry_after_seconds':1}
        self.assertEqual(retry_delay(busy,16),300)
        self.assertEqual(retry_delay({**busy,'retry_after_seconds':1200},16),1200)
        self.assertEqual(retry_delay({**busy,'code':'FAUCET_OUTCOME_UNKNOWN'},16),3600)
        self.assertEqual(retry_delay({**busy,'outcome':'unknown'},16),3600)
    def test_route_success_preference_and_cooldown(self):
        routes=[{'miner':'a'},{'miner':'b'},{'miner':'c'}]
        success={'miner':'b','state':'VOUCHER_VERIFIED','created':10}
        failure={'miner':'b','state':'REFUNDED','created':20}
        self.assertEqual(choose(routes,[success],100)[0]['miner'],'b')
        self.assertEqual(choose(routes,[success,failure],100)[0]['miner'],'a')
        self.assertEqual(choose(routes,[success,failure,{**failure,'miner':'a'}],100),[])
        self.assertEqual(choose(routes,[success,failure],2000)[0]['miner'],'a')
        self.assertEqual(choose(routes,[success,failure],21621)[0]['miner'],'b')
        self.assertEqual(choose(routes,[failure]*4,100),[])
        self.assertTrue(choose(routes,[failure]*4,90000))
    def test_unsigned_prechecks_do_not_exhaust_paid_budget(self):
        now=50000
        failures=[{'miner':str(i),'state':'REFUNDED','created':now-7200-i*3600} for i in range(3)]
        pre={'miner':'pre','state':'PRECHECK_FAILED','created':now-4000}
        policy=failure_policy(failures+[pre],now)
        self.assertEqual(policy['paid_24h'],3)
        self.assertEqual(policy['precheck_24h'],1)
        self.assertFalse(policy['blocked'])
        self.assertTrue(choose([{'miner':'fresh'}],failures+[pre],now))
        self.assertTrue(failure_policy(failures+[{**pre,'channel':'unknown'}],now)['blocked'])
        self.assertTrue(failure_policy([{'miner':'a','state':'PRECHECK_FAILED','created':now-100},{'miner':'b','state':'PRECHECK_FAILED','created':now-200}],now)['blocked'])
    def test_verified_fee_only_maintenance_does_not_block_compute(self):
        now=100000
        j={'state':'PRECHECK_FAILED','reason':'PREPARED_NONCE_RETIRED_NO_OPEN','channel':'id',
           'miner':'m','created':now-10,'before_nonce':'7','before_voucher':'9',
           'nonce_fence':{'tx':'t','nonce':'7','free_raw':'100'},
           'reconciliation':{'state':'PREPARED_NONCE_RETIRED','channel':'id','tx':'t',
              'finalized':True,'exact_remark':True,'success':True,'no_compute_events':True,
              'channel_absent':True,'pool_clear':True,'spent_raw':'0','reserved_raw':'0',
              'voucher_raw':'9','nonce_before':'7','nonce_after':'8','fee_raw':'2','free_raw':'98'}}
        r=failure_policy([j],now)
        self.assertEqual(r['paid_24h'],0)
        self.assertEqual(r['all_30m'],0)
        self.assertEqual(r['maintenance_24h'],1)
        self.assertEqual(r['maintenance_fee_raw'],'2')
        self.assertFalse(r['blocked'])
        self.assertEqual(r['quarantine'],{})
        for k,v in [('finalized',False),('spent_raw','1'),('fee_raw','1'),('nonce_after','9')]:
            bad={**j,'reconciliation':{**j['reconciliation'],k:v}}
            self.assertEqual(failure_policy([bad],now)['paid_24h'],1)
    def test_verified_cadence_resets_after_gap(self):
        h=3600*1000;t=1000000
        self.assertEqual(consecutive_grants([t,t+24*h,t+48*h,t+72*h]),4)
        self.assertEqual(consecutive_grants([t,t+24*h,t+70*h]),1)
        self.assertEqual(consecutive_grants([t,t]),1)
        self.assertEqual(consecutive_grants([t,None]),1)
    def test_failure_cooldown_begins_at_terminal(self):
        routes=[{'miner':'a'},{'miner':'b'}]
        x={'miner':'a','state':'REFUNDED','created':100,'phase_at_epoch':2000}
        self.assertEqual(choose(routes,[x],2100)[0]['miner'],'b')
    def test_budget_invariants_grid(self):
        for g in range(1,6):
            for risk in (False,True):
                for f in range(0,31):
                    for s in range(0,20):
                        free=f*UNIT//2;spent=s*UNIT//2
                        b=plan(free,spent,g,risk,95*UNIT//100)
                        if b:
                            self.assertGreaterEqual(b,95*UNIT//100)
                            self.assertLessEqual(b,35*UNIT//10)
                            self.assertGreaterEqual(free-b,reserve(g,risk)+FEE)
                            self.assertLessEqual(spent+b,GRANT_CAP)
if __name__=='__main__':unittest.main()
