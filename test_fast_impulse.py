import unittest
from fast_impulse import shock_window,live_candidate

N=1800000000000

def row(first,last,buy=9000,sell=0,count=3,at=N+200):
    return [at//1000,first,last,min(first,last),max(first,last),buy,sell,count,at]

class Tests(unittest.TestCase):
    def test_long_short(self):
        self.assertEqual(shock_window(row(100,108),None,N+200)['events'],3)
        self.assertLess(shock_window(row(100,60,0,9000),None,N+200)['movePct'],-39)
    def test_boundary(self):
        prev=row(100,100,at=N-100)
        self.assertGreater(shock_window(row(101,101),prev,N+200)['movePct'],.5)
    def test_old_anchor(self):
        prev=row(100,100,at=N-999)
        self.assertIsNone(shock_window(row(101,101),prev,N+200))
    def test_volume_and_delta(self):
        for r in (row(100,108,4000),row(100,108,9000,count=2),row(100,108,5000,5000),row(100,108,0,9000)):
            self.assertIsNone(shock_window(r,None,N+200))
    def test_live_boundary(self):
        s=dict(signal_at=N-1500,decision_at=N)
        self.assertTrue(live_candidate(s,N+1000))
        self.assertFalse(live_candidate(s,N+1001))
        self.assertFalse(live_candidate(dict(s,signal_at=N-1501),N+1000))
    def test_invalid_clock(self):
        self.assertFalse(live_candidate(dict(signal_at=N+1,decision_at=N),N))
        self.assertFalse(live_candidate(dict(signal_at=N,decision_at=N+1),N))
        self.assertFalse(live_candidate({},N))
if __name__=='__main__':unittest.main()
