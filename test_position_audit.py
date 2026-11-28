import unittest
from position_audit import PositionAudit

P=dict(entry=100.,qty=2.,sign=1)

def q(bid,ask=None,size=10):return (1,bid,bid+.01 if ask is None else ask,size,size,1)

class Tests(unittest.TestCase):
    def test_long_peak_to_trough(self):
        a=PositionAudit(P,0,0)
        for t,price in enumerate((99.9,101,100.5,99.5)):a.observe(q(price),t*100)
        r=a.summary();self.assertAlmostEqual(r['best_net'],2.)
        self.assertAlmostEqual(r['worst_net'],-1.)
        self.assertAlmostEqual(r['drawdown_usd'],3.)
        self.assertAlmostEqual(r['drawdown_notional_bps'],150.)
    def test_short_uses_ask(self):
        a=PositionAudit(dict(P,sign=-1),0,0)
        a.observe(q(98.9,99),0);a.observe(q(100.9,101),100)
        self.assertAlmostEqual(a.summary()['drawdown_usd'],4.)
    def test_costs(self):
        a=PositionAudit(P)
        a.observe(q(100),0)
        self.assertAlmostEqual(a.summary()['worst_net'],-.33994)
        self.assertAlmostEqual(a.summary()['drawdown_usd'],.33994)
    def test_missing_depth(self):
        a=PositionAudit(P,0,0);a.observe(q(100,size=.1),0)
        self.assertIsNone(a.summary()['drawdown_usd']);self.assertEqual(a.summary()['missing'],1)
        a.observe(q(101),100);a.observe(q(100,size=.1),200);a.observe(q(99),500)
        self.assertEqual(a.summary()['max_gap_ms'],400);self.assertEqual(a.summary()['missing'],2)
    def test_depth_price(self):
        class Book:
            def fill(self,*args):return {'price':99.5}
        a=PositionAudit(P,0,0);a.observe(q(100),0,Book())
        self.assertAlmostEqual(a.summary()['worst_net'],-1.)
    def test_time_order(self):
        a=PositionAudit(P);a.observe(q(100),100)
        with self.assertRaises(ValueError):a.observe(q(100),99)
if __name__=='__main__':unittest.main()
