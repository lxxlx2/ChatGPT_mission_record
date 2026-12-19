"""Offline integration of claim priority, serial scoring and reserve policy."""
import json,sqlite3,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import cycle,scored,runtime,mail,faucet
W='5DRhi7dvWicmgUPfKpxdV5p4kxXiQUbLUFXtwp4EcAWLtu4D'
M='5HTMLnhawEEXBdmUc8sswUK3KhFxZ9at7VgWdcJS2oNo3RT8'
G=cycle.GENESIS
H='0x'+'a'*64
class Integration(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(':memory:');self.c.row_factory=sqlite3.Row
        runtime.ensure_state(self.c);mail.init(self.c)
        self.key=faucet.base_claim_key(W);self.pending=self.key+'-cycle-1'
        for k,v in {'rpc_genesis_matches_expected':'true','observed_genesis':G,'rpc_reachable':'true','profile_status':'live','rpc_spec_version':'1014042','finalized_height':'480000','wallet_address':W,'faucet_ready':'true','faucet_matches_rpc':'true','faucet_policy_supported':'true','faucet_lane_status':'open','faucet_claim_path':'/v1/testnet/agent-claims','faucet_rollover_requires_spend':'true','faucet_signer':M,'faucet_grant_flop':'1','faucet_refill_flop':'10','faucet_indexer_ready':'true','faucet_signing_held':'false','faucet_daily_remaining_flop':'100','scored_enabled':'true','cycle_active_claim_key':self.pending}.items():cycle.put(self.c,k,v)
        cycle.put(self.c,self.key,json.dumps({'status':'CHAIN_FINALIZED','address':W,'genesis':G,'block_number':10,'timestamp_ms':1000000}))
        cycle.put(self.c,self.pending,json.dumps({'status':'SAME_NONCE_RECONCILIATION_PENDING','address':W,'genesis':G,'nonce':'123','retry_at':1000}))
    def tearDown(self):self.c.close()
    def test_missing_cli_runtime_recovers_only_reviewed_finalized_runtime(self):
        cycle.put(self.c,'rpc_spec_version','null')
        evidence={'ok':True,'genesis':G,'finalized':True,'hash':H,'height':480001,
                  'spec_version':1014042,'live_spec_version':1014042}
        with patch.object(scored,'run_scored',return_value='SCORED_RECONCILIATION_PENDING') as sr:
            self.assertEqual(cycle.run_tick(self.c,lambda _: '',clock=lambda:999,verifier=lambda kind,data:evidence),'SCORED_RECONCILIATION_PENDING')
            sr.assert_called_once()
        self.assertEqual(cycle.get(self.c,'scored_runtime_source'),'PINNED_FINALIZED_RPC')
    def test_official_new_runtime_requires_matching_live_and_final_spec(self):
        cycle.put(self.c,'rpc_spec_version','1014047')
        evidence={'ok':True,'genesis':G,'finalized':True,'hash':H,'height':480001,
                  'spec_version':1014047,'live_spec_version':1014047}
        with patch.object(scored,'run_scored',return_value='SCORED_RECONCILIATION_PENDING') as sr:
            self.assertEqual(cycle.run_tick(self.c,lambda _: '',clock=lambda:999,verifier=lambda kind,data:evidence),'SCORED_RECONCILIATION_PENDING')
            sr.assert_called_once()
        self.assertEqual(cycle.get(self.c,'scored_runtime_effective_spec'),'1014047')
    def test_runtime_1014049_requires_matching_finality(self):
        cycle.put(self.c,'rpc_spec_version','1014049')
        evidence={'ok':True,'genesis':G,'finalized':True,'hash':H,'height':480001,
                  'spec_version':1014049,'live_spec_version':1014049}
        with patch.object(scored,'run_scored',return_value='SCORED_RECONCILIATION_PENDING') as sr:
            self.assertEqual(cycle.run_tick(self.c,lambda _: '',clock=lambda:999,verifier=lambda kind,data:evidence),'SCORED_RECONCILIATION_PENDING')
            sr.assert_called_once()
        self.assertEqual(cycle.get(self.c,'scored_runtime_effective_spec'),'1014049')
        for spec,live in [(1014048,1014048),(1014047,1014049),(1014049,1014050)]:
            cycle.put(self.c,'rpc_spec_version',str(live))
            with patch.object(scored,'run_scored') as sr,patch.object(faucet,'request_initial') as req:
                self.assertEqual(cycle.run_tick(self.c,lambda _: '',clock=lambda:999,verifier=lambda kind,data:{**evidence,'spec_version':spec,'live_spec_version':live}),'SCORED_RUNTIME_REVIEW_REQUIRED')
                sr.assert_not_called();req.assert_not_called()

    def test_unknown_runtime_does_not_enter_retired_legacy_or_pay(self):
        cycle.put(self.c,'rpc_spec_version','1014043')
        evidence={'ok':True,'genesis':G,'finalized':True,'hash':H,'height':480001,
                  'spec_version':1014042,'live_spec_version':1014043}
        with patch.object(scored,'run_scored') as sr,patch.object(cycle,'submit') as sub,patch.object(faucet,'request_initial') as req:
            self.assertEqual(cycle.run_tick(self.c,lambda _: '',clock=lambda:1000,verifier=lambda kind,data:evidence),'SCORED_RUNTIME_REVIEW_REQUIRED')
            sr.assert_not_called();sub.assert_not_called();req.assert_not_called()
    def test_due_claim_first(self):
        with patch.object(scored,'run_scored',return_value=None) as sr,patch.object(faucet,'request_initial',return_value={'status':'SAME_NONCE_BACKOFF'}) as req:
            self.assertEqual(cycle.run_tick(self.c,lambda _: '',clock=lambda:1000),'WAITING_GRANT_FINALITY')
            sr.assert_called_once_with(self.c,W,allow_new=False,faucet_ready=True);req.assert_called_once()
        self.assertEqual(json.loads(cycle.get(self.c,self.pending))['nonce'],'123')
    def test_backoff_permits_otherwise_safe_inference(self):
        with patch.object(scored,'run_scored',return_value='SCORED_RECONCILIATION_PENDING') as sr,patch.object(faucet,'request_initial') as req:
            self.assertEqual(cycle.run_tick(self.c,lambda _: '',clock=lambda:999),'SCORED_RECONCILIATION_PENDING')
            sr.assert_called_once_with(self.c,W,allow_new=True,faucet_ready=True);req.assert_not_called()
    def test_signing_held_does_not_submit_claim(self):
        cycle.put(self.c,'faucet_signing_held','true')
        with patch.object(scored,'run_scored',return_value=None) as sr,patch.object(faucet,'request_initial') as req:
            self.assertEqual(cycle.run_tick(self.c,lambda _: '',clock=lambda:1000),'WAITING_GRANT_FINALITY_OR_FAUCET')
            sr.assert_called_once_with(self.c,W,allow_new=True,faucet_ready=False);req.assert_not_called()
    def degraded_fixture(self):
        stamp='1970-01-01T00:16:40Z'
        chain={'network':'testnet','genesisHash':G}
        limits={'network':'testnet','stale':False,'asOf':stamp,'signingHeld':False,
                'claimService':{'genesisHash':G,'indexerReady':True},
                'faucet':{'status':'open','funded':True,'signer':M,'balanceFlop':'100000',
                          'minBalanceFlop':'5000','dailyCap':{'remainingFlop':'100'},
                          'agent':{'claimPath':'/v1/testnet/agent-claims','rolloverRequiresSpend':True,
                                   'refillFlop':10,'rolling24HourCapFlop':10,'cooldownSeconds':86400}}}
        health={'live':True,'connected':True,'status':'degraded','ready':False,'signer':M,
                'dependencies':{'signer':{'ok':True},
                                'indexer':{'ok':True,'details':{'binding':{'genesis':G},'validUntil':1100000}},
                                'ip_classification':{'ok':True},'signing':{'held':False},
                                'funding':{'ok':False,'stale':False,'asOf':stamp,'faucet':{'status':'open'},
                                           'sponsor':{'miner':{'status':'daily_limit_reached'},
                                                      'validator':{'status':'automatic_full'}}}}}
        return {'chain':chain,'limits':limits,'health':health}
    def test_due_existing_nonce_recovers_despite_sponsor_saturation(self):
        cycle.put(self.c,'faucet_ready','false')
        fixture=self.degraded_fixture()
        fetch=lambda url:json.dumps(fixture[url.rsplit('/',1)[-1]]) if url!=cycle.GUIDE else ''
        with patch.object(scored,'run_scored',return_value=None) as sr,patch.object(faucet,'request_initial',return_value={'status':'SAME_NONCE_RECONCILIATION_PENDING'}) as req:
            self.assertEqual(cycle.run_tick(self.c,fetch,clock=lambda:1000),'WAITING_GRANT_FINALITY')
            sr.assert_called_once_with(self.c,W,allow_new=False,faucet_ready=False)
            req.assert_called_once()
        self.assertEqual(cycle.get(self.c,'faucet_claim_gate'),'EXISTING_NONCE_LANE_READY')
        self.assertEqual(json.loads(cycle.get(self.c,self.pending))['nonce'],'123')
    def test_degraded_gate_fails_closed(self):
        grant=json.loads(cycle.get(self.c,self.pending))
        for name,mutate in (
            ('signer',lambda f:f['health']['dependencies']['signer'].update(ok=False)),
            ('indexer',lambda f:f['health']['dependencies']['indexer'].update(ok=False)),
            ('expiry',lambda f:f['health']['dependencies']['indexer']['details'].update(validUntil=999999)),
            ('held',lambda f:f['limits'].update(signingHeld=True)),
            ('identity',lambda f:f['chain'].update(genesisHash='0x'+'b'*64)),
            ('stale',lambda f:f['limits'].update(stale=True)),
            ('old',lambda f:f['limits'].update(asOf='1970-01-01T00:00:00Z')),
            ('cap',lambda f:f['limits']['faucet']['dailyCap'].update(remainingFlop='9')),
            ('pool',lambda f:f['limits']['faucet'].update(funded=False)),
            ('lane',lambda f:f['limits']['faucet'].update(status='closed')),
            ('unknown sponsor state',lambda f:f['health']['dependencies']['funding']['sponsor']['miner'].update(status='unknown'))):
            with self.subTest(name=name):
                fixture=self.degraded_fixture();mutate(fixture)
                fetch=lambda url:json.dumps(fixture[url.rsplit('/',1)[-1]])
                self.assertFalse(faucet.pending_agent_retry_ready(fetch,grant,W,1000))
        fixture=self.degraded_fixture()
        fetch=lambda url:json.dumps(fixture[url.rsplit('/',1)[-1]])
        for bad in (None,{**grant,'retry_at':1001},{**grant,'nonce':'bad'},{**grant,'tx_hash':H},{**grant,'status':'CHAIN_FINALIZED'},{**grant,'address':M}):
            self.assertFalse(faucet.pending_agent_retry_ready(fetch,bad,W,1000))
    def test_allocated_refill_requires_prior_verified_spend_under_degraded_health(self):
        import hashlib
        cycle.put(self.c,'faucet_ready','false')
        cycle.put(self.c,'cycle_number','1')
        self.c.execute("DELETE FROM kv WHERE key=?",(self.pending,));self.c.commit()
        fixture=self.degraded_fixture()
        fetch=lambda url:json.dumps(fixture[url.rsplit('/',1)[-1]]) if url!=cycle.GUIDE else ''
        with patch.object(scored,'run_scored',return_value=None),patch.object(faucet,'request_initial') as req:
            self.assertEqual(cycle.run_tick(self.c,fetch,clock=lambda:1000),'WAITING_GRANT_FINALITY_OR_FAUCET')
            req.assert_not_called()
        grant=json.loads(cycle.get(self.c,self.key));grant['timestamp_ms']=1000
        cycle.put(self.c,self.key,json.dumps(grant))
        aid='cycle-'+hashlib.sha256(self.key.encode()).hexdigest()[:24]
        evidence={'finalized':True,'genesis':G,'wallet':W,'grant_key':self.key,
                  'block_number':11,'tx_hash':H,'spent_raw':str(cycle.LOCAL_REFILL_SPEND_RAW)}
        self.c.execute("INSERT INTO session_attempts (attempt_id,phase,started_utc,wallet,expected_genesis,miner,max_flop,cli_result,chain_verified) VALUES (?,?,?,?,?,?,?,?,1)",
                       (aid,'DIRECT_CHAIN_VERIFIED','x',W,G,M,'1',json.dumps({'chain_evidence':evidence})))
        self.c.commit()
        # Keep the actual fresh-evidence checks in the prior test; here isolate
        # allocation proof and verify that the 24h rule is not bypassed.
        with patch.object(faucet,'degraded_agent_lane_ready',return_value=True),patch.object(scored,'run_scored',return_value=None),patch.object(faucet,'request_initial',return_value={'status':'SAME_NONCE_RECONCILIATION_PENDING'}) as req:
            self.assertEqual(cycle.run_tick(self.c,fetch,clock=lambda:86400),'WAITING_GRANT_FINALITY_OR_FAUCET')
            req.assert_not_called()
            self.assertEqual(cycle.run_tick(self.c,fetch,clock=lambda:86401),'WAITING_GRANT_FINALITY')
            req.assert_called_once()
        self.assertEqual(cycle.get(self.c,'faucet_claim_gate'),'VERIFIED_REFILL_LANE_READY')
    def test_verified_pending_refill_permits_inference_in_backoff_and_claims_at_due(self):
        import hashlib
        cycle.put(self.c,'cycle_number','1')
        grant=json.loads(cycle.get(self.c,self.key));grant['timestamp_ms']=1000
        cycle.put(self.c,self.key,json.dumps(grant))
        pending=json.loads(cycle.get(self.c,self.pending))
        pending.update(retry_at=86500,reason='faucet_busy')
        cycle.put(self.c,self.pending,json.dumps(pending))
        aid='cycle-'+hashlib.sha256(self.key.encode()).hexdigest()[:24]
        evidence={'finalized':True,'genesis':G,'wallet':W,'grant_key':self.key,
                  'block_number':11,'tx_hash':H,'spent_raw':'3500000000000000000'}
        self.c.execute("INSERT INTO session_attempts (attempt_id,phase,started_utc,wallet,expected_genesis,miner,max_flop,cli_result,chain_verified) VALUES (?,?,?,?,?,?,?,?,1)",
                       (aid,'DIRECT_CHAIN_VERIFIED','x',W,G,M,'3.5',json.dumps({'chain_evidence':evidence})))
        self.c.commit()
        with patch.object(scored,'run_scored',return_value=None) as sr,patch.object(faucet,'request_initial',return_value={'status':'SAME_NONCE_RECONCILIATION_PENDING'}) as req:
            self.assertEqual(cycle.run_tick(self.c,lambda _: '',clock=lambda:86499),'WAITING_GRANT_FINALITY')
            sr.assert_called_once_with(self.c,W,allow_new=True,faucet_ready=True)
            req.assert_not_called()
            self.assertEqual(cycle.get(self.c,'faucet_refill_eligible'),'true')
            sr.reset_mock()
            self.assertEqual(cycle.run_tick(self.c,lambda _: '',clock=lambda:86500),'WAITING_GRANT_FINALITY')
            sr.assert_called_once_with(self.c,W,allow_new=False,faucet_ready=True)
            req.assert_called_once()
        self.assertEqual(json.loads(cycle.get(self.c,self.pending))['nonce'],'123')
    def test_verified_pending_refill_allows_inference_when_faucet_not_ready(self):
        import hashlib
        cycle.put(self.c,'cycle_number','1')
        cycle.put(self.c,'faucet_signing_held','true')
        grant=json.loads(cycle.get(self.c,self.key));grant['timestamp_ms']=1000
        cycle.put(self.c,self.key,json.dumps(grant))
        pending=json.loads(cycle.get(self.c,self.pending));pending['retry_at']=86500
        cycle.put(self.c,self.pending,json.dumps(pending))
        aid='cycle-'+hashlib.sha256(self.key.encode()).hexdigest()[:24]
        evidence={'finalized':True,'genesis':G,'wallet':W,'grant_key':self.key,
                  'block_number':11,'tx_hash':H,'spent_raw':'3500000000000000000'}
        self.c.execute("INSERT INTO session_attempts (attempt_id,phase,started_utc,wallet,expected_genesis,miner,max_flop,cli_result,chain_verified) VALUES (?,?,?,?,?,?,?,?,1)",
                       (aid,'DIRECT_CHAIN_VERIFIED','x',W,G,M,'3.5',json.dumps({'chain_evidence':evidence})))
        self.c.commit()
        with patch.object(scored,'run_scored',return_value=None) as sr,patch.object(faucet,'request_initial') as req:
            self.assertEqual(cycle.run_tick(self.c,lambda _: '',clock=lambda:86500),'WAITING_GRANT_FINALITY_OR_FAUCET')
            sr.assert_called_once_with(self.c,W,allow_new=True,faucet_ready=False)
            req.assert_not_called()
    def test_active_reconciles_before_due_claim(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)/'scored-sessions';folder.mkdir()
            p=folder/'attempt-1.json'
            p.write_text(json.dumps({'wallet':W,'genesis':G,'grant_key':self.key,'state':'CHANNEL_PREPARED','channel':H,'created':1000}))
            def call(script,args,timeout):
                self.assertEqual(args[0],'inspect')
                return {'ok':True,'state':'REFUNDED','voucher_raw':'0'}
            with patch.object(scored,'DATA',Path(tmp)),patch.object(scored.shutil,'which',return_value='/fake/flop'),patch.object(scored.subprocess,'run',return_value=SimpleNamespace(stdout='0.10.5')):
                self.assertEqual(scored.run_scored(self.c,W,call=call,allow_new=False,faucet_ready=True),'SCORED_REFUNDED')
            self.assertEqual(json.loads(p.read_text())['state'],'REFUNDED')
    def test_unknown_sdk_intent_requires_exact_unfunded_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)/'scored-sessions';folder.mkdir()
            p=folder/'attempt-1.json'
            j={'wallet':W,'genesis':G,'grant_key':self.key,'state':'SDK_STARTED',
               'channel':None,'fee_check':None,'before_nonce':'24','channel_scan_nonce':'24',
               'before_voucher':'15000000000000000000','previous_channels':[H],'created':1000}
            p.write_text(json.dumps(j))
            cycle.put(self.c,'rpc_spec_version','1014047')
            cycle.put(self.c,'scored_runtime_effective_spec','1014047')
            ev={'ok':True,'state':'PRE_FUNDING_RECONCILED','genesis':G,'wallet':W,
                'sdk_version':'0.15.0','runtime':1014047,'fee_marker_absent':True,
                'channel_marker_absent':True,'nonce':'24','best_nonce':'24','pool_nonce':'24',
                'voucher_raw':j['before_voucher'],'reserved_raw':'0','spent_raw':'0',
                'previous_count':1,'height':900000}
            def run(e):
                def call(script,args,timeout):
                    self.assertEqual(args[0],'reconcile-unfunded')
                    return e
                return scored.run_scored(self.c,W,call=call,allow_new=False,faucet_ready=True)
            with patch.object(scored,'DATA',Path(tmp)),patch.object(scored.shutil,'which',return_value='/fake/flop'),patch.object(scored.subprocess,'run',return_value=SimpleNamespace(stdout='0.11.0')):
                for bad in ({**ev,'pool_nonce':'25'},{**ev,'reserved_raw':'1'},
                            {**ev,'voucher_raw':'1'},{**ev,'fee_marker_absent':False}):
                    self.assertEqual(run(bad),'SCORED_UNKNOWN_NO_CHANNEL')
                    self.assertEqual(json.loads(p.read_text())['state'],'SDK_STARTED')
                self.assertEqual(run(ev),'SCORED_PRECHECK_FAILED')
            row=json.loads(p.read_text())
            self.assertEqual(row['state'],'PRECHECK_FAILED')
            self.assertEqual(row['reason'],'SDK_PRE_FUNDING_ABORT_RECONCILED')
            self.assertEqual(row['reconciliation'],ev)
            self.assertEqual(self.c.execute('SELECT COUNT(*) FROM session_attempts').fetchone()[0],0)
    def test_1014049_unfunded_v2_requires_full_wallet_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)/'scored-sessions';folder.mkdir()
            p=folder/'attempt-1.json'
            j={'wallet':W,'genesis':G,'grant_key':self.key,'state':'SDK_STARTED',
               'channel':None,'fee_check':None,'before_nonce':'42','channel_scan_nonce':'42',
               'before_runtime':1014049,'sdk_version':'0.16.0','channel_scan_scope':'WALLET_RESERVATIONS',
               'before_free_raw':'20000000000000000000','before_voucher':'15000000000000000000',
               'before_height':100,'previous_channels':[H],'created':1000,'phase_at_epoch':1000}
            p.write_text(json.dumps(j))
            cycle.put(self.c,'scored_runtime_effective_spec','1014049')
            ev={'ok':True,'state':'PRE_FUNDING_RECONCILED','runtime':1014049,'sdk_version':'0.16.0',
                'genesis':G,'wallet':W,'fee_marker_absent':True,'channel_marker_absent':True,
                'historical_account_match':True,'historical_inventory_match':True,'current_inventory_match':True,
                'nonce':'42','best_nonce':'42','pool_nonce':'42','free_raw':j['before_free_raw'],
                'best_free_raw':j['before_free_raw'],'voucher_raw':j['before_voucher'],
                'reserved_raw':'0','best_reserved_raw':'0','final_count':'0','best_count':'0','spent_raw':'0',
                'previous_count':1,'snapshot':H,'snapshot_height':99,'finalized_hash':H,'height':200}
            def run(e):
                def call(script,args,timeout):
                    self.assertEqual(args[0],'reconcile-unfunded-v2')
                    return e
                return scored.run_scored(self.c,W,call=call,allow_new=False,faucet_ready=True)
            with patch.object(scored,'DATA',Path(tmp)),patch.object(scored.shutil,'which',return_value='/fake/flop'),patch.object(scored.subprocess,'run',return_value=SimpleNamespace(stdout='0.11.1')):
                for bad in ({**ev,'pool_nonce':'43'},{**ev,'best_count':'1'},{**ev,'free_raw':'1'},
                            {**ev,'historical_inventory_match':False},{**ev,'snapshot_height':101},
                            {**ev,'best_free_raw':'1'},{**ev,'sdk_version':'0.17.1'}):
                    self.assertEqual(run(bad),'SCORED_UNKNOWN_NO_CHANNEL')
                    self.assertEqual(json.loads(p.read_text()),j)
                self.assertEqual(run(ev),'SCORED_PRECHECK_FAILED')
            self.assertEqual(json.loads(p.read_text())['reconciliation'],ev)
            self.assertEqual(self.c.execute('SELECT COUNT(*) FROM session_attempts').fetchone()[0],0)
    def test_prepared_nonce_retirement_requires_exact_finalized_maintenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)/'scored-sessions';folder.mkdir()
            p=folder/'attempt-1.json';tx='0x'+'b'*64
            j={'wallet':W,'genesis':G,'grant_key':self.key,'state':'CHANNEL_PREPARED',
               'channel':H,'created':1000,'before_runtime':1014049,'before_nonce':'7',
               'before_free_raw':'8000000000000000000','before_voucher':'12000000000000000000',
               'nonce_fence':{'tx':tx,'nonce':'7','height':5000,'free_raw':'8000000000000000000'}}
            p.write_text(json.dumps(j))
            cycle.put(self.c,'rpc_spec_version','1014049')
            cycle.put(self.c,'scored_runtime_effective_spec','1014049')
            ev={'ok':True,'state':'PREPARED_NONCE_RETIRED','genesis':G,'wallet':W,'channel':H,
                'runtime':1014049,'tx':tx,'block':5001,'block_hash':'0x'+'c'*64,
                'nonce_before':'7','nonce_after':'8','finalized':True,'exact_remark':True,
                'success':True,'no_compute_events':True,'channel_absent':True,'pool_clear':True,
                'reserved_raw':'0','voucher_raw':j['before_voucher'],'spent_raw':'0',
                'fee_raw':'1000000000000000','free_raw':'7999000000000000000'}
            def run(e):
                def call(script,args,timeout):
                    self.assertEqual(args[0],'inspect')
                    return e
                return scored.run_scored(self.c,W,call=call,allow_new=True,faucet_ready=True)
            with patch.object(scored,'DATA',Path(tmp)),patch.object(scored.shutil,'which',return_value='/fake/flop'),patch.object(scored.subprocess,'run',return_value=SimpleNamespace(stdout='0.11.1')):
                self.assertEqual(run({'ok':True,'state':'CHANNEL_NOT_FOUND','voucher_raw':j['before_voucher']}),'SCORED_CHANNEL_NOT_FOUND')
                for bad in ({**ev,'tx':H},{**ev,'nonce_after':'9'},{**ev,'spent_raw':'1'},{**ev,'channel_absent':False},{**ev,'pool_clear':False},{**ev,'free_raw':'1'}):
                    self.assertEqual(run(bad),'SCORED_FENCE_RECONCILIATION_PENDING')
                    self.assertEqual(json.loads(p.read_text())['state'],'CHANNEL_PREPARED')
                self.assertEqual(run(ev),'SCORED_PREPARED_NONCE_RETIRED')
            row=json.loads(p.read_text())
            self.assertEqual(row['state'],'PRECHECK_FAILED')
            self.assertEqual(row['channel'],H)
            self.assertEqual(row['reason'],'PREPARED_NONCE_RETIRED_NO_OPEN')
            self.assertEqual(row['reconciliation'],ev)
            self.assertEqual(self.c.execute('SELECT COUNT(*) FROM session_attempts').fetchone()[0],0)
    def test_prior_success_permits_second_serial_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)/'scored-sessions';folder.mkdir()
            route=scored.ROUTES[0]
            p=folder/'attempt-1.json'
            p.write_text(json.dumps({**route,'wallet':W,'genesis':G,'grant_key':self.key,'state':'VOUCHER_VERIFIED','channel':H,'created':1000,'budget_raw':'950000000000000000','evidence':{'state':'VOUCHER_VERIFIED','channel':H,'spent_raw':'950000000000000000'}}))
            def runner(argv,**kwargs):
                return SimpleNamespace(stdout='0.10.5' if argv[-1]=='--version' else json.dumps({'count':1,'channels':[{'channel_id':H,'state':{'closed':None}}]}))
            calls=[]
            def call(script,args,timeout):
                calls.append(args[0])
                if args[0]=='balance':return {'ok':True,'free_raw':'8962865372539587222','voucher_raw':'950000000000000000'}
                self.assertEqual(args[0],'run')
                x=json.loads(Path(args[1]).read_text())
                self.assertEqual(x['miner'],route['miner'])
                self.assertEqual(x['minimum_remaining_raw'],'1050000000000000000')
                self.assertEqual(x['budget_raw'],'3500000000000000000')
                x.update(state='CHANNEL_PREPARED',channel='0x'+'b'*64)
                Path(args[1]).write_text(json.dumps(x))
                return {'ok':False,'code':'MOCK_PENDING'}
            with patch.object(scored,'DATA',Path(tmp)),patch.object(scored.shutil,'which',return_value='/fake/flop'),patch.object(scored.subprocess,'run',side_effect=runner):
                self.assertEqual(scored.run_scored(self.c,W,call=call,allow_new=True,faucet_ready=True),'SCORED_RECONCILIATION_PENDING')
                self.assertEqual(calls,['balance','run'])
                def inspect_only(script,args,timeout):
                    self.assertEqual(args[0],'inspect')
                    return {'ok':False,'code':'UNKNOWN'}
                self.assertEqual(scored.run_scored(self.c,W,call=inspect_only,allow_new=True,faucet_ready=True),'SCORED_CHAIN_RECONCILIATION_PENDING')
            self.assertEqual(len(list(folder.glob('attempt-*.json'))),2)
if __name__=='__main__':unittest.main()
