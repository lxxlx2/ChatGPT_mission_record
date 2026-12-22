"""Offline digest tests; never sign or send."""
import unittest
from datetime import datetime, timezone
from daily_status import digest_snapshot
import grant_accounting

class TestDailyDigest(unittest.TestCase):
    def test_exact_recent_window_and_redaction(self):
        now=datetime.fromtimestamp(90000,timezone.utc)
        wallet='test-wallet'
        kv={'wallet_address':wallet,'scored_voucher_raw':'9','wallet_last_known_free_flop':'7',
            'faucet_refill_eligible':'true','faucet_gate_detail':'SIGNING_HELD_OR_UNVERIFIED',
            'faucet_signing_held':'true','cycle_status':'SCORED_FEE_WINDOW_WAIT','secret':'not-allowed'}
        def row(n,t):
            c='0x'+str(n)*64
            return {'wallet':wallet,'genesis':grant_accounting.GENESIS,'state':'VOUCHER_VERIFIED','channel':c,'phase_at_epoch':t,
                    'prompt':'private','evidence':{'ok':True,'state':'VOUCHER_VERIFIED','channel':c,
                       'tx':'0x'+str(n+3)*64,'block':n,'issued_raw':'123','spent_raw':'1000','miner_paid_raw':'850'}}
        rows=[row(1,1000),row(2,89999),{'state':'OUTPUT_VERIFIED'}]
        chain={'ok':True,'height':42,'voucher_raw':'999','free_raw':'4000','nonce':'secret'}
        d=digest_snapshot(kv,rows,0,chain,now)
        self.assertEqual(d['voucher_increase_24h_raw'],'123')
        self.assertEqual(d['settlements_24h'],1)
        self.assertEqual(d['active_sessions'],1)
        self.assertEqual(d['balance_source'],'FINALIZED_RPC')
        self.assertEqual(d['voucher_raw'],'999')
        self.assertNotIn('wallet',d);self.assertNotIn('nonce',d);self.assertNotIn('prompt',d)
        d=digest_snapshot(kv,rows,1,None,now)
        self.assertEqual(d['balance_source'],'LOCAL_LAST_KNOWN')
        self.assertIsNone(d['voucher_increase_24h_raw']);self.assertIsNone(d['free_raw'])
        self.assertFalse(d['window_complete'])
        d=digest_snapshot(kv,[rows[1],rows[1]],0,None,now)
        self.assertFalse(d['window_complete'])
        self.assertIsNone(d['settlements_24h'])
