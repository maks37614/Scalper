import unittest
from reverse_trade import reverse_plan

Q=(1000,99.99,100.01,100,100,1)
F=.0006
S=.0005

class Tests(unittest.TestCase):
    def original(self,sign,distance=.003):
        entry=(Q[2] if sign==1 else Q[1])*(1+sign*S)
        return dict(sign=sign,entry=entry,stop=entry*(1-sign*distance),target=entry*(1+sign*.009),qty=5,strategy='adaptive',entry_fill={'price':entry})
    def test_exact_swaps_and_size(self):
        for sign in (1,-1):
            p=self.original(sign)
            r,reason=reverse_plan(p,dict(price=100),Q,1000,2.5,F,S)
            self.assertIsNone(reason)
            self.assertEqual((r['sign'],r['entry'],r['stop'],r['target']),(-sign,p['entry'],p['target'],p['stop']))
            self.assertAlmostEqual(r['planned_risk'],2.5)
            self.assertLessEqual(r['qty']*r['entry'],1000)
            self.assertEqual(r['strategy'],'reverse_same_adaptive')
            self.assertIsNone(r['entry_fill'])
            self.assertEqual(r['original_plan']['entry_fill'],p['entry_fill'])
            self.assertEqual(r['entry_model'],'synthetic_same_entry')
    def test_no_extra_depth_or_deviation_gate(self):
        class Book:
            def fill(self,*args):raise AssertionError('must not request an opposite entry fill')
        p=self.original(1)
        r,reason=reverse_plan(p,dict(price=101),(*Q[:3],.0001,.0001,1),1000,2.5,F,S,Book())
        self.assertIsNone(reason);self.assertEqual(r['entry'],p['entry'])
    def test_no_extra_quote_level_gate(self):
        p=self.original(1,.0001)
        r,reason=reverse_plan(p,dict(price=100),Q,1000,2.5,F,S)
        self.assertIsNone(reason);self.assertEqual(r['target'],p['stop'])
    def test_invalid_original_levels(self):
        p=self.original(1);p['stop']=p['entry']
        self.assertEqual(reverse_plan(p,dict(price=100),Q,1000,2.5,F,S)[1],'reverse_levels')
    def test_budget(self):
        p=self.original(-1)
        r,reason=reverse_plan(p,dict(price=100),Q,990,.5,F,S)
        self.assertIsNone(reason);self.assertAlmostEqual(r['planned_risk'],.5)
        self.assertEqual(reverse_plan(p,dict(price=100),Q,990,0,F,S)[1],'reverse_risk')
if __name__=='__main__':unittest.main()
