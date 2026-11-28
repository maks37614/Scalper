import asyncio, unittest
from unittest.mock import patch
from websockets.protocol import State
from warm_quotes import WarmPool, subscription

class FakeSocket:
    def __init__(self):self.state=State.OPEN;self.closed=False
    async def close(self):self.closed=True;self.state=State.CLOSED
    async def send(self,msg):pass

class PoolTest(unittest.IsolatedAsyncioTestCase):
    async def test_checkout_owns_socket(self):
        ws=FakeSocket()
        async def fake_connect(*args):return ws
        pool=WarmPool()
        with patch('warm_quotes.connect',fake_connect):
            task=asyncio.create_task(pool.maintain('binance'));pool.tasks=[task]
            for _ in range(10):
                if pool.ready()['binance']:break
                await asyncio.sleep(.01)
            self.assertTrue(pool.ready()['binance'])
            self.assertIs(pool.take('binance'),ws)
            self.assertIsNone(pool.take('binance'))
            await pool.stop()
            self.assertFalse(ws.closed)
            await ws.close()
    async def test_idle_closed_on_stop(self):
        ws=FakeSocket()
        async def fake_connect(*args):return ws
        pool=WarmPool()
        with patch('warm_quotes.connect',fake_connect):
            task=asyncio.create_task(pool.maintain('bybit'));pool.tasks=[task]
            await asyncio.sleep(.01)
            self.assertTrue(pool.ready()['bybit'])
            await pool.stop()
            self.assertTrue(ws.closed)
            self.assertFalse(pool.ready()['bybit'])
    async def test_closed_not_checked_out(self):
        pool=WarmPool();ws=FakeSocket();await ws.close();pool.slots['binance']=ws
        self.assertIsNone(pool.take('binance'))
    def test_subscription(self):
        self.assertEqual(subscription('binance','XUSDT')['params'],['xusdt@bookTicker'])
        self.assertEqual(subscription('bybit','XUSDT')['args'],['orderbook.1.XUSDT'])
if __name__=='__main__':unittest.main()
