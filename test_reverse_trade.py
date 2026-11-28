import unittest
from reverse_trade import reverse_plan

Q=(1000,99.99,100.01,100,100,1)
F=.0006
S=.0005

class Tests(unittest.TestCase):
    def original(self,sign,distance=.003):
        entry=(Q[2] if sign==1 else Q[1])*(1+sign*S)
        return dict(sign=sign,entry=entry,stop=entry*(1-sign*distance),target=entry*(1+sign*.009),qty=5,strategy='adaptive')
    def test_exact_swaps_and_size(self):
        for sign in (1,-1):
            p=self.original(sign)
            r,reason=reverse_plan(p,dict(price=100),Q,1000,2.5,F,S)
            self.assertIsNone(reason)
            self.assertEqual((r['sign'],r['stop'],r['target']),(-sign,p['target'],p['stop']))
            self.assertEqual(r['entry'],(Q[2] if -sign==1 else Q[1])*(1-sign*S))
            self.assertLessEqual(r['planned_risk'],2.5)
            self.assertLessEqual(r['qty']*r['entry'],1000)
            self.assertEqual(r['strategy'],'reverse_adaptive')
    def test_already_at_target(self):
        p=self.original(1,.0001)
        self.assertEqual(reverse_plan(p,dict(price=100),Q,1000,2.5,F,S)[1],'reverse_levels')
    def test_depth_reject(self):
        q=(*Q[:3],.0001,.0001,1)
        self.assertEqual(reverse_plan(self.original(1),dict(price=100),q,1000,2.5,F,S)[1],'reverse_depth')
    def test_book_fill(self):
        class Book:
            def fill(self,buy,qty,slip):
                return dict(price=100.07 if buy else 99.93,impact_bps=1)
        r,reason=reverse_plan(self.original(1),dict(price=100),Q,1000,2.5,F,S,Book())
        self.assertIsNone(reason);self.assertEqual(r['entry'],99.93)
        self.assertLessEqual(r['planned_risk'],2.5)
    def test_deviation(self):
        self.assertEqual(reverse_plan(self.original(1),dict(price=101),Q,1000,2.5,F,S)[1],'reverse_deviation')
if __name__=='__main__':unittest.main()
