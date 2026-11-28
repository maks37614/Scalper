import asyncio
import time
import unittest
from collections import deque
from types import SimpleNamespace
from websockets.protocol import State
from hot_quote import HotQuote,select_hint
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
    def test_hint(self):
        now=1800000000000
        def tape(at,usd):return SimpleNamespace(last_at=at,rows=deque([[now//1000,100,100.1,100,100.1,usd,0,4,at]]))
        self.assertEqual(select_hint({('binance','XUSDT'):tape(now,5000),('binance','OLDUSDT'):tape(now-1001,100000),('bybit','YUSDT'):tape(now,100000)},now),'XUSDT')
if __name__=='__main__':unittest.main()
