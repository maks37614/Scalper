import tempfile
import unittest
from pathlib import Path
from entry_trade_match import CandidateTape,publish_tape,read_tape,match,repeated_refill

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
    def test_addition_without_trade_is_not_refill(self):
        a=snap(1,1,N,100);b=snap(1,2,N+100,300)
        r=match(a,b,1,rows(-1,25000),N,N+100)
        self.assertEqual(r['refill_proxy_usd'],0)
        self.assertEqual(r['label'],'observed_mixed')
    def test_gate_integration_both_sides(self):
        from depth_book import DepthBook
        from impulse_quality import assess,entry_gate
        from test_impulse_quality import sample
        for sign in (1,-1):
            s,r,m=sample(sign);s['quality']=assess(s,r,m,N,s['price'])[0];s['price']=100.
            s['quality']['windows']['500'].update(usd=50000,delta=100)
            s['quality']['windows']['1000'].update(usd=100000,delta=100)
            previous=snap(sign,1,N,200);current=snap(sign,2,N+100,200)
            b=DepthBook('binance','TESTUSDT')
            q=b.update(dict(e='depthUpdate',s='TESTUSDT',E=N+100,T=N+100,u=2,b=[[str(p),str(v)] for p,v in current[4]],a=[[str(p),str(v)] for p,v in current[3]]))
            p=dict(entry=(q[2] if sign==1 else q[1])*(1+sign*.0005),qty=2,sign=sign)
            reason,e=entry_gate(s,q,N+100,p,.0006,.0005,b,previous_depth=previous,tape_rows=rows(sign,40000),previous_transaction_at=N)
            self.assertEqual(reason,'quality_absorption_candidate',e)
            self.assertIsNone(entry_gate(s,q,N+100,p,.0006,.0005,b,previous_depth=previous)[0])
    def test_crossing_requires_aligned_directional_trades(self):
        from test_entry_path import pair
        for sign in (-1,1):
            a,b,p=pair(sign)
            r=[[N-10,1,p,100,sign],[N+50,2,p,60000,sign],[N+110,3,p,100,sign]]
            self.assertEqual(match(a,b,sign,r,N,N+100)['wall_passage']['label'],'crossed_with_trade_evidence')
            r[1][4]=-sign
            self.assertEqual(match(a,b,sign,r,N,N+100)['wall_passage']['label'],'crossed_without_sufficient_trade_evidence')
            r[1][1]=8
            self.assertEqual(match(a,b,sign,r,N,N+100)['wall_passage']['label'],'unavailable')
    def test_repeated_refill_both_directions(self):
        for sign in (-1,1):
            p=100.01 if sign==1 else 99.99
            history=[(snap(sign,i,N+(i-1)*100,200),N+(i-1)*100) for i in (1,2,3)]
            trades=[[N-10,1,p,100,sign],[N+50,2,p,18000,sign],[N+150,3,p,18000,sign],[N+210,4,p,100,sign]]
            result=repeated_refill(history,sign,trades)
            self.assertEqual(result['label'],'repeated_refill_candidate')
            self.assertEqual(result['candidate']['matched_usd'],36000)
            trades[2][4]=-sign
            self.assertEqual(repeated_refill(history,sign,trades)['label'],'no_repeated_refill')
    def test_repeated_refill_missing_gap_boundary_and_depletion(self):
        p=100.01;history=[(snap(1,i,N+(i-1)*100,200),N+(i-1)*100) for i in (1,2,3)]
        trades=[[N-10,1,p,100,1],[N+50,2,p,18000,1],[N+150,3,p,18000,1],[N+210,4,p,100,1]]
        self.assertEqual(repeated_refill(history[:2],1,trades)['label'],'unavailable')
        self.assertEqual(repeated_refill(history,1,trades[:-1])['label'],'unavailable')
        bad=[r[:] for r in trades];bad[2][1]=5
        self.assertEqual(repeated_refill(history,1,bad)['label'],'unavailable')
        bad=[r[:] for r in trades];bad[2][0]=N+100
        self.assertEqual(repeated_refill(history,1,bad)['label'],'unavailable')
        history[-1]=(snap(1,3,N+200,50),N+200)
        self.assertEqual(repeated_refill(history,1,trades)['label'],'no_repeated_refill')
    def test_repeated_refill_gate(self):
        from depth_book import DepthBook
        from impulse_quality import assess,entry_gate
        from test_impulse_quality import sample
        for sign in (-1,1):
            s,r,m=sample(sign);s['quality']=assess(s,r,m,N,s['price'])[0];s['price']=100.
            s['quality']['windows']['500'].update(usd=50000,delta=100)
            s['quality']['windows']['1000'].update(usd=100000,delta=100)
            history=[(snap(sign,i,N+(i-1)*100,200),N+(i-1)*100) for i in (1,2,3)]
            current=history[-1][0];p=100.01 if sign==1 else 99.99
            trades=[[N-10,1,p,100,sign],[N+50,2,p,18000,sign],[N+150,3,p,18000,sign],[N+210,4,p,100,sign]]
            book=DepthBook('binance','TESTUSDT')
            q=book.update(dict(e='depthUpdate',s='TESTUSDT',E=N+200,T=N+200,u=3,b=[[str(p),str(v)] for p,v in current[4]],a=[[str(p),str(v)] for p,v in current[3]]))
            position=dict(entry=(q[2] if sign==1 else q[1])*(1+sign*.0005),qty=2,sign=sign)
            reason,e=entry_gate(s,q,N+220,position,.0006,.0005,book,previous_depth=history[1][0],tape_rows=trades,previous_transaction_at=N+100,depth_history=history)
            self.assertEqual(reason,'quality_repeated_refill_candidate',e)
            self.assertIsNone(entry_gate(s,q,N+220,position,.0006,.0005,book,previous_depth=history[1][0],tape_rows=trades,previous_transaction_at=N+100)[0])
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
