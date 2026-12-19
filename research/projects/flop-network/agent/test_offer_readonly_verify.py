import unittest
from offer_readonly_verify import candidate,parse_cli,public_key,CATALOG
class OfferReviewTests(unittest.TestCase):
    def test_catalog_accounts(self):
        self.assertTrue(all(public_key(x["miner"]) for x in CATALOG))
    def test_candidate(self):
        miner=CATALOG[0]["miner"]
        pk=public_key(miner)
        row={"minerSignature":"0x"+"a"*128,"offer":{"miner":miner,"modelHash":"0x"+"b"*64,"precision":2,
             "minEscrow":"500000000000000000","expiry":1300000,"nonce":1}}
        item,reason=candidate(row,{pk:miner},None)
        self.assertIsNone(reason)
        self.assertEqual(item["minimum_raw"],500000000000000000)
        self.assertEqual(candidate(row,{pk:miner},pk)[1],"SELF")
        row["offer"]["minEscrow"]="4000000000000000000"
        self.assertEqual(candidate(row,{pk:miner},None)[1],"OVER_DIAGNOSTIC_BUDGET")
    def test_cli(self):
        self.assertEqual(parse_cli('{"offers":[]}')["status"],"CLI_VERIFIED_EMPTY")
        self.assertEqual(parse_cli('{"result":{"offers":[{}],"finalizedBlock":"123"}}')["count"],1)
        self.assertEqual(parse_cli('{"error":"bad"}')["status"],"CLI_OUTPUT_UNRECOGNIZED")
if __name__=="__main__":unittest.main()
