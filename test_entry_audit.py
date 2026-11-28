import unittest
from entry_audit import assess
N=1800000000000
S=dict(direction='up',price=100.,signal_at=N-500,decision_at=N-200)
Q=(N-10,100.02,100.04,10.,10.,1)

class Tests(unittest.TestCase):
    def test_long(self):
        a=assess(S,Q,N)
        self.assertAlmostEqual(a['mid_move_bps'],3.)
        self.assertAlmostEqual(a['signed_entry_bps'],9.002)
        self.assertEqual(a['decision_age_ms'],200)
        self.assertEqual(a['hunter_delay_ms'],300)
        self.assertEqual(a['quote_age_ms'],10)
    def test_short(self):
        a=assess(dict(S,direction='down'),(N,99.96,99.98,10,10,1),N)
        self.assertAlmostEqual(a['mid_move_bps'],3.)
        self.assertAlmostEqual(a['signed_entry_bps'],8.998)
    def test_fill_override(self):
        a=assess(S,Q,N,position={'entry':100.15})
        self.assertAlmostEqual(a['signed_entry_bps'],15.)
        self.assertEqual(a['price_source'],'modeled_fill')
    def test_adverse(self):
        a=assess(S,(N,99.90,99.92,10,10,1),N)
        self.assertEqual(a['drift_band'],'adverse')
        self.assertLess(a['mid_move_bps'],0)
    def test_age_band(self):
        self.assertEqual(assess(S,Q,N+600)['age_band'],'750+')
    def test_reverse(self):
        a=assess(S,Q,N,reverse=True)
        self.assertEqual(a['trade_direction'],'down');self.assertTrue(a['reverse'])
        self.assertAlmostEqual(a['mid_move_bps'],-3.)
        self.assertIsNone(a['continuation'])
    def test_synthetic_entry_not_claimed_as_execution(self):
        a=assess(S,Q,N,position={'entry':100.15,'entry_model':'synthetic_same_entry'},reverse=True)
        self.assertEqual(a['price_source'],'synthetic_same_entry')
        self.assertIsNone(a['execution_cost_bps'])
    def test_bad_inputs(self):
        self.assertIsNone(assess(S,(N,101,100,10,10,1),N))
        self.assertIsNone(assess(dict(S,price=0),Q,N))
        self.assertIsNone(assess(S,None,N))
if __name__=='__main__':unittest.main()
