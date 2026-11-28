import unittest
from strategy import volatility,stop_distance,next_exit
V=dict(baselineWindows=9,medianRangePct=.05,p90RangePct=.10,recentRangePct=.40)

class StrategyTest(unittest.TestCase):
    def test_fixed(self):self.assertEqual(stop_distance('fixed',None,.0002),(.003,'fixed'))
    def test_units(self):self.assertEqual(stop_distance('adaptive',V,.0002),(.002,'hunter_5s'))
    def test_floor(self):self.assertEqual(stop_distance('adaptive',dict(V,p90RangePct=.06,recentRangePct=.02),.0008),(.0021000000000000003,'hunter_5s'))
    def test_missing_and_extreme(self):
        self.assertEqual(stop_distance('adaptive',None,.0002),(None,'volatility_missing'))
        self.assertEqual(stop_distance('adaptive',dict(V,recentRangePct=2),.0002),(None,'volatility_excess'))
        self.assertIsNone(volatility(dict(V,p90RangePct=10**400)))
        self.assertIsNone(volatility(dict(V,baselineWindows=6)))
    def test_trailing_both_sides(self):
        for sign in (1,-1):
            p=dict(sign=sign,entry=100.,stop=100*(1-sign*.003),target=100*(1+sign*.009),stop_distance=.003,strategy='adaptive');s={}
            self.assertIsNone(next_exit(p,100*(1+sign*.006),1000,s))
            old=s['stop'];self.assertGreater(sign*(old-100),0)
            self.assertIsNone(next_exit(p,100*(1+sign*.007),2000,s));self.assertGreaterEqual(sign*(s['stop']-old),0)
            self.assertEqual(next_exit(p,100*(1+sign*.002),3000,s),'trailing_stop')
    def test_fade_and_fixed(self):
        p=dict(sign=1,entry=100,stop=99.7,target=100.9,stop_distance=.003,strategy='adaptive');s={}
        self.assertIsNone(next_exit(p,100.08,1000,s))
        self.assertEqual(next_exit(p,99.9,5000,s),'price_fade')
        self.assertIsNone(next_exit(dict(p,strategy='fixed'),99.9,5000,{}))
    def test_stop_target_timeout_priority(self):
        p=dict(sign=1,entry=100,stop=99.7,target=100.9,stop_distance=.003,strategy='adaptive')
        self.assertEqual(next_exit(p,99.6,16000,{}),'stop')
        self.assertEqual(next_exit(p,101,16000,{}),'target')
        self.assertEqual(next_exit(p,100,16000,{}),'timeout')
if __name__=='__main__':unittest.main()
