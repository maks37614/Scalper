import unittest
from signal_diagnostics import first_seen,key,sanitize_source,timings
from bridge import inspect_history
N=1800000000000
S=dict(exchange='binance',symbol='XUSDT',direction='up',signal_at=N-200,decision_at=N-100,price=100.)

class Tests(unittest.TestCase):
    def test_first_seen_stable(self):
        a=first_seen([S],{},N)
        self.assertEqual(first_seen([S],a,N+1000),a)
        self.assertEqual(first_seen([],a,N),{})
    def test_latency(self):
        self.assertEqual(timings(S,{key(S):N-50},N),dict(activity_ms=100,bridge_ms=50,reader_ms=50,total_ms=100))
    def test_bad_clock_and_legacy(self):
        self.assertIsNone(timings(S,{},N-101))
        self.assertIsNone(timings(S,{key(S):N+1},N)['bridge_ms'])
        self.assertEqual(timings(S,{},N)['total_ms'],100)
    def test_metadata_allowlist(self):
        self.assertEqual(sanitize_source(dict(history_total=25,mtime_ms=N,secret='x',excluded=dict(not_impulse=4,password=3))),dict(history_total=25,mtime_ms=N,excluded=dict(not_impulse=4)))
    def test_filter_counts(self):
        e=dict(exchange='binance',marketType='futures',symbol='XUSDT',direction='up',turnoverSource='observed_trades',at=N-150,decisionAt=N-100,activity=dict(stage='impulse',at=N-200,price=100))
        rows,meta=inspect_history([e,dict(e,activity=dict(stage='watch')),dict(e,marketType='spot'),dict(e,decisionAt=None),None])
        self.assertEqual(rows,[S])
        self.assertEqual(meta['history_total'],5)
        self.assertEqual(meta['excluded'],dict(not_impulse=1,not_futures=1,invalid_time_or_price=1,invalid_row=1))
        self.assertEqual(meta['latest_event_at'],N-150)
if __name__=='__main__':unittest.main()
