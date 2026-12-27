import unittest
from liquidity import UNIT,FEE,CAP,plan,reserve,claim_priority,retry_delay,choose,consecutive_grants,failure_policy

class LiquidityTests(unittest.TestCase):
    def test_compute_budget_counts_paid_exposure_and_holds_elevated_after_refund(self):
        from liquidity import compute_fee_headroom
        fee={'code':'FEE_ESTIMATED','open_raw':str(UNIT),'recovery_raw':str(14*UNIT//10)}
        paid=dict(state='VOUCHER_VERIFIED',channel='c',compute_yield_policy=1,fee_check=fee,phase_at_epoch=200)
        unsigned={**paid,'state':'PRECHECK_FAILED','channel':None}
        refunded={**paid,'state':'REFUNDED'}
        self.assertEqual(compute_fee_headroom([unsigned,paid],300),(26*UNIT//10,False))
        self.assertEqual(compute_fee_headroom([refunded,paid,unsigned],300),(UNIT//5,True))
        self.assertEqual(compute_fee_headroom([refunded],86600),(5*UNIT,False))

    def test_ack_expiry_allows_only_one_fresh_alternate(self):
        from liquidity import ack_recovery_context, ack_recovery_route
        f=dict(state='REFUNDED',compute_yield_policy=1,phase_at_epoch=200,channel='c',
               miner='old',endpoint='old-e',sdk_error_phase='CHANNEL_PREPARED',
               fee_check=dict(open_raw=str(UNIT),recovery_raw=str(UNIT)),
               evidence=dict(ok=True,state='REFUNDED',terminal_event='ForceOpenExpired',
                             tx='t',channel='c',issued_raw='0',miner_paid_raw='0'))
        key=ack_recovery_context([f],300)
        self.assertEqual(key,('old','old-e'))
        ready=dict(miner='new',endpoint='new-e',recovery_ready=True,waiting=0,free_slots=2,settled1h=5)
        self.assertTrue(ack_recovery_route(ready,key))
        self.assertFalse(ack_recovery_route({**ready,'miner':'old'},key))
        self.assertFalse(ack_recovery_route({**ready,'waiting':1},key))
        self.assertFalse(ack_recovery_route({**ready,'settled1h':0},key))
        self.assertIsNone(ack_recovery_context([f,f],300))
        self.assertIsNone(ack_recovery_context([{**f,'evidence':{**f['evidence'],'terminal_event':'TimedOutRefunded'}}],300))
        self.assertIsNone(ack_recovery_context([f],86600))

    def test_signed_budget_keeps_previous_force_cost_in_same_window(self):
        from liquidity import signed_fee_headroom
        attempt=dict(compute_yield_policy=1,channel='c',state='REFUNDED',phase_at_epoch=200,
                     fee_check=dict(code='FEE_ESTIMATED',open_raw=str(UNIT),recovery_raw=str(12*UNIT//10)))
        self.assertEqual(signed_fee_headroom([attempt,attempt],300),76*UNIT//10)
        self.assertEqual(signed_fee_headroom([{**attempt,'fee_check':{}}],300),0)
        self.assertEqual(signed_fee_headroom([attempt],86600),12*UNIT)

    def test_signed_budget_reserves_failed_cost_not_verified_positive_work(self):
        from liquidity import signed_fee_headroom
        base=dict(compute_yield_policy=1,channel='c',state='VOUCHER_VERIFIED',phase_at_epoch=200,
                  fee_check=dict(code='FEE_ESTIMATED',open_raw=str(UNIT),recovery_raw=str(12*UNIT//10)))
        evidence=dict(ok=True,state='VOUCHER_VERIFIED',terminal_event='Settled',channel='c',
                      tx='0x'+'a'*64,block=123,issued_raw='1',miner_paid_raw='1')
        success={**base,'evidence':evidence}
        self.assertEqual(signed_fee_headroom([success],300),12*UNIT)
        for k,v in [('issued_raw','0'),('miner_paid_raw','0'),('channel','different'),('block',0),('tx','bad')]:
            self.assertEqual(signed_fee_headroom([{**base,'evidence':{**evidence,k:v}}],300),98*UNIT//10)
        self.assertEqual(signed_fee_headroom([{**base,'state':'REFUNDED','evidence':evidence}],300),98*UNIT//10)

    def test_proven_route_credit_is_exact_and_revoked_by_paid_failure(self):
        from liquidity import proven_retry_routes,route_fee_headroom
        route=dict(miner='m',endpoint='e',model='x')
        proof=dict(**route,compute_yield_policy=1,channel='c',state='VOUCHER_VERIFIED',
                   phase_at_epoch=200,before_runtime=1014058,sdk_version='0.18.0',
                   evidence=dict(ok=True,state='VOUCHER_VERIFIED',terminal_event='Settled',
                                 channel='c',tx='0x'+'a'*64,block=123,issued_raw='1',miner_paid_raw='1'))
        history=[proof]
        routes=proven_retry_routes(history,300,1014058,'0.18.0')
        self.assertEqual(routes,{('m','e','x')})
        self.assertEqual(route_fee_headroom(route,UNIT, routes,6*UNIT),3*UNIT)
        self.assertEqual(route_fee_headroom({**route,'endpoint':'other'},UNIT,routes,6*UNIT),UNIT)
        self.assertEqual(proven_retry_routes(history,300,1014057,'0.18.0'),set())
        self.assertEqual(proven_retry_routes(history,300,1014058,'0.17.0'),set())
        self.assertEqual(proven_retry_routes(history,86700,1014058,'0.18.0'),set())
        failure={**proof,'state':'REFUNDED','phase_at_epoch':250,'endpoint':'other'}
        self.assertEqual(proven_retry_routes([proof,failure],300,1014058,'0.18.0'),set())
        unpaid={**failure,'channel':None,'state':'PRECHECK_FAILED'}
        self.assertEqual(proven_retry_routes([proof,unpaid],300,1014058,'0.18.0'),routes)
        self.assertEqual(proven_retry_routes([proof,{**failure,'state':'PRECHECK_FAILED',
                         'reason':'SIGNED_OPEN_CAPACITY_REJECTED_FINALIZED'}],300,1014058,'0.18.0'),set())
        self.assertEqual(proven_retry_routes([proof,{**proof,'evidence':{**proof['evidence'],'issued_raw':'0'}}],300,1014058,'0.18.0'),set())

    def test_native_review_admission_is_route_specific_and_proven(self):
        from liquidity import use_native_review,direct_output_cap
        r=dict(miner='m',endpoint='e',model='x',signed_offer={'max_turns':2,'max_duration':'500','native_window_ready':True})
        proven={('m','e','x')}
        self.assertTrue(use_native_review(r,proven,[],1014058))
        self.assertFalse(use_native_review(r,set(),[],1014058))
        self.assertTrue(use_native_review(r,set(),[],1014058,proven))
        self.assertFalse(use_native_review(r,set(),[],1014057,proven))
        self.assertEqual(direct_output_cap(r,set(),1014058,proven),2048)
        self.assertFalse(use_native_review(r,proven,[],1014057))
        self.assertFalse(use_native_review({**r,'signed_offer':{'max_turns':1,'max_duration':'500'}},proven,[],1014058))
        bad={**r,'before_runtime':1014058,'sdk_version':'0.18.0','long_workload':True,
             'long_session':{'broadcast':True,'turns':0}}
        self.assertFalse(use_native_review(r,proven,[bad],1014058))
        self.assertFalse(use_native_review(r,set(),[bad],1014058,proven))
        self.assertTrue(use_native_review(r,proven,[{**bad,'miner':'other'}],1014058))
        self.assertEqual(direct_output_cap(r,proven,1014058),2048)
        self.assertEqual(direct_output_cap(r,set(),1014058),1024)
        self.assertEqual(direct_output_cap(r,proven,1014057),1024)

    def test_peer_retry_is_one_credit_and_exact_model_evidence(self):
        from liquidity import peer_model_rank,peer_retry_candidate,peer_retry_credit
        model='0x'+'a'*64
        route={'miner':'m','catalog_model_hash':model,'catalog_precision':2,'operator_ready':True,'live_terms':True}
        def r(n,amount,**kw):
            return {'channel':'0x'+str(n)*64,'model_hash':model,'precision':2,'voucher_raw':str(amount),**kw}
        rows=[r(1,100),r(2,300),{**r(3,900),'model_hash':'0x'+'b'*64}]
        self.assertEqual(peer_model_rank(route,rows),(False,-400,-2))
        self.assertTrue(peer_retry_candidate(route,rows,set()))
        self.assertFalse(peer_retry_candidate(route,rows,{'m'}))
        self.assertFalse(peer_retry_candidate({**route,'catalog_precision':1},rows,set()))
        self.assertFalse(peer_retry_candidate(route,[rows[0],rows[0]],set()))
        from liquidity import peer_native_candidate
        independent=[{**rows[0],'peer_agent':'0x'+'1'*64},{**rows[1],'peer_agent':'0x'+'2'*64}]
        self.assertTrue(peer_native_candidate(route,independent,set()))
        self.assertFalse(peer_native_candidate(route,[independent[0],{**independent[1],'peer_agent':independent[0]['peer_agent']}],set()))
        self.assertFalse(peer_native_candidate(route,rows,set()))
        self.assertFalse(peer_retry_candidate({**route,'operator_ready':False},rows,set()))
        j=dict(compute_yield_policy=1,channel='c',state='VOUCHER_VERIFIED',phase_at_epoch=200,
               before_runtime=1014058,sdk_version='0.18.0',
               evidence=dict(ok=True,state='VOUCHER_VERIFIED',terminal_event='Settled',channel='c',
                             tx='0x'+'a'*64,block=123,issued_raw='1',miner_paid_raw='1'))
        self.assertTrue(peer_retry_credit([j],300,1014058,'0.18.0'))
        self.assertFalse(peer_retry_credit([j,{**j,'state':'REFUNDED','phase_at_epoch':250}],300,1014058,'0.18.0'))
        self.assertTrue(peer_retry_credit([j,{**j,'state':'PRECHECK_FAILED','channel':None,'phase_at_epoch':250}],300,1014058,'0.18.0'))
        self.assertFalse(peer_retry_credit([j],300,1014057,'0.18.0'))
    def test_actual_wallet_affordability_replaces_fixed_daily_fee_cap(self):
        from liquidity import exact_fee_capacity,busy_refill_yield,exact_signed_minimum
        self.assertEqual(exact_fee_capacity(71*UNIT,UNIT,5*UNIT),65*UNIT)
        self.assertEqual(exact_signed_minimum(UNIT,2*UNIT,60*UNIT),2*UNIT)
        self.assertEqual(exact_signed_minimum(4*UNIT,5*UNIT,60*UNIT),5*UNIT)
        self.assertEqual(exact_signed_minimum(UNIT,None,60*UNIT),0)
        self.assertEqual(exact_signed_minimum(UNIT,61*UNIT,60*UNIT),0)
        self.assertEqual(exact_fee_capacity(UNIT,UNIT,UNIT),0)
        j={'status':'SAME_NONCE_RECONCILIATION_PENDING','reason':'faucet_busy','return_code':1,
           'last_attempt_epoch':1000,'retry_at':1300,'last_response_fields':{'status':503,'code':'FAUCET_REFUSED','reason':'faucet_busy','retryable':True}}
        self.assertTrue(busy_refill_yield(j,1300,'',71*UNIT,5*UNIT))
        self.assertFalse(busy_refill_yield(j,1300,'1000',71*UNIT,5*UNIT))
        self.assertFalse(busy_refill_yield(j,1299,'',71*UNIT,5*UNIT))
        self.assertFalse(busy_refill_yield(j,1300,'',5*UNIT,5*UNIT))
        self.assertFalse(busy_refill_yield({**j,'tx_hash':'known'},1300,'',71*UNIT,5*UNIT))
        self.assertFalse(busy_refill_yield({**j,'receipt_status':'ASYNC_PENDING'},1300,'',71*UNIT,5*UNIT))
    def test_only_finalized_exact_route_work_counts_toward_compute_rate(self):
        from liquidity import verified_compute_rate
        route=dict(miner='m',endpoint='e',model='x')
        verified={**route,'state':'VOUCHER_VERIFIED','channel':'c','created':100,'phase_at_epoch':150,
                  'evidence':dict(state='VOUCHER_VERIFIED',channel='c',tx='t',aggregate_gn='10000')}
        self.assertEqual(verified_compute_rate(route,[verified],200),-200)
        self.assertEqual(verified_compute_rate({**route,'model':'other'},[verified],200),0)
        self.assertEqual(verified_compute_rate(route,[{**verified,'state':'REFUNDED'}],200),0)

    def test_refill_first_uses_smallest_reviewed_escrow(self):
        from liquidity import recovery_budget,RECOVERY_MIN
        free=8402533073565019462
        self.assertEqual(recovery_budget(free,0,1,True,UNIT//2,UNIT//2),RECOVERY_MIN)
        self.assertEqual(recovery_budget(free,0,1,True,UNIT,UNIT//2),UNIT)
        self.assertEqual(recovery_budget(free,0,1,True,35*UNIT//10,UNIT//2),35*UNIT//10)
        self.assertEqual(recovery_budget(free,0,1,True,45*UNIT//10,UNIT//2),0)
        self.assertEqual(recovery_budget(free,0,1,True,45*UNIT//10,UNIT//2,limit=None),45*UNIT//10)
        self.assertEqual(recovery_budget(free,100*UNIT,1,True,RECOVERY_MIN,UNIT//10),RECOVERY_MIN)
        self.assertEqual(recovery_budget(free,0,1,True,RECOVERY_MIN,2815029322061361304),0)

    def test_refill_first_exact_fee_lower_bound(self):
        from liquidity import recovery_budget,RECOVERY_MIN
        floor=UNIT
        fee=UNIT
        threshold=floor+RECOVERY_MIN+4*fee
        self.assertEqual(recovery_budget(threshold,0,1,True,RECOVERY_MIN,fee),RECOVERY_MIN)
        self.assertEqual(recovery_budget(threshold-1,0,1,True,RECOVERY_MIN,fee),0)
        self.assertEqual(recovery_budget(floor+RECOVERY_MIN+FEE-1,0,1,True,RECOVERY_MIN,1),0)
        with self.assertRaises(ValueError):recovery_budget(10*UNIT,0,1,True,RECOVERY_MIN,0)

    def test_observed_quote_removes_duplicate_conservative_buffer(self):
        from liquidity import recovery_budget,estimated_fee_buffer,RECOVERY_MIN
        fee=UNIT
        prior={'code':'FEE_ESTIMATED','runtime':1014049,'open_raw':str(UNIT//2),'recovery_raw':str(UNIT)}
        buf=estimated_fee_buffer(fee,prior,1014049)
        self.assertEqual(buf,3*UNIT)
        self.assertEqual(estimated_fee_buffer(fee,prior,1014047),4*UNIT)
        self.assertEqual(estimated_fee_buffer(fee,{**prior,'code':'FEE_QUOTE_UNVERIFIED'},1014049),4*UNIT)
        free=UNIT+RECOVERY_MIN+buf
        self.assertEqual(recovery_budget(free,0,1,True,RECOVERY_MIN,fee,fee_buffer=buf),RECOVERY_MIN)
        self.assertEqual(recovery_budget(free,0,1,True,RECOVERY_MIN,fee),0)
        self.assertEqual(recovery_budget(free-1,0,1,True,RECOVERY_MIN,fee,fee_buffer=buf),0)
        self.assertEqual(recovery_budget(free,0,1,True,RECOVERY_MIN,fee,fee_buffer=FEE),RECOVERY_MIN)

    def test_recent_exact_route_settlement_quality(self):
        from liquidity import settlement_rank
        route={'miner':'m','endpoint':'https://m.example','model':'qwen/qwen3-8b'}
        def row(state,stamp):
            return {**route,'state':state,'created':stamp,'channel':'c','evidence':{'state':state,'channel':'c','tx':'t'}}
        good=row('VOUCHER_VERIFIED',100)
        bad=row('REFUNDED',200)
        self.assertEqual(settlement_rank(route,[good],300),(0,-1))
        self.assertEqual(settlement_rank(route,[good,bad],300),(2,-1))
        self.assertEqual(settlement_rank(route,[good,bad,row('VOUCHER_VERIFIED',250)],300),(0,-2))
        self.assertEqual(settlement_rank({**route,'model':'other'},[good],300),(1,0))
        self.assertEqual(settlement_rank(route,[{**good,'evidence':None}],300),(1,0))
        self.assertEqual(settlement_rank(route,[good],90000),(1,0))

    def test_current_balance_pending_refill(self):
        free=4833234611197432695;spent=35*UNIT//10
        b=plan(free,spent,1,True,950000000000000000,limit=None,fee_buffer=56131622780000000)
        self.assertEqual(b,free-UNIT-56131622780000000)
        self.assertGreater(b,35*UNIT//10)
        self.assertEqual(plan(free,spent,1,True,UNIT),CAP)

    def test_refill_failure_never_depletes(self):
        for count in (1,2,3,4,20):
            self.assertEqual(plan(UNIT+FEE,0,count,True,UNIT//2),0)
            self.assertEqual(reserve(count,True),UNIT)

    def test_multiple_refills_relax_floor(self):
        self.assertEqual(reserve(2,False),UNIT)
        self.assertEqual(reserve(3,False),UNIT//2)
        self.assertEqual(reserve(4,False),UNIT//2)
        free=10*UNIT;spent=0
        for _ in range(20):
            b=plan(free,spent,4,False,95*UNIT//100)
            if not b:break
            free-=b+UNIT//100;spent+=b
        self.assertGreater(spent,8*UNIT)
        self.assertGreaterEqual(free,UNIT//2)

    def test_live_terms_remove_fixed_cap_and_preserve_chain_floor(self):
        minimum=45*UNIT//10
        self.assertEqual(plan(14*UNIT,0,1,True,minimum),0)
        self.assertEqual(plan(14*UNIT,0,1,True,minimum,limit=None),14*UNIT-UNIT-FEE)
        self.assertEqual(plan(14*UNIT,50*UNIT,1,True,minimum,limit=None,floor=2*UNIT,fee_buffer=UNIT),11*UNIT)
        self.assertEqual(plan(5*UNIT,0,1,True,minimum,limit=None),0)
        with self.assertRaises(ValueError):plan(14*UNIT,0,1,True,minimum,limit=0)

    def test_no_grant_spend_cap(self):
        self.assertEqual(plan(100*UNIT,100*UNIT,4,False,UNIT,limit=None),100*UNIT-UNIT//2-FEE)
        self.assertEqual(plan(100*UNIT,100*UNIT,4,False,UNIT),CAP)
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
        self.assertEqual(retry_delay({},99),900)
        busy={'status':503,'reason':'faucet_busy','code':'FAUCET_REFUSED','retry_after_seconds':1}
        self.assertEqual(retry_delay(busy,16),300)
        self.assertEqual(retry_delay({**busy,'retry_after_seconds':1200},16),1200)
        self.assertEqual(retry_delay({**busy,'code':'FAUCET_OUTCOME_UNKNOWN'},16),900)
        self.assertEqual(retry_delay({**busy,'outcome':'unknown'},16),900)
        self.assertEqual(retry_delay({**busy,'retryable':True},16),300)
        self.assertEqual(retry_delay({**busy,'retry_after_seconds':'1200'},16),1200)
    def test_route_success_preference_and_cooldown(self):
        routes=[{'miner':'a'},{'miner':'b'},{'miner':'c'}]
        success={'miner':'b','state':'VOUCHER_VERIFIED','created':10}
        failure={'miner':'b','state':'REFUNDED','created':20}
        self.assertEqual(choose(routes,[success],100)[0]['miner'],'b')
        self.assertEqual(choose(routes,[success,failure],100)[0]['miner'],'a')
        self.assertEqual(choose(routes,[success,failure,{**failure,'miner':'a'}],100)[0]['miner'],'c')
        self.assertEqual(choose(routes,[success,failure],621)[0]['miner'],'b')
        self.assertEqual(choose(routes,[success,failure],21621)[0]['miner'],'b')
        self.assertEqual(choose(routes,[failure]*4,100)[0]['miner'],'a')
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
        self.assertFalse(failure_policy(failures+[{**pre,'channel':'unknown'}],now)['blocked'])
        self.assertFalse(failure_policy([{'miner':'a','state':'PRECHECK_FAILED','created':now-100},{'miner':'b','state':'PRECHECK_FAILED','created':now-200}],now)['blocked'])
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
    def test_rpc_precheck_does_not_quarantine_miner(self):
        j={'state':'PRECHECK_FAILED','created':100,'miner':'a','reason':'RPC_BACKEND_SYNCING'}
        r=failure_policy([j,{**j,'reason':'FEE_RPC_RPC_FINALITY_STALE'}],110)
        self.assertEqual(r['rpc_24h'],2)
        self.assertEqual(r['precheck_24h'],0)
        self.assertEqual(r['quarantine'],{})
        self.assertEqual(r['all_30m'],0)
        self.assertEqual(choose([{'miner':'a'}],[j],110),[{'miner':'a'}])
        self.assertEqual(failure_policy([{**j,'state':'REFUNDED','channel':'x'}],110)['paid_24h'],1)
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
if __name__=='__main__':unittest.main()


class ExactFeeReserveRegression(unittest.TestCase):
    def test_real_quote_fits_one_recovery_not_two(self):
        from liquidity import UNIT,plan,estimated_fee_buffer,exact_fee_capacity
        free=7*UNIT; floor=UNIT; escrow=25*UNIT//10
        opening=137*UNIT//100; recovery=139*UNIT//100
        prior={'code':'FEE_ESTIMATED','runtime':1014058,'open_raw':str(opening),'recovery_raw':str(recovery)}
        buffer=estimated_fee_buffer(recovery,prior,1014058)
        self.assertEqual(buffer,opening+recovery)
        self.assertEqual(plan(free,0,3,True,escrow,limit=None,floor=floor,fee_buffer=2*buffer),0)
        self.assertGreaterEqual(plan(free,0,3,True,escrow,limit=None,floor=floor,fee_buffer=buffer),escrow)
        self.assertGreaterEqual(exact_fee_capacity(free,floor,escrow),buffer)
        self.assertEqual(plan(floor+escrow+buffer-1,0,3,True,escrow,limit=None,floor=floor,fee_buffer=buffer),0)
