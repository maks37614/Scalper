import unittest
import time
from quote_entry import acquire

class Socket:
    def __init__(self,fail=False):self.fail=fail;self.closed=False
    async def send(self,msg):
        if self.fail:raise OSError('broken')
    async def recv(self):return '{"quote":1}'
    async def close(self):self.closed=True
class Pool:
    def __init__(self,s):self.s=s
    def take(self,e):return self.s
def sub(*a):return {}
def parse(m,route):return m['quote']

class Tests(unittest.IsolatedAsyncioTestCase):
    async def test_fallback(self):
        warm=Socket(True);cold=Socket()
        async def connect(*a):return cold
        ws,q,route=await acquire('binance','XUSDT',Pool(warm),time.monotonic()+1,connect,sub,parse,bool)
        self.assertEqual((ws,q,route),(cold,1,'cold'));self.assertTrue(warm.closed);self.assertFalse(cold.closed)
    async def test_warm(self):
        warm=Socket()
        async def connect(*a):raise AssertionError('unnecessary')
        ws,q,route=await acquire('bybit','XUSDT',Pool(warm),time.monotonic()+1,connect,sub,parse,bool)
        self.assertEqual(route,'warm');self.assertFalse(ws.closed)
    async def test_deadline(self):
        warm=Socket()
        async def connect(*a):raise AssertionError('unnecessary')
        with self.assertRaises(TimeoutError):await acquire('binance','XUSDT',Pool(warm),time.monotonic()-1,connect,sub,parse,bool)
        self.assertTrue(warm.closed)
if __name__=='__main__':unittest.main()
