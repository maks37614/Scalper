import unittest
from rejection_audit import RejectionAudit,HORIZONS,MAX_TRACKS

N=1800000000000
class Tests(unittest.TestCase):
    def test_forward_both_directions(self):
        for sign in (-1,1):
            logs=[];a=RejectionAudit(logs.append);key=('binance','XUSDT')
            self.assertTrue(a.start(key,'weak_move',sign,N,100,N+100,1))
            for i in range(1,31):
                a.update(key,N+i*1000,100+sign*i*.01,i+1,N+i*1000+100)
            self.assertEqual(a.count,0);self.assertEqual(len(logs),1)
            r=logs[0];self.assertEqual(r['status'],'complete')
            self.assertEqual(set(r['points']),set(map(str,HORIZONS)))
            self.assertAlmostEqual(r['points']['30000']['move_bps'],30)
            self.assertEqual(r['mae_bps'],0)
    def test_no_backfill_or_stale(self):
        logs=[];a=RejectionAudit(logs.append);key=('binance','XUSDT')
        a.start(key,'weak_move',1,N,100,N,1)
        a.update(key,N+1900,101,2,N+1900)
        a.update(key,N+2000,102,3,N+4000)
        self.assertEqual(logs[0]['status'],'stale_trade')
        self.assertIn(1000,logs[0]['missing_ms'])
        self.assertEqual(logs[0]['points'],{})
    def test_bounds_timeout(self):
        logs=[];a=RejectionAudit(logs.append)
        for i in range(MAX_TRACKS+1):a.start(('binance',str(i)),'history',1,N,100,N,1)
        self.assertEqual(a.count,MAX_TRACKS);self.assertEqual(a.skipped,1)
        a.expire(N+32001);self.assertEqual(a.count,0)
        self.assertEqual(len(logs),MAX_TRACKS)
        self.assertTrue(all(r['status']=='timeout' for r in logs))
    def test_duplicate_and_gap(self):
        logs=[];a=RejectionAudit(logs.append);k=('binance','XUSDT')
        a.start(k,'history',-1,N,100,N,1)
        a.update(k,N+1000,90,1,N+1000)
        a.update(k,N+3000,90,2,N+3000)
        self.assertEqual(logs[0]['status'],'trade_gap')
        self.assertEqual(logs[0]['mfe_bps'],0)
if __name__=='__main__':unittest.main()
