"""Synthetic offline watchdog acceptance; no chain, mail send or signing."""
import json,sqlite3,tempfile,unittest
from pathlib import Path
import cycle,runtime,mail,scored_health as health
W='5DRhi7dvWicmgUPfKpxdV5p4kxXiQUbLUFXtwp4EcAWLtu4D'
class BusinessHealth(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.folder=Path(self.temp.name)
        self.c=sqlite3.connect(':memory:');self.c.row_factory=sqlite3.Row
        runtime.ensure_state(self.c);mail.init(self.c)
        cycle.put(self.c,'scored_enabled','true')
        cycle.put(self.c,'wallet_address',W)
        self.j={'wallet':W,'genesis':cycle.GENESIS,'created':1000,'state':'CHANNEL_PREPARED','channel':'0x'+'a'*64}
        self.f=self.folder/'attempt-1.json'
        self.save()
    def tearDown(self):self.c.close();self.temp.cleanup()
    def save(self):self.f.write_text(json.dumps(self.j))
    def observe(self,t,ev):
        return health.observe(self.c,folder=self.folder,clock=lambda:t,call=lambda *a:ev)
    def count(self):return self.c.execute('SELECT COUNT(*) FROM flop_mail').fetchone()[0]
    def test_normal_silent_and_delay_dedup(self):
        ev={'ok':True,'state':'OPEN','height':200,'deadline':1000,'zero_output':True,'voucher_raw':'0'}
        self.assertEqual(self.observe(1100,ev),'OPEN');self.assertEqual(self.count(),0)
        self.assertEqual(self.observe(1481,ev),'OUTPUT_DELAY')
        self.assertEqual(self.observe(5000,ev),'OUTPUT_DELAY');self.assertEqual(self.count(),1)
    def test_expired_and_refund_stall(self):
        ev={'ok':True,'state':'OPEN','height':1020,'deadline':1000,'zero_output':True}
        self.assertEqual(self.observe(2200,ev),'EXPIRED_WAITING_RECOVERY')
        self.assertEqual(self.observe(3500,ev),'REFUND_STALLED')
        self.assertEqual(self.count(),2)
    def test_ack_delay_and_output_verified_not_misclassified(self):
        self.assertEqual(self.observe(1301,{'ok':True,'state':'PENDING_ACK','height':200,'deadline':1000,'zero_output':True}),'ACK_DELAY')
        self.j.update(state='OUTPUT_VERIFIED',phase_at_epoch=1400);self.save()
        ev={'ok':True,'state':'OPEN','height':500,'deadline':1000,'zero_output':True}
        self.assertEqual(self.observe(1481,ev),'OPEN')
        self.assertEqual(self.observe(1701,ev),'SETTLEMENT_DELAY')
    def test_terminal_observation_does_not_mutate_journal_or_count_spend(self):
        before=self.f.read_text()
        self.assertEqual(self.observe(2000,{'ok':True,'state':'VOUCHER_VERIFIED','voucher_raw':'950000000000000000'}),'VOUCHER_VERIFIED')
        self.assertEqual(self.f.read_text(),before)
        self.assertEqual(self.c.execute('SELECT COUNT(*) FROM session_attempts').fetchone()[0],0)
        self.assertEqual(self.count(),0)
    def test_budget_exhaustion_once_and_normal_claim_wait_silent(self):
        self.j['state']='REFUNDED';self.save()
        cycle.put(self.c,'scored_status','SCORED_FAILURE_BUDGET_REACHED')
        self.assertEqual(self.observe(2000,None),'SCORED_FAILURE_BUDGET_REACHED')
        self.observe(3000,None);self.assertEqual(self.count(),1)
        self.j['state']='VOUCHER_VERIFIED';self.save()
        cycle.put(self.c,'scored_status','SCORED_GRANT_COMPLETED')
        self.assertEqual(self.observe(100000,None),'VOUCHER_VERIFIED')
        self.assertEqual(self.count(),1)
    def test_fee_retry_incident_survives_new_attempts_and_state_changes(self):
        self.j.update(state='PRECHECK_FAILED',reason='FEE_RESERVE_INSUFFICIENT',grant_key='cycle-1')
        self.j.pop('channel');self.save()
        cycle.put(self.c,'cycle_active_claim_key','cycle-1')
        cycle.put(self.c,'scored_status','SCORED_FEE_PREFLIGHT_BLOCKED')
        cycle.put(self.c,'scored_fee_report',json.dumps({'code':'FEE_RESERVE_INSUFFICIENT'}))
        self.observe(2000,None);self.assertEqual(self.count(),1)
        for i in range(2,8):
            (self.folder/f'attempt-{i}.json').write_text(json.dumps({**self.j,'created':1000+i*100}))
            cycle.put(self.c,'scored_status','SCORED_PRECHECK_FAILED' if i%2 else 'SCORED_FEE_PREFLIGHT_BLOCKED')
            self.observe(2000+i*100,None)
        self.assertEqual(self.count(),1)
        (self.folder/'attempt-success.json').write_text(json.dumps({**self.j,'created':4000,'state':'VOUCHER_VERIFIED'}))
        (self.folder/'attempt-after.json').write_text(json.dumps({**self.j,'created':4100}))
        self.observe(4200,None);self.assertEqual(self.count(),2)
    def test_existing_legacy_fee_notice_prevents_upgrade_duplicate(self):
        self.j.update(state='PRECHECK_FAILED',reason='FEE_RESERVE_INSUFFICIENT',grant_key='cycle-1')
        self.j.pop('channel');self.save()
        cycle.put(self.c,'cycle_active_claim_key','cycle-1')
        health.alert(self.c,self.f.name,'MINER_PREFLIGHT_FAILED','old fee notice')
        (self.folder/'attempt-2.json').write_text(json.dumps({**self.j,'created':1500}))
        cycle.put(self.c,'scored_status','SCORED_FEE_PREFLIGHT_BLOCKED')
        cycle.put(self.c,'scored_fee_report',json.dumps({'code':'FEE_RESERVE_INSUFFICIENT'}))
        self.observe(2000,None);self.assertEqual(self.count(),1)
    def test_finalized_maintenance_is_progress_not_miner_failure(self):
        self.j.update(state='PRECHECK_FAILED',reason='PREPARED_NONCE_RETIRED_NO_OPEN',
                      phase_at_epoch=10000,before_nonce='7',before_voucher='9',
                      nonce_fence={'tx':'t','nonce':'7','free_raw':'100'},
                      reconciliation={'state':'PREPARED_NONCE_RETIRED','channel':self.j['channel'],'tx':'t',
                          'finalized':True,'exact_remark':True,'success':True,'no_compute_events':True,
                          'channel_absent':True,'pool_clear':True,'spent_raw':'0','reserved_raw':'0',
                          'voucher_raw':'9','nonce_before':'7','nonce_after':'8','fee_raw':'2','free_raw':'98'})
        self.save()
        cycle.put(self.c,'scored_status','SCORED_PREPARED_NONCE_RETIRED')
        self.assertEqual(self.observe(10001,None),'PREPARED_NONCE_RETIRED')
        self.assertEqual(self.observe(10100,None),'PREPARED_NONCE_RETIRED')
        self.assertEqual(self.count(),0)
    def test_reconciled_unfunded_intent_is_progress_not_another_failure_mail(self):
        self.j.update(state='PRECHECK_FAILED',channel=None,
                      reason='SDK_PRE_FUNDING_ABORT_RECONCILED',
                      phase_at_epoch=10000,
                      reconciliation={'state':'PRE_FUNDING_RECONCILED','spent_raw':'0'})
        self.save()
        cycle.put(self.c,'scored_status','SCORED_PRECHECK_FAILED')
        self.assertEqual(self.observe(10001,None),'PRE_FUNDING_RECONCILED')
        self.assertEqual(self.count(),0)
        self.assertEqual(self.observe(10100,None),'PRE_FUNDING_RECONCILED')
        self.assertEqual(self.count(),0)
    def test_no_signing_or_recovery_from_watchdog(self):
        def call(script,args,timeout):
            self.assertEqual(script,'scored_session.cjs');self.assertEqual(args[0],'inspect')
            return {'ok':True,'state':'OPEN','height':1001,'deadline':900,'zero_output':True}
        health.observe(self.c,folder=self.folder,clock=lambda:5000,call=call)
        self.assertEqual(self.count(),1)
    def test_funded_idle_alert_once(self):
        self.f.unlink()
        cycle.put(self.c,'wallet_free_flop','9')
        self.assertEqual(self.observe(1000,None),'UNVERIFIED')
        self.assertEqual(self.observe(4599,None),'UNVERIFIED')
        self.assertEqual(self.observe(4600,None),'SCORING_IDLE')
        self.assertEqual(self.observe(9000,None),'SCORING_IDLE')
        self.assertEqual(self.count(),1)
    def test_overdue_refill_not_hidden_by_reserve_or_previous_success(self):
        self.j['state']='VOUCHER_VERIFIED';self.save()
        cycle.put(self.c,'scored_status','SCORED_RESERVE_HOLD')
        for k,v in {'faucet_claim_status':'SAME_NONCE_RECONCILIATION_PENDING','faucet_claim_nonce':'123',
                    'cycle_active_claim_key':'cycle-1','faucet_claim_retry_at':'1200',
                    'faucet_claim_at':'1970-01-01T00:16:40Z','faucet_claim_gate':'BLOCKED_OR_BACKOFF'}.items():cycle.put(self.c,k,v)
        self.observe(2099,None);self.assertEqual(self.count(),0)
        self.observe(2100,None);self.assertEqual(self.count(),1)
        self.assertEqual(cycle.get(self.c,'faucet_health'),'RETRY_OVERDUE')
        cycle.put(self.c,'faucet_claim_nonce','124')
        self.observe(2500,None);self.assertEqual(self.count(),1)
        cycle.put(self.c,'faucet_claim_retry_at','3000')
        self.observe(2600,None);self.assertEqual(cycle.get(self.c,'faucet_health'),'REFILL_PENDING')
    def test_previous_voucher_does_not_mask_funded_idle(self):
        self.j['state']='VOUCHER_VERIFIED';self.save()
        for k,v in {'scored_status':'SCORED_VOUCHER_VERIFIED','wallet_free_flop':'9',
                    'scored_reserve_raw':'3500000000000000000',
                    'scored_grant_spent_raw':'1000000000000000000'}.items():cycle.put(self.c,k,v)
        self.observe(1000,None);self.assertEqual(self.count(),0)
        self.assertEqual(self.observe(4600,None),'SCORING_IDLE')
        self.assertEqual(self.count(),1)
    def test_superseded_read_is_silent(self):
        def call(*a):
            self.j['state']='REFUNDED';self.save()
            return {'ok':True,'state':'OPEN','height':1001,'deadline':900,'zero_output':True}
        self.assertEqual(health.observe(self.c,folder=self.folder,clock=lambda:5000,call=call),'OBSERVATION_SUPERSEDED')
        self.assertEqual(self.count(),0)
if __name__=='__main__':unittest.main()
