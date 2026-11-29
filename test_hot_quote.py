import asyncio
import time
import unittest
from collections import deque
from types import SimpleNamespace
from websockets.protocol import State
from hot_quote import HotQuote,HotPool,select_hint,select_hints,early_activity
from quote_entry import acquire
from depth_book import DepthBook
from entry_book_context import capture_depth,hot_pair_usable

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
    async def test_seed_is_history_and_fresh_frame_required(self):
        import json
        ws=Socket()
        async def connect(*args):return ws
        h=HotQuote(connect,True);h.update('XUSDT')
        now=int(time.time()*1000)
        def frame(seq,at,pu):
            return dict(e='depthUpdate',s='XUSDT',E=at,T=at,u=seq,pu=pu,b=[['99','2']],a=[['101','2']])
        older=frame(9,now-200,8);seed=frame(10,now-100,9);new=frame(11,now,10)
        await ws.queue.put(json.dumps(older));await ws.queue.put(json.dumps(seed))
        for _ in range(100):
            if h.ready() and len(h.slot['depth_seed'])==2:break
            await asyncio.sleep(.001)
        self.assertTrue(h.ready())
        class Pool:
            async def take_hot_seeded(self,e,s):return await h.take(s,True)
            async def take_hot(self,e,s):raise AssertionError('expected seed lease')
            def take(self,e):raise AssertionError('unneeded warm')
        book=DepthBook('binance','XUSDT');history=[]
        def parse(m,r):
            q=book.update(m);history.append(capture_depth(book,q));return q
        seen=[]
        def accept(q):seen.append(q[5]);return True
        async def feed():
            await asyncio.sleep(.01);await ws.queue.put(json.dumps(new))
        task=asyncio.create_task(feed())
        try:
            _,q,route=await acquire('binance','XUSDT',Pool(),time.monotonic()+1,connect,lambda *a:{},parse,accept,True,seed_hot=True)
            self.assertEqual((q[5],route,seen),(11,'hot',[11]))
            self.assertEqual([x[1] for x in history],[9,10,11])
            self.assertTrue(hot_pair_usable(history[1],history[2],now-10,now+10))
            self.assertFalse(hot_pair_usable(history[1],history[2],now+1,now+10))
            self.assertFalse(hot_pair_usable(history[1],history[2],now-10,now+301))
        finally:
            await task;await h.stop();await ws.close()
    def test_hot_pair_boundaries(self):
        p=(1000,10);q=(1100,11)
        self.assertTrue(hot_pair_usable(p,q,1050,1200))
        self.assertFalse(hot_pair_usable(p,(1049,11),1000,1100))
        self.assertFalse(hot_pair_usable(p,(1301,11),1000,1301))
        self.assertFalse(hot_pair_usable(p,(1100,10),1000,1200))
        self.assertFalse(hot_pair_usable(p,q,1251,1300))
        self.assertFalse(hot_pair_usable(None,q,1050,1200))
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
    def test_early_activity_requires_direction_and_completed_history(self):
        now=1800000000000;end=now//50
        for sign in (-1,1):
            rows=deque()
            for i in range(20):
                p=100+sign*max(0,i-9)*.005
                usd=100 if i<10 else 500
                rows.append([end-20+i,p,p,usd if sign==1 else 0,usd if sign==-1 else 0,1 if i<10 else 2,(end-20+i)*50+49])
            tape=SimpleNamespace(last_at=now,micro=SimpleNamespace(rows=rows))
            r=early_activity(tape,now)
            self.assertIsNotNone(r);self.assertGreater(sign*r['delta'],0)
            self.assertIsNone(early_activity(tape,now+501))
            rows.pop()
            self.assertIsNone(early_activity(tape,now))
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
