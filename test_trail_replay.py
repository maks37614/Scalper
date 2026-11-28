import unittest
from trail_replay import evaluate,summarize

P=dict(entry=100.,qty=10.,sign=1,stop=99.7,target=100.9)
def data(points,p=P,fee=0):
    return dict(position={k:p[k] for k in ('entry','qty','sign')},fee=fee,frames=[[t,1,b,a,100,100,i+1,f] for i,(t,b,a,f) in enumerate(points)],truncated=False)
def points(*rows):return [(t,price,price+.01,price) for t,price in rows]
class Tests(unittest.TestCase):
    def test_trailing_vs_control(self):
        r=evaluate(data(points((100,100.4),(200,100.2),(300,99.7))),P)
        self.assertEqual(r['net_trail_20_15_v1']['reason'],'net_trailing_stop')
        self.assertAlmostEqual(r['net_trail_20_15_v1']['net'],2)
        self.assertEqual(r['fixed_control_v1']['reason'],'stop')
    def test_short(self):
        p=dict(P,sign=-1,stop=100.3,target=99.1)
        r=evaluate(data([(100,99.59,99.6,99.6),(200,99.79,99.8,99.8)],p),p)
        self.assertAlmostEqual(r['net_trail_20_15_v1']['net'],2)
    def test_fees_prevent_activation(self):
        r=evaluate(data(points((100,100.3),(200,100.1)),fee=.0006),P)
        self.assertIsNone(r['net_trail_20_15_v1']['net'])
    def test_latched_depth(self):
        d=data([(100,99.6,99.61,None),(200,100,100.01,100)])
        self.assertEqual(evaluate(d,P)['fixed_control_v1']['reason'],'stop')
        d=data([(100,99.6,99.61,None),(850,100,100.01,100)])
        self.assertEqual(evaluate(d,P)['fixed_control_v1']['reason'],'unresolved_depth')
    def test_timeout(self):
        r=evaluate(data(points((15000,100.1))),P)
        self.assertTrue(all(v['reason']=='timeout' for v in r.values()))
    def test_no_future_invention(self):
        d=data(points((100,100.1)));d['truncated']=True
        self.assertTrue(all(v['net'] is None and v['reason']=='unresolved_recording_truncated' for v in evaluate(d,P).values()))
    def test_target_priority(self):
        r=evaluate(data(points((100,101))),P)
        self.assertTrue(all(v['reason']=='target' for v in r.values()))
    def test_invalid(self):
        with self.assertRaises(ValueError):evaluate(data(points((200,100),(100,100))),P)
        with self.assertRaises(ValueError):evaluate(data([]),dict(P,qty=20))
    def test_matched_only(self):
        full=evaluate(data(points((100,100.4),(200,100.2),(300,99.7))),P)
        partial=evaluate(data(points((100,100.4),(200,100.2))),P)
        r=summarize([full,partial]);self.assertEqual((r['recordings'],r['paired']),(2,1))
        self.assertEqual(r['variants']['net_trail_20_15_v1']['resolved'],2)
        self.assertAlmostEqual(r['variants']['net_trail_20_15_v1']['delta_vs_control'],5)
if __name__=='__main__':unittest.main()
