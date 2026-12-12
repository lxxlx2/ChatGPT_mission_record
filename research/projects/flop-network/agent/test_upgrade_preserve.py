import time,unittest
from upgrade_existing import preserve_shape,preserve_observation,GENESIS

class PreserveTests(unittest.TestCase):
    def setUp(self):
        self.j=dict(wallet="wallet",genesis=GENESIS,state="SDK_STARTED",
                    before_runtime=1014049,sdk_version="0.16.0",channel_scan_scope="WALLET_RESERVATIONS",
                    before_nonce="42",channel_scan_nonce="42",before_free_raw="20",before_voucher="10",
                    before_height=100,phase_at_epoch=time.time()-60,previous_channels=["0x"+"a"*64])
        self.b=dict(ok=True,nonce="42",free_raw="20",voucher_raw="10",height=101)
        self.e=dict(ok=False,code="WALLET_JOURNAL_UNVERIFIED",spec=1014049,liveSpec=1014049,
                    nonce="42",bestNonce="42",poolNonce="42",reserved="0",bestReserved="0",finalCount="0",bestCount="0")
    def test_young_intent_may_be_preserved_not_retired(self):
        self.assertTrue(preserve_shape(self.j,"wallet"))
    def test_unsafe_shapes_rejected(self):
        for change in (dict(channel="0x"+"b"*64),dict(fee_check={}),dict(reported_tx="x"),
                       dict(nonce_fence={}),dict(sdk_version="0.17.1"),dict(wallet="foreign"),
                       dict(phase_at_epoch=float("nan")),dict(state="CHANNEL_PREPARED"),
                       dict(previous_channels=[{}])):
            self.assertFalse(preserve_shape({**self.j,**change},"wallet"))
    def test_wallet_evidence_required(self):
        self.assertTrue(preserve_observation(self.j,self.b,self.e))
        for change in (dict(poolNonce="43"),dict(finalCount="1"),dict(bestReserved="1"),dict(code="OTHER")):
            self.assertFalse(preserve_observation(self.j,self.b,{**self.e,**change}))
        self.assertFalse(preserve_observation(self.j,{**self.b,"free_raw":"19"},self.e))
