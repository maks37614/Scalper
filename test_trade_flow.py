import unittest
from trade_flow import Flow,parse_trades,should_exit

class FlowTest(unittest.TestCase):
    def test_binance_side(self):
        m=dict(e='aggTrade',s='XUSDT',a=5,T=1000,m=True,p='10',q='20',nq='15',st=1)
        self.assertEqual(parse_trades('binance','XUSDT',m),[('5',1000,-1,150.)])
        self.assertEqual(parse_trades('binance','XUSDT',dict(m,m=False))[0][2],1)
        self.assertEqual(parse_trades('binance','XUSDT',dict(m,nq='0.00')),[])
        self.assertEqual(parse_trades('binance','XUSDT',dict(m,st=2)),[])
    def test_bybit_side_and_exclusions(self):
        a=dict(s='XUSDT',i='a',T=1000,S='Buy',p='10',v='20')
        m=dict(topic='publicTrade.XUSDT',data=[a,dict(a,i='b',S='Sell'),dict(a,i='c',BT=True),dict(a,i='d',RPI=True)])
        self.assertEqual(parse_trades('bybit','XUSDT',m),[('a',1000,1,200.),('b',1000,-1,200.)])
    def test_ready_and_exit_both_directions(self):
        for sign in (1,-1):
            f=Flow(1000)
            for i in range(21):
                f.ingest([(str(i),1000+i*200,sign if i<11 else -sign,500.)],1000+i*200,i*.2)
            s=f.snapshot(4.0,sign)
            self.assertEqual(s['status'],'ready');self.assertTrue(s['opposite_flow'])
            self.assertTrue(should_exit(s,dict(sign=sign,entry=100.),100.,100+sign*.2,6000))
            self.assertFalse(should_exit(s,dict(sign=sign,entry=100.),100.,100+sign*.2,4000))
    def test_duplicates_stale_and_gap(self):
        f=Flow(1000);f.ingest([('a',1000,1,200.)]*2,1000,0)
        self.assertEqual(len(f.rows),1)
        f.ingest([('b',1000,1,200.)],2000,.2);self.assertEqual(f.state,'stale')
        f.ingest([('c',2000,1,200.)],2000,1)
        f.ingest([('d',4000,1,200.)],4000,3)
        self.assertEqual(len(f.rows),1);self.assertNotEqual(f.snapshot(3,1)['status'],'ready')
    def test_overflow_and_preentry(self):
        f=Flow(1000,limit=1);f.ingest([('old',999,1,1.)],1000,0)
        self.assertEqual(len(f.rows),0)
        f.ingest([('a',1000,1,1.),('b',1000,1,1.)],1000,0)
        self.assertEqual(f.state,'overflow');self.assertFalse(should_exit(f.snapshot(0,1),{},0,0,6000))
if __name__=='__main__':unittest.main()
