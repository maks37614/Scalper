import unittest
from market_universe import Universe,MinuteVolume,admitted,volume_trade,ticker_volumes

N=1800000000000

class Tests(unittest.TestCase):
    def feed(self,u,s='XUSDT',usd=2000):
        for i in range(61):u.record(s,N-60000+i*1000,i+1,usd,N-60000+i*1000)
    def test_thresholds(self):
        u=Universe();u.update([dict(symbol='XUSDT',quoteVolume='100000000')],N)
        self.feed(u,usd=100000/60)
        e=u.evidence('XUSDT',N);self.assertIsNotNone(e)
        self.assertAlmostEqual(e['av_1m'],100000)
        self.assertTrue(admitted(dict(exchange='binance',universe=e),N))
        self.assertFalse(admitted(dict(exchange='bybit',universe=e),N))
    def test_both_conditions(self):
        u=Universe();u.update([dict(symbol='XUSDT',quoteVolume='99999999')],N)
        self.feed(u);self.assertIsNone(u.evidence('XUSDT',N))
        u.update([dict(symbol='XUSDT',quoteVolume='100000000')],N)
        self.assertIsNotNone(u.evidence('XUSDT',N))
        u.clear('XUSDT');self.feed(u,usd=1000)
        self.assertIsNone(u.evidence('XUSDT',N))
    def test_current_second_excluded(self):
        m=MinuteVolume()
        for i in range(60):m.push(N-60000+i*1000,i+1,1000,N-60000+i*1000)
        m.push(N,61,999999,N)
        self.assertEqual(m.value(N),60000)
        self.assertEqual(m.value(N+1000),1058999)
    def test_rolling_and_warmup(self):
        m=MinuteVolume()
        for i in range(61):m.push(N+i*1000,i+1,1000,N+i*1000)
        self.assertIsNone(m.value(N+59000))
        self.assertEqual(m.value(N+60000),60000)
        m.push(N+61000,62,100000,N+61000)
        self.assertEqual(m.value(N+61000),60000)
        self.assertEqual(m.value(N+62000),159000)
    def test_duplicate_gap_and_stale(self):
        m=MinuteVolume()
        for i in range(61):m.push(N+i*1000,i+1,1000,N+i*1000)
        m.push(N+60000,61,1e9,N+60000)
        self.assertEqual(m.value(N+60000),60000)
        m.push(N+61000,62,1e9,N+64000)
        self.assertIsNone(m.value(N+64000))
        m.push(N+80000,63,1000,N+80000)
        self.assertIsNone(m.value(N+80000))
    def test_ticker_staleness(self):
        u=Universe();u.update([dict(symbol='XUSDT',quoteVolume='200000000')],N-45001)
        self.feed(u);self.assertIsNone(u.evidence('XUSDT',N))
    def test_all_trade_quantity(self):
        self.assertEqual(volume_trade(dict(e='aggTrade',s='XUSDT',T=N,a=1,p='100',q='2',nq='0'),{'XUSDT'}),('XUSDT',N,1,200.))
    def test_no_top_n(self):
        u=Universe();symbols=['X'+str(i)+'USDT' for i in range(150)]
        u.update([dict(symbol=s,quoteVolume='200000000') for s in symbols],N)
        for s in symbols:self.feed(u,s)
        self.assertEqual(sum(u.evidence(s,N) is not None for s in symbols),150)
if __name__=='__main__':unittest.main()
