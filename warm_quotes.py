"""One idle socket per exchange plus bounded Binance pre-subscriptions."""
import asyncio
import json
import time
import websockets
from websockets.protocol import State
from hot_quote import HotPool

URLS = {'binance':'wss://fstream.binance.com/public/ws',
        'bybit':'wss://stream.bybit.com/v5/public/linear'}

def subscription(exchange, symbol, depth=False):
    if exchange == 'binance':
        return {'method':'SUBSCRIBE','params':[symbol.lower()+('@depth20@100ms' if depth else '@bookTicker')],'id':1}
    return {'op':'subscribe','args':[('orderbook.50.' if depth else 'orderbook.1.')+symbol]}

async def connect(url, timeout=3):
    return await websockets.connect(url,open_timeout=timeout,close_timeout=.2,
                                    max_size=65536,max_queue=16,ping_interval=15,ping_timeout=10)

class WarmPool:
    def __init__(self,depth=False,exchanges=None):
        self.exchanges=tuple(URLS) if exchanges is None else tuple(exchanges)
        self.hot=HotPool(connect,depth)
        self.slots = {}
        self.tasks = []
        self.wake = {e:asyncio.Event() for e in URLS}
    def start(self):
        self.tasks = [asyncio.create_task(self.maintain(e)) for e in self.exchanges]
    def ready(self):
        return {e:e in self.slots and self.slots[e].state is State.OPEN for e in URLS}
    def update_hot(self,symbols):self.hot.update(symbols)
    def hot_ready(self):return self.hot.ready_symbols()
    async def take_hot(self,e,symbol):
        return await self.hot.take(symbol) if e=='binance' else None
    async def take_hot_seeded(self,e,symbol):
        return await self.hot.take(symbol,with_seed=True) if e=='binance' else None
    def take(self,e):
        ws=self.slots.get(e)
        if ws is not None and ws.state is State.OPEN:
            leased=self.slots.pop(e)
            self.wake[e].set()
            return leased
        return None
    async def maintain(self,e):
        delay=2
        while True:
            ws=None
            try:
                ws=await connect(URLS[e])
                self.wake[e].clear()
                self.slots[e]=ws
                delay=2
                started=ping_at=time.monotonic()
                while self.slots.get(e) is ws and ws.state is State.OPEN:
                    try:await asyncio.wait_for(self.wake[e].wait(),timeout=.5)
                    except TimeoutError:pass
                    if self.slots.get(e) is not ws: break
                    if e=='bybit' and time.monotonic()-ping_at>=18:
                        # The idle connection has no subscriptions. Application-level heartbeat.
                        await ws.send(json.dumps({'op':'ping'}))
                        ping_at=time.monotonic()
                        # Do not consume here: the socket may be transferred to session at any await.
                        # Rotate after 5 pings to bound queued idle replies.
                        if ping_at-started>=90: break
                if self.slots.get(e) is not ws:
                    ws=None
                    continue
            except asyncio.CancelledError:
                raise
            except Exception:
                delay=min(30,delay*2)
            finally:
                if ws is not None and self.slots.get(e) is ws:
                    self.slots.pop(e,None)
                    try: await ws.close()
                    except Exception: pass
            await asyncio.sleep(delay)
    async def stop(self):
        await self.hot.stop()
        for task in self.tasks:task.cancel()
        await asyncio.gather(*self.tasks,return_exceptions=True)
