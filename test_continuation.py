import unittest
from continuation import evaluate

C=dict(hurdle_bps=24,current_fill_status='modeled')
CTX=dict(label='continuing')
B=dict(label='no_wall',book_status='sampled')

def signal(route='flow_5s',sign=1,move=.4):
    w=dict(movePct=sign*move,deltaPct=sign*60,usd=20000)
    s=dict(scanner_route=route,direction='up' if sign==1 else 'down')
    if route=='flow_5s':s.update(flow_windows={'5':w},relative_acceleration=4)
    elif route=='shock_1s':s['shock_window']=w
    else:s['micro_window']=dict(w,window_ms=int(route[6:-2]),pace_ratio=4)
    return s

class Tests(unittest.TestCase):
    def test_long_short(self):
        for sign in (-1,1):
            r=evaluate(signal(sign=sign),C,CTX,B)
            self.assertEqual(r['label'],'aligned_evidence')
            self.assertAlmostEqual(r['progress_multiple'],40/24)
    def test_route_windows(self):
        for route,ms in [('flow_5s',5000),('shock_1s',1000),('micro_100ms',100),('micro_250ms',250),('micro_500ms',500)]:
            self.assertEqual(evaluate(signal(route),C,CTX,B)['window_ms'],ms)
    def test_shock_no_acceleration_invented(self):
        r=evaluate(signal('shock_1s'),C,CTX,B)
        self.assertIsNone(r['pace_ratio']);self.assertEqual(r['label'],'cost_covered_history')
    def test_adverse_overrides_strength(self):
        for label in ('weakening','retracing','stall_candidate'):
            self.assertEqual(evaluate(signal(move=8),C,dict(label=label),B)['label'],'adverse_evidence')
        self.assertEqual(evaluate(signal(),C,CTX,dict(B,label='quote_reversal'))['label'],'adverse_evidence')
    def test_cost_and_wall(self):
        self.assertEqual(evaluate(signal(move=.1),C,CTX,B)['label'],'below_cost')
        self.assertEqual(evaluate(signal(),C,CTX,dict(B,label='opposing_wall'))['label'],'wall_risk')
    def test_missing_explicit(self):
        r=evaluate(signal(),dict(C,current_fill_status='unavailable'),None,None)
        self.assertEqual(r['label'],'cost_covered_history')
        self.assertEqual(set(r['flags']),{'context_missing','book_missing','exit_depth_unknown'})
    def test_bad_evidence(self):
        self.assertIsNone(evaluate(signal(),None,CTX,B))
        s=signal('micro_100ms');s['micro_window']['window_ms']=500
        self.assertIsNone(evaluate(s,C,CTX,B))
        self.assertIsNone(evaluate(signal(),dict(C,hurdle_bps=float('nan')),CTX,B))
    def test_zero_hurdle(self):
        self.assertIsNone(evaluate(signal(),dict(C,hurdle_bps=0),CTX,B)['progress_multiple'])
if __name__=='__main__':unittest.main()
