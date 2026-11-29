import unittest
import json
from unittest.mock import patch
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
    def test_withdraw_logs_identity_and_clears_tape_once(self):
        s=Scanner();k=('binance','XUSDT')
        s.candidates[k]=dict(direction='down',signal_at=N,decision_at=N+50,price=100.)
        s.entry_tapes[k]=object()
        with patch('builtins.print') as emit:
            s.withdraw(k,'retracing',N+100,N+90,100.1)
            s.withdraw(k,'expired',N+200)
        self.assertEqual(emit.call_count,1)
        row=json.loads(emit.call_args.args[0])
        self.assertEqual((row['reason'],row['signal_at'],row['direction']),('retracing',N,'down'))
        self.assertAlmostEqual(row['signed_move_bps'],-10)
        self.assertNotIn(k,s.entry_tapes);self.assertNotIn(k,s.candidates)
    def test_stale_diagnostic_rate_limit_and_timestamp_breakdown(self):
        s=Scanner()
        with patch('builtins.print') as emit,patch('market_scanner.time.monotonic',side_effect=[1.,2.,12.]):
            s.note_stale(('binance',1),'XUSDT',N,N+2000,{'E':N+150})
            s.note_stale(('binance',1),'XUSDT',N,N+2100,{'E':N+150})
            s.note_stale(('binance',1),'XUSDT',N+50,N,{'E':N+60})
        self.assertEqual(s.stale_events,3)
        self.assertEqual(emit.call_count,2)
        first,last=[json.loads(c.args[0]) for c in emit.call_args_list]
        self.assertEqual(first['event_age_ms'],1850)
        self.assertEqual(first['publication_delay_ms'],150)
        self.assertEqual(last['reason'],'future_trade')
    def test_watchdog_snapshot_is_visible_to_health(self):
        from feed_watchdog import FeedWatchdog
        from signal_diagnostics import sanitize_source
        s=Scanner();w=FeedWatchdog(1.);w.observe(200,2.);w.observe(1800,2.1)
        s.watchdogs['binance',1]=w;s.watchdog_reconnects=3
        with patch('market_scanner.time.monotonic',return_value=2.2):
            meta=sanitize_source(s.snapshot(N)[2])
        self.assertEqual(meta['watchdog_reconnects'],3)
        self.assertEqual(meta['watchdog_shards']['binance:1']['late'],1)
        self.assertEqual(meta['watchdog_shards']['binance:1']['fresh_age_ms'],200)
    def test_disconnected_shard(self):
        s=Scanner();s.candidates['binance','XUSDT']=dict(decision_at=N,scanner_rank=1)
        s.clear('binance',['XUSDT'])
        self.assertEqual(s.snapshot(N)[0],[])
        self.assertEqual(s.snapshot(N)[1],'starting')
if __name__=='__main__':unittest.main()
