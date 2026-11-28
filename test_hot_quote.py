import asyncio
import time
import unittest
from collections import deque
from types import SimpleNamespace
from websockets.protocol import State
from hot_quote import HotQuote,HotPool,select_hint,select_hints
from quote_entry import acquire

class Socket:
    state=State.OPEN
    def __init__(self):
        self.closed=False;self.reader=False;self.sent=0;self.queue=asyncio.Queue()
    async def recv(self):
        if self.reader:raise AssertionError('concurrent reader')
        self.reader=True
        try:return await self.queue.get()
        finally:self.reader=False
    async def send(self,msg):self.sent+=1
    async def close(self):self.closed=True

class Tests(unittest.IsolatedAsyncioTestCase):
    async def setup_hot(self):
        ws=Socket()
        async def connect(*args):return ws
        hot=HotQuote(connect)
        hot.update('XUSDT')
        await ws.queue.put('{"e":"bookTicker","s":"XUSDT"}')
        for _ in range(100):
            if hot.ready():break
            await asyncio.sleep(.001)
        self.assertTrue(hot.ready())
        return hot,ws
    async def test_exclusive_handoff(self):
        h,ws=await self.setup_hot()
        self.assertIsNone(await h.take('YUSDT'))
        self.assertIs(await h.take('XUSDT'),ws)
        self.assertFalse(ws.reader);self.assertFalse(ws.closed)
        await h.stop()
        self.assertFalse(ws.closed)
        await ws.close()
    async def test_stale_refused_and_closed(self):
        h,ws=await self.setup_hot()
        h.slot['received']=time.monotonic()-2
        self.assertIsNone(await h.take('XUSDT'))
        await h.stop()
        self.assertTrue(ws.closed)
    async def test_hot_acquisition_no_subscribe(self):
        h,ws=await self.setup_hot()
        class Pool:
            async def take_hot(self,e,s):return await h.take(s)
            def take(self,e):raise AssertionError('unneeded warm')
        async def connect(*args):raise AssertionError('unneeded cold')
        async def feed():
            await asyncio.sleep(.01);await ws.queue.put('{"quote":1}')
        task=asyncio.create_task(feed())
        result=await acquire('binance','XUSDT',Pool(),time.monotonic()+1,connect,lambda *a:{},lambda m,r:m.get('quote'),bool)
        self.assertEqual(result,(ws,1,'hot'));self.assertEqual(ws.sent,0)
        await task;await h.stop();await ws.close()
    async def test_pool_bound_and_independent_handoff(self):
        sockets={}
        async def connect(url,*args):
            symbol=url.split('/')[-1].split('@')[0].upper()
            ws=Socket();sockets[symbol]=ws
            await ws.queue.put('{"e":"bookTicker","s":"'+symbol+'"}')
            return ws
        pool=HotPool(connect)
        pool.update(['AUSDT','BUSDT','CUSDT','DUSDT','EUSDT'])
        try:
            for _ in range(100):
                if len(pool.ready_symbols())==4:break
                await asyncio.sleep(.001)
            self.assertEqual(pool.ready_symbols(),['AUSDT','BUSDT','CUSDT','DUSDT'])
            self.assertIs(await pool.take('BUSDT'),sockets['BUSDT'])
            self.assertFalse(sockets['BUSDT'].reader)
            self.assertIsNone(await pool.take('BUSDT'))
            self.assertEqual(pool.ready_symbols(),['AUSDT','CUSDT','DUSDT'])
            pool.update(['EUSDT','FUSDT','GUSDT','HUSDT'])
            self.assertLessEqual(len(pool.slots),4)
        finally:await pool.stop()
        self.assertFalse(sockets['BUSDT'].closed)
        self.assertTrue(sockets['AUSDT'].closed)
        await sockets['BUSDT'].close()
    def test_eligible_hint_ranking(self):
        now=1800000000000
        def tape(usd,move):
            return SimpleNamespace(last_at=now,rows=deque([[now//1000,100,100+move,100,100+move,usd,0,4,now]]))
        tapes={('binance','BTCUSDT'):tape(1000000,.01),('binance','XUSDT'):tape(5000,.5)}
        self.assertEqual(select_hints(tapes,now,lambda s:s!='BTCUSDT'),['XUSDT'])
        self.assertEqual(select_hints(tapes,now,limit=1),['XUSDT'])
    def test_hint(self):
        now=1800000000000
        def tape(at,usd):return SimpleNamespace(last_at=at,rows=deque([[now//1000,100,100.1,100,100.1,usd,0,4,at]]))
        self.assertEqual(select_hint({('binance','XUSDT'):tape(now,5000),('binance','OLDUSDT'):tape(now-1001,100000),('bybit','YUSDT'):tape(now,100000)},now),'XUSDT')
if __name__=='__main__':unittest.main()
