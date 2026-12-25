"""Offline D10 tests; no signing, networking, real claims or emails."""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import subprocess
import faucet
import runtime
import mail

ADDR='5DRhi7dvWicmgUPfKpxdV5p4kxXiQUbLUFXtwp4EcAWLtu4D'
class FaucetTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        root=Path(self.temp.name)
        self.db=sqlite3.connect(root/'monitor.sqlite3')
        self.db.row_factory=sqlite3.Row
        runtime.ensure_state(self.db)
        mail.init(self.db)
        self.ident=root/'agent-identity.json'
        for p,body in ((self.ident,json.dumps({'address':ADDR,'purpose':'FLOP_TESTNET_ONLY'})),
                       (root/'agent-key.json',json.dumps({'address':ADDR})),
                       (root/'agent-password','synthetic-test-only')):
            p.write_text(body)
            p.chmod(0o600)
        self.p=patch.object(faucet,'IDENTITY',self.ident)
        self.p.start()
        self.q=patch.object(faucet.shutil,'which',return_value='/fake/flop')
        self.q.start()
        self.calls=[]
        self.t=1000000
        self.cli_version='0.9.0'
    def tearDown(self):
        self.q.stop()
        self.p.stop()
        self.db.close()
        self.temp.cleanup()
    def call(self,argv,**kw):
        if argv[-1]=='--version':
            return SimpleNamespace(returncode=0,stdout=self.cli_version,stderr='')
        self.calls.append(argv)
        self.assertIn('--keystore',argv)
        self.assertNotIn(ADDR,argv)
        self.assertEqual(kw['env']['FLOP_KEY_PASSWORD'],'synthetic-test-only')
        self.assertIn('--nonce',argv)
        if len(self.calls)==1:
            raise subprocess.TimeoutExpired('flop',150)
        return SimpleNamespace(returncode=0,stdout=json.dumps({'finalized':True,'tx_hash':'0x'+'a'*64}),stderr='')
    def req(self,genesis=faucet.GENESIS):
        return faucet.request_initial(self.db,genesis,cli_runner=self.call,clock=lambda:self.t)
    def test_observed_new_policy_keeps_cooldown(self):
        a={'claimPath':'/v1/testnet/agent-claims','rolloverRequiresSpend':True,'refillFlop':10,
           'rolling24HourCapFlop':1000,'cooldownSeconds':86400,'refillSpendMultiplier':2,'minimumRefillSpendFlop':'0.425'}
        chain={'asyncClaims':True,'agentClaims':{'path':a['claimPath'],'refillFlop':10,
                'rolling24HourCapFlop':1000,'refillSpendMultiplier':2,'minimumRefillSpendFlop':'0.425'}}
        self.assertTrue(faucet.supported_refill_policy(chain,a))
        revised={**a,'rolling24HourCapFlop':100}
        self.assertFalse(faucet.supported_refill_policy(chain,revised))
        self.assertTrue(faucet.supported_refill_policy({**chain,'agentClaims':{**chain['agentClaims'],'rolling24HourCapFlop':100}},revised))
        self.assertFalse(faucet.supported_refill_policy(chain,{**a,'cooldownSeconds':0}))
        self.assertFalse(faucet.supported_refill_policy({},a))
        self.assertFalse(faucet.supported_refill_policy(chain,{**a,'refillFlop':20}))
    def test_isolated_new_cli_preserves_nonce_after_timeout(self):
        self.cli_version='0.12.1'
        cli=self.ident.parent/'faucet-cli'/'node_modules'/'.bin'/'flop'
        cli.parent.mkdir(parents=True)
        cli.touch()
        self.assertEqual(self.req()['status'],'SAME_NONCE_RECONCILIATION_PENDING')
        self.t+=901
        self.assertEqual(self.req()['status'],'CLI_FINALIZED_REPORTED')
        self.assertEqual(self.calls[0][0],str(cli))
        self.assertEqual(self.calls[0][-1],self.calls[1][-1])
    def test_reviewed_cli_091_preserves_nonce(self):
        self.cli_version='0.9.1'
        self.assertEqual(self.req()['status'],'SAME_NONCE_RECONCILIATION_PENDING')
        self.t+=901
        self.assertEqual(self.req()['status'],'CLI_FINALIZED_REPORTED')
        self.assertEqual(self.calls[0][-1],self.calls[1][-1])
    def test_reviewed_cli_0103_preserves_nonce(self):
        self.cli_version='0.10.3'
        self.assertEqual(self.req()['status'],'SAME_NONCE_RECONCILIATION_PENDING')
        self.t+=901
        self.assertEqual(self.req()['status'],'CLI_FINALIZED_REPORTED')
        self.assertEqual(self.calls[0][-1],self.calls[1][-1])

    def test_unknown_cli_version_refuses_before_signing(self):
        self.cli_version='0.9.2'
        self.assertEqual(self.req()['status'],'BLOCKED_CLI_VERSION_REVIEW_REQUIRED')
        self.assertEqual(self.calls,[])
        self.assertIsNone(runtime.get(self.db,faucet.base_claim_key(ADDR)))
    def test_invalid_genesis_no_sign(self):
        self.assertEqual(self.req('0x'+'b'*64)['status'],'BLOCKED_NETWORK_GENESIS_NOT_VERIFIED')
        self.assertFalse(self.calls)
    def test_same_nonce_after_timeout_then_stop(self):
        self.assertEqual(self.req()['status'],'SAME_NONCE_RECONCILIATION_PENDING')
        self.assertEqual(self.req()['status'],'SAME_NONCE_BACKOFF')
        self.t+=901
        self.assertEqual(self.req()['status'],'CLI_FINALIZED_REPORTED')
        self.assertEqual(self.calls[0][-1],self.calls[1][-1])
        self.t+=86401
        self.assertEqual(self.req()['status'],'CLI_FINALIZED_REPORTED')
        self.assertEqual(len(self.calls),2)
    def test_busy_and_rate_limit_preserve_nonce_and_backoff(self):
        self.cli_version='0.10.5'
        replies=[{'status':503,'reason':'faucet_busy','retry_after_seconds':1200},{'status':429,'code':'RATE_LIMITED','retry_after_seconds':7200}]
        calls=[]
        def run(argv,**kw):
            if argv[-1]=='--version':return SimpleNamespace(returncode=0,stdout=self.cli_version,stderr='')
            calls.append(argv[-1])
            return SimpleNamespace(returncode=1,stdout=json.dumps(replies.pop(0)),stderr='')
        req=lambda:faucet.request_initial(self.db,faucet.GENESIS,cli_runner=run,clock=lambda:self.t)
        first=req()
        self.assertEqual(first['retry_at'],self.t+1200)
        self.t+=1199
        self.assertEqual(req()['status'],'SAME_NONCE_BACKOFF')
        self.t+=1
        second=req()
        self.assertEqual(second['retry_at'],self.t+7200)
        self.assertEqual(len(calls),2);self.assertEqual(calls[0],calls[1])
        self.assertEqual(runtime.get(self.db,'faucet_claim_retry_at'),str(second['retry_at']))
    def test_terminal_busy_rotation_and_unknown_preserves_new_nonce(self):
        self.cli_version='0.10.5'
        replies=[{'status':503,'reason':'faucet_busy','code':'FAUCET_REFUSED','retry_after_seconds':1},
                 None,{'status':429,'code':'RATE_LIMITED','retry_after_seconds':7200}]
        calls=[]
        def run(argv,**kw):
            if argv[-1]=='--version':return SimpleNamespace(returncode=0,stdout=self.cli_version,stderr='')
            calls.append(argv[-1]);reply=replies.pop(0)
            if reply is None:raise subprocess.TimeoutExpired('flop',150)
            return SimpleNamespace(returncode=1,stdout=json.dumps(reply),stderr='')
        req=lambda:faucet.request_initial(self.db,faucet.GENESIS,cli_runner=run,clock=lambda:self.t)
        first=req()
        self.assertEqual(first['retry_at'],self.t+300)
        self.t+=299
        self.assertEqual(req()['status'],'SAME_NONCE_BACKOFF')
        self.t+=1
        second=req()
        self.assertGreater(int(calls[1]),int(calls[0]))
        self.assertEqual(second['attempt_count'],2)
        self.assertNotIn('last_response_fields',second)
        old=self.db.execute("SELECT value FROM kv WHERE key LIKE 'faucet-terminal-%'").fetchone()
        self.assertEqual(json.loads(old[0])['nonce'],calls[0])
        self.t=second['retry_at']
        third=req()
        self.assertEqual(calls[1],calls[2])
        self.assertEqual(third['retry_at'],self.t+7200)
    def test_async_receipt_never_replays_and_never_enters_kv(self):
        self.cli_version='0.12.1'
        token='synthetic-private-receipt'
        def run(argv,**kw):
            if argv[-1]=='--version':return SimpleNamespace(returncode=0,stdout=self.cli_version,stderr='')
            self.calls.append(argv)
            return SimpleNamespace(returncode=0,stdout=json.dumps({'status':'pending','receipt':token,'retryAfterSeconds':1200}),stderr='')
        key=faucet.base_claim_key(ADDR)
        r=faucet.request_initial(self.db,faucet.GENESIS,cli_runner=run,clock=lambda:self.t)
        self.assertEqual(r['receipt_status'],'ASYNC_PENDING')
        self.assertNotIn(token,json.dumps(r))
        self.assertNotIn(token,str(self.db.execute('SELECT value FROM kv').fetchall()))
        self.t=r['retry_at']-1
        def status_reader(_):self.fail('early poll')
        self.assertEqual(faucet.poll_known_receipt(self.db,key,r,self.t,reader=status_reader),r)
        self.t+=1
        self.assertEqual(faucet.request_initial(self.db,faucet.GENESIS,cli_runner=run,clock=lambda:self.t)['status'],'SAME_NONCE_RECONCILIATION_PENDING')
        self.assertEqual(len(self.calls),1)
        def included(t):
            self.assertEqual(t,token)
            self.t+=12
            return 200,{'status':'included','txHash':'0x'+'a'*64,'blockNumber':123},'1200'
        latest=faucet.poll_known_receipt(self.db,key,r,self.t,reader=included,clock=lambda:self.t)
        self.assertEqual(latest['retry_at'],self.t+1200)
        self.assertEqual(latest['tx_hash'],'0x'+'a'*64)
        self.assertNotEqual(latest['status'],'CHAIN_FINALIZED')
        self.assertEqual(latest['attempt_count'],1)
        self.assertNotIn(token,str(self.db.execute('SELECT value FROM kv WHERE key=?',(key,)).fetchone()[0]))
        self.assertEqual(faucet.request_initial(self.db,faucet.GENESIS,cli_runner=run,clock=lambda:self.t)['receipt']['tx_hash'],latest['tx_hash'])
        self.assertEqual(len(self.calls),1)
    def test_official_async_api_rotates_only_terminal_unpaid_and_keeps_receipt(self):
        self.cli_version='0.13.0'
        runtime.put(self.db,'scored_runtime_effective_spec','1014058')
        manifest=self.ident.parent/'runtime-1014058-sdk019'/'node_modules'/'@flop-labs'/'sdk'/'package.json'
        manifest.parent.mkdir(parents=True);manifest.write_text('{"version":"0.19.0"}')
        replies=[
            {'status':503,'reason':'faucet_busy','queue':'busy','code':'FAUCET_REFUSED','outcome':'refused'},
            {'status':503,'reason':'faucet_busy','code':'FAUCET_REFUSED','outcome':'refused'},
            {'status':503,'reason':'faucet_busy','code':'FAUCET_REFUSED','outcome':'refused'},
            {'status':'pending','receipt':'0x'+'a'*32,'retry_after_seconds':300,'outcome':'accepted'},
        ]
        nonces=[]
        def run(argv,**kw):
            if argv[-1]=='--version':return SimpleNamespace(returncode=0,stdout=self.cli_version,stderr='')
            self.assertTrue(argv[1].endswith('faucet_claim_sdk.cjs'))
            nonces.append(argv[-1])
            return SimpleNamespace(returncode=0,stdout=json.dumps(replies.pop(0)),stderr='')
        req=lambda:faucet.request_initial(self.db,faucet.GENESIS,cli_runner=run,clock=lambda:self.t,verified_refill=True)
        for _ in range(4):
            out=req();self.t=out['retry_at']
        self.assertEqual(nonces[0],nonces[1])
        self.assertLess(int(nonces[1]),int(nonces[2]))
        self.assertLess(int(nonces[2]),int(nonces[3]))
        self.assertEqual(out['receipt_status'],'ASYNC_PENDING')
        self.assertEqual(req()['status'],'SAME_NONCE_RECONCILIATION_PENDING')
        self.assertEqual(len(nonces),4)
        self.assertNotIn('0x'+'a'*32,str(self.db.execute('SELECT value FROM kv').fetchall()))

    def test_terminal_receipt_recovery_requires_verified_refill(self):
        self.cli_version='0.13.0'
        runtime.put(self.db,'scored_runtime_effective_spec','1014058')
        token='0x'+'b'*32
        def run(argv,**kw):
            if argv[-1]=='--version':return SimpleNamespace(returncode=0,stdout=self.cli_version,stderr='')
            self.calls.append(argv)
            return SimpleNamespace(returncode=0,stdout=json.dumps({'status':'pending','receipt':token}),stderr='')
        req=lambda verified:faucet.request_initial(self.db,faucet.GENESIS,cli_runner=run,clock=lambda:self.t,verified_refill=verified)
        first=req(True)
        self.t=first['retry_at']
        key=faucet.base_claim_key(ADDR)
        failed=faucet.poll_known_receipt(self.db,key,first,self.t,reader=lambda _:(502,{'reason':'transfer_failed'},None))
        self.assertTrue(failed['receipt_terminal_unpaid'])
        self.t=failed['retry_at']
        self.assertEqual(req(False)['status'],'SAME_NONCE_RECONCILIATION_PENDING')
        self.assertEqual(len(self.calls),1)
        second=req(True)
        self.assertGreater(int(second['nonce']),int(first['nonce']))
        self.assertEqual(len(self.calls),2)

    def test_edge_busy_keeps_nonce_even_on_legacy_cli(self):
        self.cli_version='0.10.5'
        def run(argv,**kw):
            if argv[-1]=='--version':return SimpleNamespace(returncode=0,stdout=self.cli_version,stderr='')
            self.calls.append(argv)
            return SimpleNamespace(returncode=1,stdout='',stderr=json.dumps({'status':503,'reason':'faucet_busy','code':'FAUCET_REFUSED','queue':'busy','retryAfterSeconds':1}))
        req=lambda:faucet.request_initial(self.db,faucet.GENESIS,cli_runner=run,clock=lambda:self.t)
        first=req()
        self.assertEqual(first['last_response_fields']['queue'],'busy')
        self.t=first['retry_at']
        second=req()
        self.assertEqual(first['nonce'],second['nonce'])
    def test_pending_known_transaction_never_replayed(self):
        key=faucet.base_claim_key(ADDR)
        self.db.execute('INSERT INTO kv VALUES (?,?)',(key,json.dumps({'status':'SAME_NONCE_RECONCILIATION_PENDING','nonce':'123','tx_hash':'0x'+'a'*64})))
        self.db.commit()
        self.assertEqual(self.req()['receipt']['tx_hash'],'0x'+'a'*64)
        self.assertFalse(self.calls)
    def test_retry_wait_starts_after_response(self):
        def run(argv,**kw):
            if argv[-1]=='--version':return SimpleNamespace(returncode=0,stdout=self.cli_version,stderr='')
            self.t+=100
            return SimpleNamespace(returncode=1,stdout=json.dumps({'status':429,'retryAfterSeconds':7200}),stderr='')
        r=faucet.request_initial(self.db,faucet.GENESIS,cli_runner=run,clock=lambda:self.t)
        self.assertEqual(r['retry_at'],self.t+7200)
    def test_no_regenerate(self):
        self.ident.chmod(0o644)
        self.assertEqual(self.req()['status'],'BLOCKED_AGENT_IDENTITY_NOT_READY')
        self.assertFalse(self.calls)
    def test_funding_observation_distinguishes_balance_and_grant(self):
        self.req()
        def read(url):
            if url.endswith('/chain'):
                return json.dumps({'network':'testnet','genesisHash':faucet.GENESIS})
            return json.dumps({'network':'testnet','stale':False,'asOf':'2026-11-26T01:00:00Z','faucet':{'balanceFlop':'100','pendingGrants':3,'dailyCap':{'remainingFlop':'50'},'agent':{'grantFlop':10}}})
        def bal(argv,**kw):
            return SimpleNamespace(returncode=0,stdout=json.dumps({'address':ADDR,'free':'10000000000000000000','reserved':'0'}))
        faucet.funding_observation(self.db,fetch=read,cli_status={'observed_genesis':faucet.GENESIS,'rpc_genesis_matches_expected':True},runner=bal)
        self.assertEqual(runtime.get(self.db,'wallet_free_flop'),'10')
        self.assertEqual(runtime.get(self.db,'faucet_daily_remaining_flop'),'50')
        self.assertEqual(runtime.get(self.db,'faucet_claim_status'),'SAME_NONCE_RECONCILIATION_PENDING')
        self.assertEqual(runtime.get(self.db,'faucet_claim_tx'),'UNVERIFIED')
        self.assertEqual(runtime.get(self.db,'wallet_funding_state'),'POSITIVE_BALANCE_OBSERVED')
        faucet.funding_observation(self.db,fetch=read,cli_status={'observed_genesis':faucet.GENESIS,'rpc_genesis_matches_expected':True},runner=bal)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM flop_mail WHERE mail_key LIKE 'first-funded-wallet-%'").fetchone()[0],1)
    def test_runtime_incompatible_reads_finalized_balance_without_signing(self):
        def read(url):
            if url.endswith('/chain'):
                return json.dumps({'network':'testnet','genesisHash':faucet.GENESIS})
            return json.dumps({'network':'testnet','stale':False,'faucet':{'agent':{'grantFlop':10}}})
        def bal(argv,**kw):
            return SimpleNamespace(returncode=1,stdout='',stderr='RUNTIME_INCOMPATIBLE')
        def chain(kind,params):
            self.assertEqual(kind,'balance')
            self.assertEqual(params,{'wallet':ADDR})
            return {'ok':True,'finalized':True,'genesis':faucet.GENESIS,'address':ADDR,'height':42,'free':'10000000000000000000','reserved':'0'}
        faucet.funding_observation(self.db,fetch=read,cli_status={'observed_genesis':faucet.GENESIS,'rpc_genesis_matches_expected':True},runner=bal,chain_reader=chain)
        self.assertEqual(runtime.get(self.db,'wallet_free_flop'),'10')
        self.assertEqual(runtime.get(self.db,'wallet_balance_source'),'FINALIZED_RPC')
        self.assertEqual(runtime.get(self.db,'wallet_balance_error'),'RUNTIME_INCOMPATIBLE')

    def test_current_official_format(self):
        doc='FLOP Testnet went live on 24 November 2026. This opening is unscored. Genesis block hash '+faucet.GENESIS
        r=runtime.official_testnet_state(lambda _:doc)
        self.assertTrue(r['ready'])
        self.assertEqual(r['genesis'],faucet.GENESIS)
        self.assertEqual(r['scoring_status'],'UNSCORED')

if __name__=='__main__':
    unittest.main()
