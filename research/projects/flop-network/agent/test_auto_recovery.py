import json,tempfile,unittest
from pathlib import Path
import auto_recovery as a
class AutoRecoveryTests(unittest.TestCase):
    def test_bounded_recovery_plan(self):
        j={'state':'CHANNEL_PREPARED','before_runtime':1014049,'sdk_version':'0.16.0','before_nonce':'44','phase_at_epoch':1000}
        e={'ok':True,'state':'CHANNEL_NOT_FOUND','nonce':'44','height':1000}
        self.assertIsNone(a.action(j,e,4599))
        self.assertEqual(a.action(j,e,4600),('retire-prepared',1000))
        self.assertIsNone(a.action(j,{**e,'nonce':'45'},4600))
        self.assertIsNone(a.action(j,{**e,'ok':False},4600))
        self.assertIsNone(a.action({**j,'state':'OUTPUT_VERIFIED'},e,4600))
        f={**j,'nonce_fence':{'height':1000}}
        ev={**e,'state':'FENCE_RECONCILIATION_PENDING','height':1128}
        self.assertEqual(a.action(f,ev,4600),('retry-prepared',1128))
        self.assertIsNone(a.action(f,{**ev,'height':1127},4600))
        self.assertIsNone(a.action({**f,'nonce_fence_history':[{}]},ev,4600))
    def test_explicit_consent_bound_to_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);p=d/'auto-maintenance-consent.json'
            self.assertFalse(a.enabled(d,'a'))
            p.write_text(json.dumps({'purpose':'FLOP_TESTNET_ONLY','wallet':'a','genesis':a.GENESIS,'policy':a.POLICY}))
            p.chmod(0o600)
            self.assertTrue(a.enabled(d,'a'))
            self.assertFalse(a.enabled(d,'b'))
            p.chmod(0o644)
            self.assertFalse(a.enabled(d,'a'))
if __name__=='__main__':unittest.main()
