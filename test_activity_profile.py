import unittest
from activity_profile import profile,qualifies

END=1000

def rows(usd=50,range_pct=.01):
    return [[s,100,100,100,100*(1+range_pct/100),usd,0,1,s*1000] for s in range(END-60,END-15)]

def window(usd=1500,move=.07,delta=60,events=10):
    return dict(usd=usd,movePct=move,deltaPct=delta,events=events)

class Tests(unittest.TestCase):
    def test_quiet(self):
        p=profile(rows(),END)
        self.assertEqual((p['baseline'],p['pace_floor'],p['move_floor']),(5000,15000,.06))
        self.assertTrue(qualifies(window(),window(5000),p))
    def test_active(self):
        p=profile(rows(5000,.3),END)
        self.assertEqual((p['baseline'],p['pace_floor'],p['move_floor']),(300000,50000,.12))
        self.assertFalse(qualifies(window(5000,.2),window(10000),p))
        self.assertTrue(qualifies(window(80000,.2),window(100000),p))
    def test_missing_history_uses_original_floors(self):
        p=profile(rows()[::2],END)
        self.assertEqual((p['pace_floor'],p['move_floor'],p['median_range_pct']),(50000,.12,None))
        self.assertIsNone(profile(rows()[:10],END))
    def test_lookahead(self):
        a=rows();p=profile(a,END)
        self.assertEqual(profile(a+[[END-1,1,1,1,1000,1e9,0,10,0]],END),p)
    def test_direction_and_events(self):
        p=profile(rows(),END)
        self.assertTrue(qualifies(window(move=-.07,delta=-60),window(delta=-30),p))
        self.assertFalse(qualifies(window(move=-.07,delta=60),window(delta=30),p))
        self.assertFalse(qualifies(window(events=4),window(),p))
    def test_old_thresholds_never_tightened(self):
        for usd in (50,500,5000):
            p=profile(rows(usd,.5),END)
            self.assertTrue(qualifies(window(max(50000,3*p['baseline'])/12+1,.13),window(delta=30),p))
    def test_duplicate_seconds(self):
        a=rows();self.assertIsNone(profile(a+[a[0]],END))
if __name__=='__main__':unittest.main()
