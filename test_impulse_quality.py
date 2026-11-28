import unittest
from impulse_quality import assess,entry_gate,volatility,still_valid
from depth_book import DepthBook

N=1800000000000
E=N//1000
B=N//50

def sample(sign=1,weak=False,opposite=False):
    rows=[]
    for t in range(E-60,E):
        p=100+sign*max(0,t-(E-6))*.06
        buy,sell=(3000,500) if t>=E-6 else (300,50)
        rows.append([t,p,p+sign*.03,min(p,p+sign*.03),max(p,p+sign*.03),buy if sign==1 else sell,sell if sign==1 else buy,8,t*1000+950])
    micro=[]
    for i in range(20):
        p=100+sign*(i*.004 if not opposite else (.08 if i<10 else .08-(i-10)*.008))
        d=sign if not opposite or i<10 else -sign
        micro.append([B-20+i,p,p+sign*(.004 if not opposite else -.004),400 if d==1 else 50,50 if d==1 else 400,1,(B-20+i)*50+40])
    s=dict(direction='up' if sign==1 else 'down',scanner_route='flow_5s',price=micro[-1][2],signal_at=N-50,decision_at=N,
           flow_windows={'5':dict(movePct=sign*(.08 if weak else .4),deltaPct=sign*70,usd=30000)})
    return s,rows,micro

class Tests(unittest.TestCase):
    def test_both_directions(self):
        for sign in (1,-1):
            s,r,m=sample(sign);q,v=assess(s,r,m,N,s['price'])
            self.assertTrue(q['accepted'],q);self.assertEqual(len(q['windows']),6)
            self.assertGreaterEqual(v['baselineWindows'],7)
    def test_100ms_aggregate_cadence(self):
        s,r,m=sample();m=m[::2]
        self.assertTrue(assess(s,r,m,N,s['price'])[0]['accepted'])
    def test_stale_anchor_both_sides(self):
        for sign in (1,-1):
            s,r,m=sample(sign)
            self.assertEqual(assess(s,r,m,N,s['price']*(1+sign*.001))[0]['reason'],'late_chase')
            self.assertEqual(assess(s,r,m,N,s['price']*(1-sign*.0005))[0]['reason'],'retracing')
    def test_withdraw_on_live_flow(self):
        from types import SimpleNamespace
        s,r,m=sample();s['quality']=assess(s,r,m,N,s['price'])[0]
        tape=SimpleNamespace(micro=SimpleNamespace(rows=m))
        self.assertIsNone(still_valid(s,tape,N,s['price']))
        self.assertEqual(still_valid(s,tape,N,s['price']*.9995),'retracing')
        self.assertEqual(still_valid(s,tape,N,s['price']*1.001),'late_chase')
        # Opposing recent 250ms trades, still near the original anchor.
        tape.micro.rows=[[B-5+i,100.12-i*.01,100.11-i*.01,0,1000,2,(B-5+i)*50+40] for i in range(5)]
        self.assertEqual(still_valid(s,tape,N,s['price']),'live_flow')
    def test_weak(self):
        s,r,m=sample(weak=True)
        self.assertEqual(assess(s,r,m,N,s['price'])[0]['reason'],'weak_move')
    def test_opposite(self):
        s,r,m=sample(opposite=True)
        self.assertEqual(assess(s,r,m,N,s['price'])[0]['reason'],'opposite_flow')
    def test_fast_routes_and_relative_pace(self):
        s,r,m=sample();s.update(scanner_route='shock_1s',shock_window=dict(usd=5000,movePct=.6,deltaPct=70))
        self.assertTrue(assess(s,r,m,N,s['price'])[0]['accepted'])
        s['shock_window']['usd']=500
        self.assertEqual(assess(s,r,m,N,s['price'])[0]['reason'],'weak_pace')
        s.update(scanner_route='micro_500ms',micro_window=dict(usd=5000,movePct=.35,deltaPct=70,window_ms=500))
        q,v=assess(s,r,m,N,s['price']);self.assertTrue(q['accepted']);self.assertIsNotNone(v)
        for k in ('100','250','500','1000','3000','5000'):
            self.assertIn('pace_ratio',q['windows'][k])
    def test_missing_micro(self):
        s,r,m=sample()
        self.assertEqual(assess(s,r,[],N,s['price'])[0]['reason'],'micro_missing')
    def test_history(self):
        s,r,m=sample()
        self.assertIsNone(volatility(r[-10:],E))
    def test_depth_gate(self):
        s,r,m=sample();s['quality']=assess(s,r,m,N,s['price'])[0]
        ref=s['price'];b=DepthBook('binance','TESTUSDT')
        q=b.update(dict(e='depthUpdate',s='TESTUSDT',E=N,u=1,b=[[str(ref-.01),'100']],a=[[str(ref+.01),'100']]))
        p=dict(entry=q[2]*1.0005,qty=2,sign=1)
        self.assertIsNone(entry_gate(s,q,N,p,.0006,.0005,b)[0])
        self.assertEqual(entry_gate(s,q,N,p,.0006,.0005,b,require_ioc=True)[0],'quality_exit_depth')
        self.assertIsNone(entry_gate(s,q,N,p,.0006,.0005,b,dict(partial=False,filled_qty=2),True)[0])
        self.assertEqual(entry_gate(s,q,N,p,.0006,.0005,None)[0],'quality_book_missing')
        p['qty']=200
        self.assertEqual(entry_gate(s,q,N,p,.0006,.0005,b)[0],'quality_exit_depth')
    def test_cost_gate(self):
        s,r,m=sample();s['quality']=assess(s,r,m,N,s['price'])[0];s['quality']['progress_pct']=.1
        ref=s['price'];b=DepthBook('binance','TESTUSDT')
        q=b.update(dict(e='depthUpdate',s='TESTUSDT',E=N,u=1,b=[[str(ref-.01),'100']],a=[[str(ref+.01),'100']]))
        self.assertEqual(entry_gate(s,q,N,dict(entry=q[2]*1.0005,qty=2,sign=1),.0006,.0005,b)[0],'quality_below_cost')
if __name__=='__main__':unittest.main()
