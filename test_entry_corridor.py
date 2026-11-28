import unittest
from depth_book import DepthBook
from entry_book_context import corridor
from impulse_quality import assess,entry_gate
from test_impulse_quality import sample,N

class Tests(unittest.TestCase):
    def book(self,sign,amounts,distances):
        b=DepthBook('binance','TESTUSDT')
        side=[[str(100*(1+sign*d/10000)),str(a/(100*(1+sign*d/10000)))] for a,d in zip(amounts,distances)]
        other=[[str(100*(1-sign*distances[0]/10000)),'100']]
        q=b.update(dict(e='depthUpdate',s='TESTUSDT',E=N,u=1,b=other if sign==1 else side,a=side if sign==1 else other))
        return b,q
    def flow(self,usd=5000):
        return {'500':dict(usd=usd,delta=100),'1000':dict(usd=2*usd,delta=100)}
    def test_distributed_barrier_both_sides(self):
        for sign in (1,-1):
            b,q=self.book(sign,[10000]*5,[1,3,5,7,9])
            r=corridor(b,q,sign,self.flow(),25)
            self.assertEqual(r['label'],'opposing_barrier');self.assertAlmostEqual(r['opposing_10bps_usd'],50000)
    def test_wall_relative_to_flow(self):
        b,q=self.book(1,[50000,1000,1000],[1,5,40])
        self.assertEqual(corridor(b,q,1,self.flow(),25)['label'],'opposing_barrier')
        self.assertEqual(corridor(b,q,1,self.flow(100000),25)['label'],'observed_not_blocked')
    def test_far_cluster(self):
        b,q=self.book(-1,[1000,25000,25000,1000],[1,15,25,40])
        self.assertEqual(corridor(b,q,-1,self.flow(),25)['label'],'opposing_barrier')
    def test_limited_is_not_clear(self):
        b,q=self.book(1,[1000,1000],[1,3])
        r=corridor(b,q,1,self.flow(),25)
        self.assertEqual(r['label'],'limited_coverage');self.assertEqual(r['coverage'],'partial_band')
    def test_gate_integration(self):
        for sign in (1,-1):
            s,r,m=sample(sign);s['quality']=assess(s,r,m,N,s['price'])[0];s['price']=100.
            self.assertTrue(s['quality']['accepted'])
            b,q=self.book(sign,[100000]*5,[1,3,5,7,9])
            p=dict(entry=(q[2] if sign==1 else q[1])*(1+sign*.0005),qty=2,sign=sign)
            reason,e=entry_gate(s,q,N,p,.0006,.0005,b)
            self.assertEqual(reason,'quality_opposing_barrier',e)
    def test_no_flow_is_not_clear(self):
        b,q=self.book(1,[1000,1000],[1,40])
        self.assertEqual(corridor(b,q,1,{},25)['label'],'flow_unavailable')
if __name__=='__main__':unittest.main()
