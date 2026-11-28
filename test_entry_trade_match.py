import tempfile
import unittest
from pathlib import Path
from entry_trade_match import CandidateTape,publish_tape,read_tape,match

N=1800000000000
S=dict(exchange='binance',symbol='XUSDT',direction='up',signal_at=N-100)
def snap(sign,seq,at,qty):
    a=((100.01,qty if sign==1 else 100),(100.02,100))
    b=((99.99,qty if sign==-1 else 100),(99.98,100))
    return at,seq,100.,a,b

def rows(sign,usd):
    p=100.01 if sign==1 else 99.99
    return [[N-10,1,p,100,sign],[N+50,2,p,usd,sign],[N+110,3,p,100,sign]]

class Tests(unittest.TestCase):
    def test_refill_candidate_both_sides(self):
        for sign in (1,-1):
            r=match(snap(sign,1,N,200),snap(sign,2,N+100,200),sign,rows(sign,40000),N,N+100)
            self.assertEqual(r['label'],'absorption_candidate')
            self.assertEqual(r['refill_proxy_usd'],40000)
    def test_reduction_vs_no_matching_trade(self):
        a=snap(1,1,N,300);b=snap(1,2,N+100,100)
        self.assertEqual(match(a,b,1,rows(1,25000),N,N+100)['label'],'trade_consistent_reduction')
        self.assertEqual(match(a,b,1,rows(-1,25000),N,N+100)['label'],'unexplained_reduction')
        self.assertEqual(match(a,b,1,rows(-1,25000),N,N+100)['trade_usd'],0)
    def test_gaps_bounds_and_wrong_price(self):
        a=snap(1,1,N,300);b=snap(1,2,N+100,100);r=rows(1,25000)
        self.assertEqual(match(a,b,1,r[1:],N,N+100)['label'],'unavailable')
        self.assertEqual(match(a,b,1,r[:-1],N,N+100)['label'],'unavailable')
        r[1][1]=4
        self.assertEqual(match(a,b,1,r,N,N+100)['label'],'unavailable')
        r=rows(1,25000);r[1][2]=100.03
        self.assertEqual(match(a,b,1,r,N,N+100)['trade_usd'],0)
        r=rows(1,25000);r[1][0]=N
        self.assertEqual(match(a,b,1,r,N,N+100)['label'],'unavailable')
    def test_boundary_outside_visible_range(self):
        a=snap(1,1,N,300);b=snap(1,2,N+100,100)
        b=(*b[:3],b[3][1:],b[4])
        self.assertEqual(match(a,b,1,rows(1,25000),N,N+100)['trade_usd'],0)
    def test_buffer_and_identity(self):
        t=CandidateTape(S)
        for i in range(140):t.push(N+i,i,100.,100.,1)
        self.assertEqual(len(t.rows),128)
        t.push(N+140,139,100.,100.,1)
        self.assertEqual(t.rows[-1][0],N+139)
        with tempfile.TemporaryDirectory() as root:
            p=Path(root)/'entry_tape.json'
            publish_tape(p,[S],{('binance','XUSDT'):t},N+140)
            self.assertEqual(len(read_tape(p,S,N+140)),128)
            self.assertIsNone(read_tape(p,dict(S,signal_at=N),N+140))
            self.assertIsNone(read_tape(p,S,N+391))
if __name__=='__main__':unittest.main()
