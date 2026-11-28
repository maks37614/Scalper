import unittest,tempfile,os
from trader import eligible,plan,exit_plan,parse_quote,Ledger
from bridge import extract
N=1800000000000
S=dict(exchange='binance',symbol='TESTUSDT',direction='up',signal_at=N-200,decision_at=N-100,price=100)
Q=(N,99.99,100.01,100,100,10)
class Test(unittest.TestCase):
 def test_long(self):
  p=plan(S,Q,1000,N);self.assertIsNotNone(p);r=exit_plan(p,(N+1,p['stop']-.01,p['stop'],100,100,11),N+1);self.assertEqual(r[0],'stop');self.assertLess(r[2],0)
 def test_short(self):
  p=plan(dict(S,direction='down'),Q,1000,N);self.assertIsNotNone(p);r=exit_plan(p,(N+1,p['target']-.01,p['target'],100,100,11),N+1);self.assertEqual(r[0],'target');self.assertGreater(r[2],0)
 def test_reject(self):
  self.assertFalse(eligible(S,N+1001));self.assertIsNone(plan(S,(N,99,101,100,100,10),1000,N));self.assertIsNone(plan(S,(N,99.99,100.01,100,.00001,10),1000,N));self.assertIsNone(plan(S,(N,100.5,100.51,100,100,10),1000,N))
 def test_bridge(self):
  e=dict(exchange='binance',marketType='futures',symbol='TESTUSDT',direction='up',turnoverSource='observed_trades',decisionAt=N,activity=dict(stage='impulse',at=N-100,price=100),secret='not exported')
  u=dict(config=dict(enabled=True),history=[e,dict(e,activity=dict(stage='watch'))]);self.assertEqual(len(extract({'x':u})),1);self.assertNotIn('secret',extract({'x':u})[0]);self.assertEqual(extract({'x':u,'y':u}),[]);self.assertEqual(len(extract({'x':u,'y':u},'x')),1)
 def test_parse(self):
  self.assertEqual(parse_quote('binance','TESTUSDT',dict(e='bookTicker',s='TESTUSDT',E=N,b='99.99',a='100.01',B='100',A='100',u=10)),Q)
  self.assertEqual(parse_quote('bybit','TESTUSDT',dict(topic='orderbook.1.TESTUSDT',type='snapshot',ts=N,data=dict(s='TESTUSDT',b=[['99.99','100']],a=[['100.01','100']],u=10))),Q)
 def test_persistence(self):
  with tempfile.TemporaryDirectory() as d:
   path=os.path.join(d,'x.db');l=Ledger(path);self.assertTrue(l.reserve(S,N));self.assertFalse(l.reserve(S,N));l.open(S,plan(S,Q,1000,N));l.db.close();l=Ledger(path);self.assertFalse(l.can_trade(N));self.assertEqual(l.summary()['unresolved'],1);l.db.close()
if __name__=='__main__':unittest.main()
