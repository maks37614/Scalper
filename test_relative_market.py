import unittest
from types import SimpleNamespace
from relative_market import completed_move,context

N=1800000000000

def tape(move):
    rows=[]
    for i in range(5):
        a=100+move*i/5/100;b=100+move*(i+1)/5/100
        sec=N//1000-5+i
        rows.append([sec,a,b,min(a,b),max(a,b),100,100,4,sec*1000+950])
    micro=[]
    for i in range(10):
        a=100+move*i/10/100;b=100+move*(i+1)/10/100
        bucket=N//50-10+i
        micro.append([bucket,a,b,100,100,2,bucket*50+40])
    return SimpleNamespace(rows=rows,micro=SimpleNamespace(rows=micro))

class Tests(unittest.TestCase):
    def test_classes_both_directions(self):
        for sign in (-1,1):
            for own,btc,eth,label in ((40,20,25,'market_aligned'),(40,8,10,'relative_strength'),(40,1,-1,'local_move'),(40,-10,-8,'counter_market'),(40,10,-8,'mixed')):
                t={('binance',s):tape(sign*v) for s,v in zip(('XUSDT','BTCUSDT','ETHUSDT'),(own,btc,eth))}
                r=context(t,'binance','XUSDT',N,sign)
                self.assertEqual(r['label'],label)
                self.assertAlmostEqual(r['windows']['5000']['coin_bps'],own)
    def test_no_future_and_missing(self):
        t=tape(40);before=completed_move(t,N,5000)
        t.rows.append([N//1000,100,10000,100,10000,1,1,1,N+10])
        self.assertEqual(completed_move(t,N,5000),before)
        t.rows.pop(1)
        self.assertIsNone(completed_move(t,N,5000))
        self.assertEqual(context({('binance','XUSDT'):t},'binance','XUSDT',N,1)['label'],'unknown')
        self.assertEqual(context({},'binance','BTCUSDT',N,1)['label'],'benchmark_self')
    def test_micro_missing_and_exchange_isolation(self):
        t=tape(40)
        self.assertAlmostEqual(completed_move(t,N,500),40)
        t.micro.rows.pop()
        self.assertIsNone(completed_move(t,N,500))
        tapes={('binance','XUSDT'):t,('binance','BTCUSDT'):tape(10),('bybit','ETHUSDT'):tape(10)}
        self.assertEqual(context(tapes,'binance','XUSDT',N,1)['label'],'unknown')
    def test_stale_end(self):
        t=tape(40)
        self.assertIsNone(completed_move(t,N+2000,5000))
        self.assertIsNone(completed_move(t,N+200,500))
if __name__=='__main__':unittest.main()
