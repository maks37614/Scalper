import unittest
from entry_potential import evaluate

Q=(1000,99.99,100.01,10.,10.,1)
F=.0006
S=.0005

class Tests(unittest.TestCase):
    def test_break_even_both_sides(self):
        for sign in (1,-1):
            entry=(Q[2] if sign==1 else Q[1])*(1+sign*S)
            r=evaluate(sign,entry,Q,F,S)
            exit=r['breakeven_quote']*(1-sign*S)
            self.assertAlmostEqual(sign*(exit-entry)-F*(exit+entry),0)
            self.assertGreater(r['hurdle_bps'],22)
            self.assertLess(r['hurdle_bps'],25)
    def test_progress_labels(self):
        for move,label in ((.3,'covers_hurdle'),(.1,'below_hurdle'),(-.1,'below_hurdle')):
            r=evaluate(1,100.06,Q,F,S,dict(coverage=6,move_recent_pct=move))
            self.assertEqual(r['label'],label)
        self.assertEqual(evaluate(1,100.06,Q,F,S,dict(coverage=5,move_recent_pct=.3))['label'],'missing')
    def test_no_cost(self):
        r=evaluate(1,Q[1],Q,0,0,dict(coverage=6,move_recent_pct=0))
        self.assertEqual(r['label'],'already_at_hurdle')
        self.assertIsNone(r['progress_to_hurdle'])
    def test_size_and_net(self):
        r=evaluate(1,100.06,Q,F,S,position=dict(qty=5))
        self.assertEqual(r['current_fill_status'],'modeled')
        px=Q[1]*(1-S)
        self.assertAlmostEqual(r['current_net_bps'],(px-100.06-F*(px+100.06))/100.06*10000)
        self.assertIsNone(evaluate(1,100.06,Q,F,S,position=dict(qty=11))['current_net_bps'])
    def test_depth(self):
        class Book:
            at=1000;seq=1
            def fill(self,buy,qty,slip):
                assert not buy and qty==5
                return dict(price=99.8)
        r=evaluate(1,100.06,Q,F,S,position=dict(qty=5),book=Book())
        self.assertLess(r['current_net_bps'],-30)
        self.assertEqual(r['hurdle_source'],'depth')
        self.assertGreater(r['full_size_hurdle_bps'],r['hurdle_bps'])
        self.assertEqual(r['target_moves_bps']['0'],r['full_size_hurdle_bps'])
        b=Book();b.seq=2
        missing=evaluate(1,100.06,Q,F,S,position=dict(qty=5),book=b)
        self.assertEqual(missing['current_fill_status'],'unavailable')
        self.assertIsNone(missing['target_moves_bps'])
    def test_missing_and_invalid(self):
        self.assertEqual(evaluate(1,100,Q,F,S)['current_fill_status'],'size_unknown')
        self.assertIsNone(evaluate(1,100,Q,float('nan'),S))
if __name__=='__main__':unittest.main()
