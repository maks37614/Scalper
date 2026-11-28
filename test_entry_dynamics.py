import unittest
from entry_book_context import depth_dynamics,capture_depth
from impulse_quality import entry_gate,assess
from depth_book import DepthBook
from test_impulse_quality import sample,N


def snap(sign=1,seq=1,at=N,op=100,back=100,mid=100):
    asks=tuple((mid+d*.01,op if sign==1 else back) for d in (1,2,3,4))
    bids=tuple((mid-d*.01,op if sign==-1 else back) for d in (1,2,3,4))
    return at,seq,mid,asks,bids

class Tests(unittest.TestCase):
    def test_build_both_directions(self):
        for sign in (1,-1):
            r=depth_dynamics(snap(sign),snap(sign,2,N+100,op=200),sign,10000)
            self.assertEqual(r['label'],'opposing_build')
    def test_support_loss_both_directions(self):
        for sign in (1,-1):
            r=depth_dynamics(snap(sign,back=300),snap(sign,2,N+100,back=100),sign,10000)
            self.assertEqual(r['label'],'support_withdrawal')
    def test_reduction_not_execution(self):
        r=depth_dynamics(snap(op=300),snap(seq=2,at=N+100),1,10000)
        self.assertEqual(r['label'],'opposing_reduced_unconfirmed')
    def test_missing_boundary_not_removed(self):
        a=snap(op=300);b=snap(seq=2,at=N+100,op=300)
        b=(*b[:3],b[3][1:],b[4])
        r=depth_dynamics(a,b,1,10000)
        self.assertEqual(r['opposing']['removed_usd'],0)
    def test_missing_stale_duplicate(self):
        a=snap()
        for b in (None,snap(seq=2,at=N+301),snap(at=N+100),snap(seq=2,at=N+49)):
            self.assertEqual(depth_dynamics(a,b,1,10000)['label'],'unavailable')
    def test_gate_integration(self):
        s,r,m=sample();s['quality']=assess(s,r,m,N,s['price'])[0];s['price']=100.
        # High observed flow makes static corridor pass, but a rapid addition is too large.
        s['quality']['windows']['500'].update(usd=50000,delta=100)
        s['quality']['windows']['1000'].update(usd=100000,delta=100)
        a=snap(op=10);b=snap(seq=2,at=N+100,op=100)
        book=DepthBook('binance','TESTUSDT')
        q=book.update(dict(e='depthUpdate',s='TESTUSDT',E=N+100,u=2,b=[[str(p),str(v)] for p,v in b[4]],a=[[str(p),str(v)] for p,v in b[3]]))
        p=dict(entry=q[2]*1.0005,qty=2,sign=1)
        reason,e=entry_gate(s,q,N+100,p,.0006,.0005,book,previous_depth=a)
        self.assertEqual(reason,'quality_opposing_build',e)
        self.assertIsNone(entry_gate(s,q,N+100,p,.0006,.0005,book)[0])
        self.assertEqual(capture_depth(book,q)[1],2)
if __name__=='__main__':unittest.main()
