import unittest
from entry_score import flow_score,entry_score,selection_key
N=1800000000000
def quality():
    return dict(accepted=True,progress_pct=.5,move_floor_pct=.25,delta_pct=100,pace_ratio=6,
                windows={'500':dict(efficiency_ratio=1)})
def evidence():
    return dict(accepted=True,reason='accepted',corridor=dict(label='observed_not_blocked'),
                cost=dict(full_size_hurdle_bps=25),
                liquidity_path=dict(bands={'25':dict(opposing_coverage='full_band',support_coverage='full_band',
                                                    opposing_to_flow_seconds=0,opposing_usd=1000,support_usd=2000)}))
class Tests(unittest.TestCase):
    def test_bounds_and_complete(self):
        self.assertEqual(flow_score(quality())['score'],65)
        r=entry_score(quality(),evidence(),N,N,N)
        self.assertEqual(r['score'],100)
        self.assertEqual(r['observed_max'],100)
    def test_unknown_not_rewarded(self):
        r=entry_score(quality(),{},N,N,N)
        self.assertEqual(r['score'],70)
        self.assertEqual(r['observed_max'],70)
        self.assertIsNone(r['parts']['path'])
        self.assertFalse(r['accepted'])
    def test_partial_band(self):
        e=evidence();e['liquidity_path']['bands']['25']['support_coverage']='partial_band'
        r=entry_score(quality(),e,N,N,N)
        self.assertIsNone(r['parts']['support'])
        self.assertLess(r['score'],100)
    def test_block_independent_of_score(self):
        e=evidence();e.update(accepted=False,reason='quality_absorption_candidate',trade_match={'label':'absorption_candidate'})
        r=entry_score(quality(),e,N,N,N)
        self.assertFalse(r['accepted']);self.assertEqual(r['parts']['path'],0)
        self.assertEqual(r['reason'],'quality_absorption_candidate')
    def test_age_and_hot_tiebreak(self):
        a=dict(symbol='AUSDT',quality=quality(),signal_at=N-800,decision_at=N)
        b=dict(a,symbol='BUSDT',signal_at=N-100)
        self.assertGreater(selection_key(b,N,['AUSDT']),selection_key(a,N,['AUSDT']))
        a['signal_at']=b['signal_at']
        self.assertGreater(selection_key(a,N,['AUSDT']),selection_key(b,N,['AUSDT']))
    def test_extension_and_invalid(self):
        q=quality();q['phase']={'label':'extended_continuing'}
        self.assertLess(flow_score(q)['score'],65)
        self.assertEqual(flow_score({'pace_ratio':float('nan')})['score'],0)
    def test_gate_integration(self):
        from test_impulse_quality import sample
        from impulse_quality import assess,entry_gate
        from depth_book import DepthBook
        for sign in (-1,1):
            s,r,m=sample(sign);s['quality']=assess(s,r,m,N,s['price'])[0]
            self.assertIn('flow_score',s['quality'])
            ref=s['price'];b=DepthBook('binance','TESTUSDT')
            q=b.update(dict(e='depthUpdate',s='TESTUSDT',E=N,u=1,b=[[str(ref-.01),'100']],a=[[str(ref+.01),'100']]))
            p=dict(entry=(q[2] if sign==1 else q[1])*(1+sign*.0005),qty=2,sign=sign)
            reason,e=entry_gate(s,q,N,p,.0006,.0005,b)
            self.assertIsNone(reason,e);self.assertTrue(e['score']['accepted'])
            reason,e=entry_gate(s,q,N+251,p,.0006,.0005,b)
            self.assertEqual(reason,'quality_quote_stale');self.assertFalse(e['score']['accepted'])
if __name__=='__main__':unittest.main()
