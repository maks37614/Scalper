import unittest
from market_scanner import Tape,Scanner,catalog_rows,trade_rows
N=1800000000000
class Tests(unittest.TestCase):
    def test_catalog(self):
        self.assertEqual(catalog_rows('binance',[dict(symbol='WLFIUSDT',status='TRADING',contractType='PERPETUAL',quoteAsset='USDT'),dict(symbol='XUSDT',status='BREAK',contractType='PERPETUAL',quoteAsset='USDT')]),{'WLFIUSDT'})
        self.assertEqual(catalog_rows('bybit',[dict(symbol='WLFIUSDT',status='Trading',contractType='LinearPerpetual',settleCoin='USDT')]),{'WLFIUSDT'})
    def test_public_trade(self):
        msg=dict(e='aggTrade',s='WLFIUSDT',T=N,p='2',q='100',nq='75',m=True,a=1)
        self.assertEqual(list(trade_rows('binance',msg,{'WLFIUSDT'})),[('WLFIUSDT',N,2.,150.,-1,1)])
        msg=dict(topic='publicTrade.WLFIUSDT',data=[dict(s='WLFIUSDT',T=N,p='2',v='100',S='Buy',i='a',BT=True)])
        self.assertEqual(list(trade_rows('bybit',msg,{'WLFIUSDT'})),[])
    def shock(self,sign):
        tape=Tape();prices=(100,100+sign*2,100+sign*8)
        for i,p in enumerate(prices[:2]):
            self.assertIsNone(tape.push(N+i*100,p,3000,sign,i+1,N+i*100,'binance','WLFIUSDT'))
        result=tape.push(N+200,prices[-1],3000,sign,3,N+200,'binance','WLFIUSDT')
        self.assertIsNone(tape.push(N+1000,prices[-1],1000,sign,4,N+1000,'binance','WLFIUSDT'))
        return result
    def test_extreme_both_directions(self):
        for sign in (1,-1):
            s=self.shock(sign)
            self.assertEqual(s['direction'],'up' if sign==1 else 'down')
            self.assertEqual(s['scanner_route'],'shock_1s')
            self.assertEqual(s['signal_at'],N+200)
    def test_boundary_jump(self):
        t=Tape()
        t.push(N,100,3000,1,1,N,'binance','XUSDT')
        for i in range(3):t.push(N+400+i*100,100,3000,1,2+i,N+400+i*100,'binance','XUSDT')
        for i in range(3):s=t.push(N+1000+i*100,101,3000,1,5+i,N+1000+i*100,'binance','XUSDT')
        self.assertEqual(s['scanner_route'],'shock_1s')
    def test_no_signal_on_stale_or_duplicate(self):
        t=Tape();t.push(N,100,3000,1,1,N,'binance','XUSDT')
        t.push(N+100,110,3000,1,1,N+100,'binance','XUSDT')
        t.push(N+200,110,3000,1,2,N+3000,'binance','XUSDT')
        self.assertEqual(t.rows[0][7],1)
    def test_gap_resets(self):
        t=Tape();t.push(N,100,3000,1,1,N,'binance','XUSDT')
        t.push(N+11000,110,3000,1,2,N+11000,'binance','XUSDT')
        self.assertEqual(len(t.rows),1)
    def test_rank_and_expiry(self):
        s=Scanner();s.shards['binance',0]=(80,N);s.catalogs['binance']=100
        for i in range(30):
            s.candidates['binance',str(i)]=dict(exchange='binance',symbol=str(i),signal_at=N,decision_at=N,scanner_rank=i)
        rows,status,meta=s.snapshot(N)
        self.assertEqual((status,len(rows),meta['overflow'],rows[0]['scanner_rank']),('ok',25,5,29))
        self.assertEqual(s.snapshot(N+1001)[0],[])
    def test_disconnected_shard(self):
        s=Scanner();s.candidates['binance','XUSDT']=dict(decision_at=N,scanner_rank=1)
        s.clear('binance',['XUSDT'])
        self.assertEqual(s.snapshot(N)[0],[])
        self.assertEqual(s.snapshot(N)[1],'starting')
if __name__=='__main__':unittest.main()
