import unittest
from exit_quality import compare,aggregate

def row(best,net,missing=0,reason='timeout'):
    return dict(strategy='fixed',model='bbo',reason=reason,best=best,net=net,missing_samples=missing)

class Tests(unittest.TestCase):
    def test_profit(self):
        self.assertEqual(compare(4,1),dict(status='positive_peak',gap=3,ratio=25))
    def test_profit_to_loss(self):
        self.assertEqual(compare(4,-1),dict(status='profit_to_loss',gap=5,ratio=-25))
    def test_no_profit(self):
        self.assertEqual(compare(-1,-3),dict(status='no_positive_peak',gap=2,ratio=None))
        self.assertIsNone(compare(0,-1)['ratio'])
    def test_unknown_and_inconsistent(self):
        self.assertEqual(compare(1,None)['status'],'unknown_exit')
        self.assertEqual(compare(None,1)['status'],'missing_peak')
        self.assertEqual(compare(1,2)['status'],'inconsistent')
        self.assertIsNone(compare(1,2)['gap'])
        self.assertEqual(compare(float('nan'),1)['status'],'missing_peak')
    def test_aggregate_matched_positive_peaks(self):
        g=aggregate([row(4,1),row(2,-1,1),row(-1,-2),row(None,2),row(5,None),row(1,2)])[0]
        self.assertEqual((g['n'],g['comparable'],g['positive'],g['profit_to_loss'],g['no_positive'],g['missing'],g['unknown'],g['inconsistent'],g['partial']),(6,3,2,1,1,1,1,1,1))
        self.assertEqual(g['peak_sum'],6);self.assertEqual(g['net_sum'],0)
        self.assertEqual(g['giveback_sum'],6);self.assertEqual(g['mean_giveback'],3);self.assertEqual(g['capture_pct'],0)
    def test_groups(self):
        groups=aggregate([row(2,1,reason='stop'),row(4,3,reason='trailing_stop')])
        self.assertEqual(len(groups),2)
        self.assertEqual(groups[1]['capture_pct'],75)
    def test_rounding(self):
        self.assertEqual(compare(1,1+1e-12)['gap'],0)
        self.assertEqual(compare(1,1+1e-12)['ratio'],100)
if __name__=='__main__':unittest.main()
