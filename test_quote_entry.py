import unittest
import asyncio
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
    async def test_trace_fallback(self):
        warm=Socket(True);cold=Socket();trace={}
        async def connect(*a):return cold
        await acquire('binance','XUSDT',Pool(warm),time.monotonic()+1,connect,sub,parse,bool,trace=trace)
        self.assertEqual((trace['route'],trace['phase'],trace['warm_failure_phase']),('cold','accepted','subscribe'))
        self.assertGreaterEqual(trace['quote_ms'],0)
    async def test_late_parse_not_admitted(self):
        cold=Socket();trace={}
        async def connect(*a):return cold
        def slow(m,r):time.sleep(.04);return 1
        with self.assertRaises(TimeoutError):
            await acquire('binance','XUSDT',None,time.monotonic()+.02,connect,sub,slow,bool,trace=trace)
        self.assertTrue(cold.closed)
        self.assertEqual(trace['phase'],'quote')
    async def test_connect_timeout_phase(self):
        trace={}
        async def connect(*a):await asyncio.sleep(.1)
        with self.assertRaises(TimeoutError):
            await acquire('binance','XUSDT',None,time.monotonic()+.02,connect,sub,parse,bool,trace=trace)
        self.assertEqual(trace['phase'],'connect')
if __name__=='__main__':unittest.main()
