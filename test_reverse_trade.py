import unittest
from reverse_trade import reverse_plan
from depth_book import DepthBook

Q=(1000,99.99,100.01,100,100,1)
F=.0006
S=.0005

class Tests(unittest.TestCase):
    def original(self,sign,distance=.003):
        entry=(Q[2] if sign==1 else Q[1])*(1+sign*S)
        return dict(sign=sign,entry=entry,stop=entry*(1-sign*distance),target=entry*(1+sign*.009),qty=5,strategy='adaptive',entry_fill={'price':entry})
    def test_market_both_directions(self):
        for sign in (1,-1):
            p=self.original(sign)
            r,reason=reverse_plan(p,dict(price=100),Q,1000,2.5,F,S)
            self.assertIsNone(reason)
            self.assertEqual(r['sign'],-sign)
            self.assertAlmostEqual(r['stop'],r['entry']*(1-r['sign']*.003))
            self.assertAlmostEqual(r['target'],r['entry']*(1+r['sign']*.003))
            self.assertEqual(r['entry'],(Q[2] if -sign==1 else Q[1])*(1-sign*S))
            self.assertNotEqual(r['entry'],p['entry'])
            self.assertLessEqual(r['planned_risk'],2.5)
            self.assertLessEqual(r['qty']*r['entry'],1000)
            self.assertEqual(r['strategy'],'reverse_market_30_30_adaptive')
            self.assertEqual(r['entry_model'],'market_bbo')
    def test_no_extra_signal_deviation_gate(self):
        p=self.original(1)
        r,reason=reverse_plan(p,dict(price=101),Q,1000,2.5,F,S)
        self.assertIsNone(reason)
    def test_original_target_does_not_gate_fixed_levels(self):
        r,reason=reverse_plan(self.original(1,.0001),dict(price=100),Q,1000,2.5,F,S)
        self.assertIsNone(reason)
        self.assertAlmostEqual(r['target'],r['entry']*.997)
    def test_liquidity_caps_size(self):
        q=(*Q[:3],.1,.1,1)
        r,reason=reverse_plan(self.original(1),dict(price=100),q,1000,2.5,F,S)
        self.assertIsNone(reason);self.assertEqual(r['qty'],.1)
    def test_no_liquidity(self):
        q=(*Q[:3],0.,100,1)
        self.assertEqual(reverse_plan(self.original(1),dict(price=100),q,1000,2.5,F,S)[1],'reverse_depth')
    def test_depth_fill_and_budget(self):
        book=DepthBook('binance','TESTUSDT')
        q=book.update(dict(e='depthUpdate',s='TESTUSDT',E=1000,u=1,b=[['99.99','0.1'],['99.85','100']],a=[['100.01','100']]))
        r,reason=reverse_plan(self.original(1,.005),dict(price=100),q,1000,2.5,F,S,book)
        self.assertIsNone(reason)
        self.assertEqual(r['entry_model'],'market_depth')
        self.assertEqual(r['entry_fill']['levels'],2)
        self.assertGreater(r['entry_fill']['impact_bps'],5)
        self.assertEqual(r['entry'],book.fill(False,r['qty'],S)['price'])
        self.assertLessEqual(r['planned_risk'],2.5)
        self.assertGreater(r['planned_risk'],2.49)
    def test_zero_budget(self):
        self.assertEqual(reverse_plan(self.original(-1),dict(price=100),Q,990,0,F,S)[1],'reverse_risk')
if __name__=='__main__':unittest.main()
