import unittest
from impulse_entry import extract_flow,assess_flow


def sample(sign=1):
    rows=[dict(seconds=5,usd=60000,events=60,deltaPct=sign*60,movePct=sign*.15),dict(seconds=15,usd=100000,events=100,deltaPct=sign*44,movePct=sign*.3),dict(seconds=60,usd=190000,events=220,deltaPct=sign*30,movePct=sign*.4)]
    return dict(direction='up' if sign==1 else 'down',flow_windows=extract_flow({'windows':rows}))


class Tests(unittest.TestCase):
    def test_nonoverlapping_windows(self):
        a=assess_flow(sample(),0)
        self.assertAlmostEqual(a['pace_ratio'],3)
        self.assertAlmostEqual(a['baseline_ratio'],6)
        self.assertAlmostEqual(a['delta_prev10'],20)
        self.assertEqual(a['label'],'accelerating')
    def test_short(self):
        self.assertEqual(assess_flow(sample(-1),0),assess_flow(sample(),0))
    def test_weakening(self):
        s=sample();s['flow_windows']['5'].update(usd=20000,events=20,deltaPct=30,movePct=0)
        s['flow_windows']['15']['deltaPct']=55
        self.assertEqual(assess_flow(s,-4)['label'],'weakening')
        self.assertIn('retracing_after_signal',assess_flow(s,-4)['flags'])
    def test_missing(self):
        self.assertIsNone(assess_flow(dict(direction='up'),0))
        self.assertIsNone(extract_flow({'windows':[]}))
    def test_inconsistent_nested_flow(self):
        s=sample();s['flow_windows']['5']['usd']=120000
        self.assertIsNone(assess_flow(s,0))
    def test_private_fields_excluded(self):
        s=sample();rows=[dict(v,seconds=int(k),secret='x') for k,v in s['flow_windows'].items()]
        self.assertEqual(extract_flow({'windows':rows}),s['flow_windows'])
    def test_impossible_delta(self):
        s=sample();s['flow_windows']['15']['deltaPct']=-90
        self.assertIsNone(assess_flow(s,0))
if __name__=='__main__':unittest.main()
