import unittest
from audit_session_costs import validate,text_digest
class CostAuditTests(unittest.TestCase):
    def test_evidence_match(self):
        j={'channel':'0x'+'a'*64,'before_height':10,'evidence':{'tx':'0x'+'b'*64,'block':20}}
        r={'ok':True,'code':'OPENING_FEE_VERIFIED','channel':j['channel'],'terminal_tx':j['evidence']['tx'],
           'opening_tx':'0x'+'c'*64,'opening_block_hash':'0x'+'d'*64,'opening_block':12,'opening_fee_raw':'400','opening_tip_raw':'0'}
        self.assertTrue(validate(j,r))
        self.assertFalse(validate(j,{**r,'opening_block':10}))
        self.assertFalse(validate(j,{**r,'terminal_tx':'0x'+'e'*64}))
        self.assertFalse(validate(j,{**r,'opening_fee_raw':'0'}))
        self.assertEqual(len(text_digest('test')),64)
        self.assertIsNone(text_digest(None))
if __name__=='__main__':unittest.main()
