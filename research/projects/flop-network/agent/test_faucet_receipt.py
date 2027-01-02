import json,tempfile,unittest
from pathlib import Path
import faucet_receipt as r
KEY='initial-faucet-'+'a'*24+'-cycle-2'
class ReceiptTests(unittest.TestCase):
    def test_private_durable_nonce_bound(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            self.assertIsNone(r.load(root,KEY,'123'))
            r.save(root,KEY,'123','opaque-token')
            self.assertEqual(r.load(root,KEY,'123'),'opaque-token')
            self.assertIsNone(r.load(root,KEY,'124'))
            with self.assertRaises(ValueError):r.save(root,KEY,'123','another-token')
            p=r.path_for(root,KEY,'123');p.chmod(0o644)
            with self.assertRaises(ValueError):r.load(root,KEY,'123')
    def test_receipt_status_and_backoff(self):
        self.assertEqual(r.classify(202,{'status':'pending'},'1200',100)['retry_at'],1300)
        self.assertEqual(r.classify(202,{'status':'pending'},None,100)['receipt_status'],'ASYNC_PENDING')
        self.assertEqual(r.classify(429,{},'10',100)['retry_at'],3700)
        self.assertEqual(r.classify(502,{'reason':'transfer_failed'},None,100)['receipt_status'],'ASYNC_TRANSFER_FAILED_REVIEW')
        self.assertEqual(r.classify(200,{'status':'finalized'},None,100)['receipt_status'],'RECEIPT_STATUS_UNVERIFIED')
        x=r.classify(200,{'status':'included','txHash':'0x'+'A'*64,'receipt':'do-not-print'},None,100)
        self.assertEqual(x['tx_hash'],'0x'+'a'*64)
        self.assertNotIn('receipt',x)
        self.assertNotIn('do-not-print',json.dumps(x))
        self.assertNotIn('tx_hash',r.classify(503,{'status':'finalized','txHash':'0x'+'a'*64},None,100))
if __name__=='__main__':unittest.main()
