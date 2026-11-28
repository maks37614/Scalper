import unittest
from liquidity import LiquidityAudit

class Book:
    def __init__(self, amount=400, ask=100.01):
        self.asks=[(ask,10),(100.02,10),(100.03,amount),(100.04,10),(100.05,10)]
        self.bids=[(99.99,10),(99.98,10),(99.97,400),(99.96,10),(99.95,10)]
    def side(self,buy):return self.asks if buy else self.bids

class Tests(unittest.TestCase):
    def test_deplete_refill(self):
        a=LiquidityAudit(1);a.update(Book(),0);a.update(Book(100),.2);a.update(Book(380),.4)
        self.assertEqual(a.counts['depletion'],1);self.assertEqual(a.counts['refill'],1)
    def test_no_attribution_when_outside(self):
        a=LiquidityAudit(1);a.update(Book(),0)
        b=Book();b.asks=[(100.04,10),(100.05,10),(100.06,10),(100.07,10)]
        a.update(b,.2);self.assertEqual(a.counts['depletion'],0)
    def test_gap_resets(self):
        a=LiquidityAudit(1);a.update(Book(),0);a.update(Book(100),1)
        self.assertEqual(a.counts['depletion'],0)
    def test_absorption_candidate(self):
        a=LiquidityAudit(1);flow=dict(status='ready',recent_usd=80000,recent_delta_pct=60)
        for i in range(12):a.update(Book(),i*.2,flow)
        self.assertEqual(a.counts['absorption_candidate'],1)
    def test_short_and_no_flow(self):
        a=LiquidityAudit(-1)
        for i in range(12):a.update(Book(),i*.2,None)
        self.assertGreater(a.largest_usd,30000);self.assertEqual(a.counts['absorption_candidate'],0)
        b=Book();b.bids[2]=(99.97,50);a.update(b,2.4)
        self.assertEqual(a.counts['depletion'],1)
if __name__=='__main__':unittest.main()
