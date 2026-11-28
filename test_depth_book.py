import unittest
from depth_book import DepthBook,walk

class DepthTest(unittest.TestCase):
    def test_walk(self):
        r=walk([(100,2),(101,4)],4,True,0)
        self.assertEqual(r['vwap'],100.5);self.assertEqual(r['levels'],2)
        r=walk([(100,2),(99,4)],4,False,0)
        self.assertEqual(r['vwap'],99.5);self.assertAlmostEqual(r['impact_bps'],50)
        self.assertIsNone(walk([(100,2)],4,True))
    def test_binance(self):
        b=DepthBook('binance','XUSDT')
        m=dict(e='depthUpdate',s='XUSDT',E=1000,u=12,pu=11,b=[['99','2']],a=[['100','3'],['101','4']])
        self.assertEqual(b.update(m),(1000,99.,100.,2.,3.,12))
        self.assertEqual(b.update(dict(m,E=1001,u=13,pu=12,a=[['102','4']]))[2],102)
        with self.assertRaises(ValueError):b.update(dict(m,E=1002,u=15,pu=14))
    def test_bybit_delta(self):
        b=DepthBook('bybit','XUSDT')
        m=dict(topic='orderbook.50.XUSDT',type='snapshot',ts=1000,data=dict(s='XUSDT',u=10,b=[['99','2'],['98','4']],a=[['100','3'],['101','4']]))
        b.update(m)
        d=dict(topic=m['topic'],type='delta',ts=1001,data=dict(s='XUSDT',u=14,b=[['99','0'],['98.5','5']],a=[]))
        self.assertEqual(b.update(d),(1001,98.5,100.,5.,3.,14))
        with self.assertRaises(ValueError):b.update(m)
    def test_crossed_invalid_and_duplicate(self):
        for bids in ([['101','1']],[['99','nan']],[['99','1'],['99.0','2']]):
            b=DepthBook('binance','XUSDT')
            with self.assertRaises(ValueError):b.update(dict(e='depthUpdate',s='XUSDT',E=1000,u=12,b=bids,a=[['100','1']]))
    def test_evidence(self):
        b=DepthBook('binance','XUSDT')
        b.update(dict(e='depthUpdate',s='XUSDT',E=1000,u=12,b=[['99.99','2']],a=[['100.01','3']]))
        self.assertAlmostEqual(b.evidence(1)['opposing_usd'],300.03)
        self.assertAlmostEqual(b.evidence(-1)['opposing_usd'],199.98)
if __name__=='__main__':unittest.main()
