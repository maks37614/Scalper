import unittest
from dashboard import trade_price, trade_levels, level_display

class TradeDisplayTests(unittest.TestCase):
    def test_tick_and_historical_fallback(self):
        p=dict(execution_rules=dict(price_tick='0.0100'))
        self.assertEqual(trade_price(67.137552,p),'67.14')
        self.assertEqual(trade_price(67.137552,{}),'67.1376')
        self.assertEqual(trade_price(.000012345678,{}),'0.0000123457')
        self.assertEqual(trade_price(0,{}),'—')
        self.assertEqual(trade_price(None,{}),'—')
        self.assertEqual(trade_price(.000000000000000001,{}),'1e-18')
    def test_signed_distances(self):
        for sign in (-1,1):
            p=dict(entry=100.,stop=100*(1-sign*.003),target=100*(1+sign*.009),sign=sign)
            sl,tp,rr=trade_levels(p)
            self.assertAlmostEqual(sl,.3)
            self.assertAlmostEqual(tp,.9)
            self.assertAlmostEqual(rr,3)
            self.assertIn('(0.300%)',level_display(p['stop'],p,sl))
        self.assertEqual(trade_levels({}),(None,None,None))
        self.assertIsNone(trade_levels(dict(entry=100,stop=100,target=101,sign=1))[2])

if __name__=='__main__':unittest.main()
