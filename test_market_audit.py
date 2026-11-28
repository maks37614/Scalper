import unittest
from market_audit import Vacuum, ImpulseAudit

class Book:
    def __init__(self, qty=100, outer=True):
        self.asks=[(100.01,qty),(100.05,qty),(100.11,1)] if outer else [(100.01,qty),(100.05,qty)]
        self.bids=[(99.99,qty),(99.95,qty),(99.89,1)] if outer else [(99.99,qty),(99.95,qty)]
    def side(self,buy):return self.asks if buy else self.bids

class Tests(unittest.TestCase):
    def test_vacuum_both_sides(self):
        for buy in (True,False):
            a=Vacuum(buy)
            for t in (0,.2,.4,.6):a.update(Book(),t)
            for t in (.8,1.0,1.2,1.4):a.update(Book(20),t)
            self.assertEqual(a.events,1);self.assertAlmostEqual(a.latest['remaining_pct'],20)
    def test_incomplete_coverage(self):
        a=Vacuum(True)
        for t in (0,.2,.4,.6):a.update(Book(),t)
        for t in (.8,1.,1.2):a.update(Book(20,False),t)
        self.assertEqual(a.events,0)
    def test_gap_no_vacuum(self):
        a=Vacuum(True)
        for t in (0,.2,.4,.6):a.update(Book(),t)
        for t in (1.4,1.6,1.8):a.update(Book(20),t)
        self.assertEqual(a.events,0)
    def test_impulse_reversal(self):
        for sign in (1,-1):
            a=ImpulseAudit(dict(sign=sign,entry=100))
            for i in range(17):
                move=.003 if i<10 else -.001
                a.update(100*(1+sign*move),i*.2,i*200,dict(status='ready',recent_delta_pct=-sign*50))
            self.assertEqual(a.candidate['kind'],'reversal');self.assertTrue(a.candidate['opposing_flow'])
    def test_impulse_stall_and_gap(self):
        a=ImpulseAudit(dict(sign=1,entry=100))
        for i in range(17):a.update(99.8,i*.2,i*200)
        self.assertEqual(a.candidate['kind'],'no_follow_through')
        b=ImpulseAudit(dict(sign=1,entry=100));b.update(100.3,0,0);b.update(99.8,3,3000)
        self.assertIsNone(b.candidate)
    def test_continuation(self):
        a=ImpulseAudit(dict(sign=1,entry=100))
        for i in range(25):a.update(100+i*.02,i*.2,i*200)
        self.assertIsNone(a.candidate)
if __name__=='__main__':unittest.main()
