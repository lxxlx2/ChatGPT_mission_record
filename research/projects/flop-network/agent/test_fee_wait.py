import unittest
from fee_wait import poll_window,sdk_multiplier_verdict


class FeeWaitTests(unittest.TestCase):
    def run_poll(self,values,deadline=240,latency=0):
        now=[0]; samples=[]; refreshes=[]
        def sleep(n):now[0]+=n
        def sample():
            samples.append(now[0]);now[0]+=latency
            return next(values,('WAIT',None))
        def refresh():refreshes.append(now[0])
        result=poll_window(sample,refresh,deadline,clock=lambda:now[0],sleep=sleep)
        return result,samples,refreshes

    def test_sdk_fee_multiplier_gate(self):
        base={'runtime':1014049,'sdk_fee_multiplier_raw':str(100*10**18),
              'sdk_fee_finalized_raw':str(10**18),'sdk_fee_limit_raw':str(100*10**18),'sdk_fee_gate':'READY'}
        self.assertEqual(sdk_multiplier_verdict(base),'READY')
        high={**base,'sdk_fee_multiplier_raw':str(100*10**18+1),'sdk_fee_gate':'WAIT'}
        self.assertEqual(sdk_multiplier_verdict(high),'WAIT')
        self.assertEqual(sdk_multiplier_verdict({**high,'sdk_fee_gate':'READY'}),'INVALID')
        self.assertEqual(sdk_multiplier_verdict({**base,'sdk_fee_finalized_raw':'missing'}),'INVALID')
        self.assertEqual(sdk_multiplier_verdict({'runtime':1014047}),'READY')
        self.assertEqual(sdk_multiplier_verdict({'runtime':1014049}),'INVALID')

    def test_first_low_fee_stops(self):
        r,s,f=self.run_poll(iter([('WAIT',None),('READY',123)]))
        self.assertEqual((r,s,f),(('READY',123),[15,30],[]))

    def test_invalid_stops_without_more_samples(self):
        r,s,f=self.run_poll(iter([('INVALID',None)]))
        self.assertEqual((r,s,f),(('INVALID',None),[15],[]))

    def test_high_fees_bounded_and_refresh_independent(self):
        r,s,f=self.run_poll(iter([]))
        self.assertIsNone(r);self.assertEqual(s[0],15)
        self.assertLessEqual(s[-1],210);self.assertEqual(f,[60,120,180])

    def test_no_time_left(self):
        self.assertEqual(self.run_poll(iter([]),deadline=44),(None,[],[]))

    def test_slow_rpc_no_overlap(self):
        r,s,f=self.run_poll(iter([]),latency=20)
        self.assertTrue(all(b-a>=20 for a,b in zip(s,s[1:])))
        self.assertLessEqual(s[-1],210)


if __name__=='__main__':unittest.main()
