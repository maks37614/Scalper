import unittest
from entry_book_context import evaluate
N=1800000000000
S=dict(direction='up',price=100.,signal_at=N-100,decision_at=N-50)
Q=(N,99.99,100.01,100.,100.,1)

class Book:
    at=N;seq=1
    def __init__(self,sign=1,wall=True):
        self.sign=sign;self.wall=wall
    def side(self,buy):
        prices=[100.01,100.02,100.03,100.04] if buy else [99.99,99.98,99.97,99.96]
        return [(p,500 if i==1 and self.wall and buy==(self.sign==1) else 10) for i,p in enumerate(prices)]

class Tests(unittest.TestCase):
    def test_both_directions(self):
        for sign,direction in ((1,'up'),(-1,'down')):
            r=evaluate(dict(S,direction=direction),Q,N,Book(sign))
            self.assertEqual(r['label'],'opposing_wall')
            self.assertGreater(r['wall_usd'],49000)
    def test_stall(self):
        c=dict(label='stall_candidate',recent_usd=40000,delta_recent=80)
        self.assertEqual(evaluate(S,Q,N,Book(),c)['label'],'stall_with_wall')
        self.assertEqual(evaluate(S,Q,N,Book(),dict(c,recent_usd=1000))['label'],'opposing_wall')
    def test_no_wall(self):
        self.assertEqual(evaluate(S,Q,N,Book(wall=False))['label'],'no_wall')
    def test_quote_reversal_both_sides(self):
        self.assertEqual(evaluate(S,(N,99.90,99.91,1,1,1),N)['label'],'quote_reversal')
        self.assertEqual(evaluate(dict(S,direction='down'),(N,100.09,100.10,1,1,1),N)['label'],'quote_reversal')
        self.assertEqual(evaluate(S,(N,99.90,100.01,1,1,1),N)['label'],'no_book')
    def test_stale_and_before_signal(self):
        self.assertEqual(evaluate(S,Q,N+1001,Book())['label'],'unavailable')
        self.assertEqual(evaluate(S,(N-101,*Q[1:]),N,Book())['label'],'unavailable')
    def test_wrong_sequence(self):
        self.assertEqual(evaluate(S,(*Q[:5],2),N,Book())['label'],'no_book')
    def test_bbo_mismatch(self):
        self.assertEqual(evaluate(S,(N,99.98,100.01,1,1,1),N,Book())['label'],'no_book')
    def test_missing_levels(self):
        class Thin(Book):
            def side(self,buy):return super().side(buy)[:2]
        self.assertEqual(evaluate(S,Q,N,Thin())['label'],'insufficient_levels')
if __name__=='__main__':unittest.main()
