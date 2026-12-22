"""Offline scored ledger verification tests; never connect or sign."""
import json,sqlite3,unittest
import runtime,mail,cycle,scored,faucet
W='5DRhi7dvWicmgUPfKpxdV5p4kxXiQUbLUFXtwp4EcAWLtu4D'
M='5HTMLnhawEEXBdmUc8sswUK3KhFxZ9at7VgWdcJS2oNo3RT8'
H='0x'+'a'*64
class ScoredTests(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(':memory:');self.c.row_factory=sqlite3.Row
        runtime.ensure_state(self.c);mail.init(self.c)
        self.key=faucet.base_claim_key(W)
        cycle.put(self.c,self.key,json.dumps({'status':'CHAIN_FINALIZED','address':W,'genesis':cycle.GENESIS,'block_number':10,'timestamp_ms':1000000}))
        self.j={'wallet':W,'miner':M,'grant_key':self.key,'channel':H,'budget_raw':'950000000000000000','endpoint':'https://worker.example','model':'test/model'}
        self.ev={'state':'VOUCHER_VERIFIED','channel':H,'tx':'0x'+'b'*64,'issued_raw':'950000000000000000','spent_raw':'950000000000000000','block':20}
    def tearDown(self):self.c.close()
    def test_runtime_cli_pairs(self):
        self.assertTrue(scored.runtime_cli_allowed('1014049','0.11.1'))
        self.assertTrue(scored.runtime_cli_allowed('1014057','0.12.2'))
        self.assertFalse(scored.runtime_cli_allowed('1014057','0.11.1'))
        self.assertTrue(scored.runtime_cli_allowed('1014047','0.11.0'))
        self.assertTrue(scored.runtime_cli_allowed('1014047','0.11.1'))
        self.assertTrue(scored.runtime_cli_allowed('1014042','0.10.5'))
        for spec,version in [('1014049','0.11.0'),('1014048','0.11.1'),('1014050','0.11.1'),('1014049','0.11.2'),('unknown','0.11.0')]:
            self.assertFalse(scored.runtime_cli_allowed(spec,version))

    def test_current_runtime_no_fixed_escrow_or_fee_cap_and_probe_never_becomes_payment(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from types import SimpleNamespace
        from liquidity import UNIT
        cycle.put(self.c,'scored_enabled','true');cycle.put(self.c,'scored_runtime_effective_spec','1014058')
        route={'miner':M,'endpoint':'https://worker.example','model':'test/model','minimum_raw':4*UNIT,
               'operator_minimum_raw':4*UNIT,'operator_ready':True,'live_terms':True,
               'quote_verified':True,'high_budget_verified':True,'live_minimum':True}
        balance={'ok':True,'free_raw':str(70*UNIT),'voucher_raw':'0','nonce':'10',
                 'fee_window':{'ok':True,'runtime':1014058,'nonce':'10','recovery_raw':str(UNIT),
                    'spend_floor_raw':'0','sdk_fee_multiplier_raw':str(100*UNIT),
                    'sdk_fee_finalized_raw':str(100*UNIT),'sdk_fee_limit_raw':str(100*UNIT),'sdk_fee_gate':'READY'}}
        with tempfile.TemporaryDirectory() as directory:
            def fake(script,args,timeout):
                if args[0]=='balance-window': return balance
                if args[0]=='offer-probe':
                    q=json.loads(args[1])[0]
                    self.assertGreater(int(q['budget_raw']),5*UNIT)
                    return {'ok':True,'results':[{'miner':M,'endpoint':route['endpoint'],'model':route['model'],
                        'ok':True,'signed_offer':{'minimum_escrow_raw':str(5*UNIT)}}]}
                if args[0]=='channels':return {'ok':True,'complete':True,'open_found':False,'nonce':'10','count':0,'channels':[],'scope':'WALLET_RESERVATIONS'}
                if args[0]=='run':
                    j=json.loads(Path(args[1]).read_text())
                    self.assertEqual(j['state'],'PRECOMMITTED')
                    self.assertEqual(j['budget_raw'],str(5*UNIT))
                    self.assertTrue(j['adaptive_fee_policy'])
                    self.assertGreater(int(j['compute_fee_headroom_raw']),12*UNIT)
                    return {'ok':False,'code':'TEST_UNSIGNED'}
                self.fail(args[0])
            with patch.object(scored,'DATA',Path(directory)),patch.object(scored,'child',fake),patch.object(faucet,'inference_cli',return_value='/fake/flop'),patch.object(scored.subprocess,'run',return_value=SimpleNamespace(stdout='0.13.0')):
                self.assertEqual(scored.run_scored(self.c,W,call=fake,route_loader=lambda **k:([route],{'gateway':'VERIFIED_SCHEMA'})),'SCORED_PRECHECK_FAILED')
            self.assertEqual(len(list((Path(directory)/'scored-sessions').glob('attempt-*.json'))),1)

    def test_disabled_no_submission(self):
        self.assertIsNone(scored.run_scored(self.c,W,call=lambda *a: self.fail('network called')))
    def test_score_requires_positive_event_and_grant(self):
        for bad in ({**self.ev,'issued_raw':'0'},{**self.ev,'block':10},{**self.ev,'state':'REFUNDED'}):
            with self.assertRaises(ValueError):scored.record_verified(self.c,self.j,bad)
        self.assertEqual(self.c.execute('SELECT COUNT(*) FROM session_attempts').fetchone()[0],0)
    def test_verified_record_idempotent_and_rollover_eligible(self):
        scored.record_verified(self.c,self.j,self.ev);scored.record_verified(self.c,self.j,self.ev)
        row=self.c.execute('SELECT * FROM session_attempts').fetchone()
        self.assertEqual(row['chain_verified'],1)
        self.assertEqual(row['final_spent_flop'],'0.95')
        ev=json.loads(row['cli_result'])['chain_evidence']
        grant=json.loads(cycle.get(self.c,self.key));grant['key']=self.key
        self.assertTrue(cycle.claim_eligible(grant,ev,90000))
        self.assertEqual(self.c.execute('SELECT COUNT(*) FROM session_attempts').fetchone()[0],1)
if __name__=='__main__':unittest.main()
