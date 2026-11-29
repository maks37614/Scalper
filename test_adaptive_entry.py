import unittest
from adaptive_entry import movement_threshold

E=1800000000

def rows(width=.02):
    return [[t,100,100,100,100+width,100,100,4,t*1000+950] for t in range(E-60,E)]

def threshold(r,duration=100,delta=80,pace=5,median=.03):
    return movement_threshold(r,E,duration,{'medianRangePct':median},delta,pace)

class Tests(unittest.TestCase):
    def test_quiet_strong_flow(self):
        for duration in (100,250,500):
            r=threshold(rows(),duration)
            self.assertEqual(r['mode'],'strong_flow_early')
            self.assertAlmostEqual(r['applied_pct'],.20)
    def test_noisy_stays_at_legacy(self):
        r=threshold(rows(.8),250)
        self.assertGreater(r['noise_proxy_pct'],.25)
        self.assertEqual(r['applied_pct'],r['legacy_pct'])
    def test_weak_flow_keeps_legacy(self):
        for delta,pace in ((59.99,5),(80,3.99),(-80,5)):
            self.assertEqual(threshold(rows(),delta=delta,pace=pace)['applied_pct'],.25)
    def test_history_and_long_routes(self):
        for r in (rows()[6:],rows()+[rows()[0]]):
            self.assertEqual(threshold(r)['mode'],'legacy')
        for duration in (1000,5000):
            self.assertEqual(threshold(rows(),duration)['mode'],'legacy')
    def test_excludes_current_impulse(self):
        r=rows();before=threshold(r)
        for row in r[-15:]:row[4]=200
        self.assertEqual(threshold(r),before)
    def test_relaxation_bounded(self):
        r=threshold(rows(),250,median=.8)
        self.assertGreaterEqual(r['applied_pct'],r['legacy_pct']-.05)
        self.assertGreaterEqual(r['applied_pct'],.20)

if __name__=='__main__':unittest.main()
