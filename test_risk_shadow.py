import unittest
from risk_shadow import RiskShadow,make_position,unit_risk,BUDGET
from depth_book import DepthBook

S=dict(direction='up',price=100.,volatility=dict(baselineWindows=9,medianRangePct=.05,p90RangePct=.10,recentRangePct=.4))
Q=(1000,99.99,100.01,100.,100.,1)

class Tests(unittest.TestCase):
    def test_equal_risk_both_directions(self):
        for direction in ('up','down'):
            a=RiskShadow(dict(S,direction=direction),Q)
            for s in a.states.values():self.assertAlmostEqual(s['p']['risk'],BUDGET)
            self.assertGreater(a.states['risk_fixed_20_60_10_v1']['p']['qty'],a.states['risk_fixed_50_90_15_v1']['p']['qty'])
    def test_depth_individual_fill(self):
        b=DepthBook('binance','XUSDT')
        q=b.update(dict(e='depthUpdate',s='XUSDT',E=1000,u=10,b=[['99.99','1'],['99.98','100']],a=[['100.01','1'],['100.02','100']]))
        a=RiskShadow(S,q,b)
        tight=a.states['risk_fixed_20_60_10_v1']['p'];wide=a.states['risk_fixed_50_90_15_v1']['p']
        self.assertGreater(tight['entry'],wide['entry']);self.assertAlmostEqual(tight['risk'],BUDGET,places=5)
    def test_rejected_depth_and_volatility(self):
        a=RiskShadow(dict(S,volatility=None),(1000,99.99,100.01,.01,.01,1))
        self.assertFalse(a.pending());self.assertEqual(a.states['risk_adaptive_v1']['result']['reason'],'reject_volatility_missing')
        self.assertEqual(a.states['risk_fixed_20_60_10_v1']['result']['reason'],'reject_depth')
    def test_exact_stop_risk(self):
        for direction in ('up','down'):
            a=RiskShadow(dict(S,direction=direction),Q);p=a.states['risk_fixed_30_90_15_v1']['p'];stop=p['stop']
            q=(1001,stop if direction=='up' else stop-.01,stop+.01 if direction=='up' else stop,100,100,2)
            r=dict(a.update(q,1000))['risk_fixed_30_90_15_v1'];self.assertAlmostEqual(r['net'],-BUDGET)
    def test_latched_depth_deadline(self):
        a=RiskShadow(S,Q);p=a.states['risk_fixed_20_60_10_v1']['p']
        a.update((1001,p['stop']-.01,p['stop'],.01,100,2),100)
        r=dict(a.update(Q,850));self.assertIsNone(r['risk_fixed_20_60_10_v1']['net'])
    def test_abort_and_timeout(self):
        a=RiskShadow(S,Q);r=dict(a.update(Q,5000));self.assertEqual(r['risk_fixed_30_50_5_v1']['reason'],'timeout')
        self.assertTrue(a.pending());a.abort(6000);self.assertFalse(a.pending())
if __name__=='__main__':unittest.main()
