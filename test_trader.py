import unittest,tempfile,os
from trader import eligible,plan,plan_checked,exit_plan,parse_quote,Ledger,signal_shape,process_lock
from warm_quotes import subscription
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
 def test_reverse_admission(self):
  from reverse_trade import reverse_net_exit,net_return
  for direction in ('up','down'):
   s=dict(S,direction=direction);original=plan(s,Q,1000,N)
   p,reason=plan_checked(s,Q,1000,N,reverse=True)
   self.assertIsNone(reason);self.assertEqual(p['sign'],-original['sign'])
   self.assertAlmostEqual(net_return(p,p['stop']*(1-p['sign']*.0005),.0006),-.003)
   self.assertAlmostEqual(net_return(p,p['target']*(1-p['sign']*.0005),.0006),.003)
   self.assertEqual(p['entry'],(Q[2] if p['sign']==1 else Q[1])*(1+p['sign']*.0005))
   self.assertNotEqual(p['entry'],original['entry'])
   self.assertEqual(p['entry_model'],'market_bbo')
   for px,expected in ((p['target'],'target'),(p['stop'],'stop')):
    quote=(N+1,px if p['sign']==1 else px-.01,px+.01 if p['sign']==1 else px,100,100,11)
    self.assertEqual(reverse_net_exit(p,quote,10,.0006,.0005)[0],expected)
    r=exit_plan(p,quote,N+1);self.assertEqual(r[0],expected)
    self.assertAlmostEqual(r[2]/(p['entry']*p['qty']),.003 if expected=='target' else -.003)
   self.assertEqual(reverse_net_exit(p,Q,15000,.0006,.0005)[0],'timeout')
   self.assertLessEqual(p['planned_risk'],2.5)
 def test_bridge(self):
  e=dict(exchange='binance',marketType='futures',symbol='TESTUSDT',direction='up',turnoverSource='observed_trades',decisionAt=N,activity=dict(stage='impulse',at=N-100,price=100),secret='not exported')
  u=dict(config=dict(enabled=True),history=[e,dict(e,activity=dict(stage='watch'))]);self.assertEqual(len(extract({'x':u})),1);self.assertNotIn('secret',extract({'x':u})[0]);self.assertEqual(extract({'x':u,'y':u}),[]);self.assertEqual(len(extract({'x':u,'y':u},'x')),1)
 def test_parse(self):
  self.assertEqual(parse_quote('binance','TESTUSDT',dict(e='bookTicker',s='TESTUSDT',E=N,b='99.99',a='100.01',B='100',A='100',u=10)),Q)
  self.assertEqual(parse_quote('bybit','TESTUSDT',dict(topic='orderbook.1.TESTUSDT',type='snapshot',ts=N,data=dict(s='TESTUSDT',b=[['99.99','100']],a=[['100.01','100']],u=10))),Q)
 def test_persistence(self):
  with tempfile.TemporaryDirectory() as d:
   path=os.path.join(d,'x.db');l=Ledger(path);self.assertTrue(l.reserve(S,N));self.assertFalse(l.reserve(S,N));l.open(S,plan(S,Q,1000,N));l.db.close();l=Ledger(path);self.assertFalse(l.can_trade(N));self.assertEqual(l.summary()['unresolved'],1);l.db.close()
 def test_remaining_budget(self):
  p=plan(S,Q,1000,N,.5);self.assertIsNotNone(p);r=exit_plan(p,(N+1,p['stop'],p['stop']+.01,100,100,11),N+1);self.assertAlmostEqual(r[2],-.5,places=8)
  self.assertEqual(plan_checked(S,Q,1000,N,.001)[1],'risk_budget_below_minimum')
  self.assertEqual(plan_checked(S,Q,1000,N,0)[1],'risk_budget')
 def test_rejection_reasons(self):
  self.assertEqual(plan_checked(S,(N,99,101,100,100,10),1000,N)[1],'spread')
  self.assertEqual(plan_checked(S,(N,99.99,100.01,100,.00001,10),1000,N)[1],'entry_depth')
  self.assertIsNone(parse_quote('binance','TESTUSDT',[]))
 def test_invalid_bridge(self):
  e=dict(exchange='binance',marketType='futures',symbol='TESTUSDT',direction='up',turnoverSource='observed_trades',decisionAt=None,activity=dict(stage='impulse',at=N-100,price=100))
  u=dict(config=dict(enabled=True),history=[e]);self.assertEqual(extract({'x':u}),[])
 def test_outcome(self):
  with tempfile.TemporaryDirectory() as d:
   l=Ledger(os.path.join(d,'db'));l.record(S,'attempt');l.record(S,'spread');self.assertEqual(l.db.execute('SELECT outcome FROM outcomes').fetchall(),[('spread',)]);l.db.close()
 def test_symbol_and_shape(self):
  self.assertTrue(eligible(dict(S,symbol='XUSDT'),N));self.assertFalse(signal_shape(dict(S,price=10**400)));self.assertFalse(signal_shape(dict(S,decision_at=None)))
 def test_subscriptions(self):
  self.assertEqual(subscription('binance','TESTUSDT'),{'method':'SUBSCRIBE','params':['testusdt@bookTicker'],'id':1})
  self.assertEqual(subscription('bybit','TESTUSDT')['args'],['orderbook.1.TESTUSDT'])
 def test_observations(self):
  with tempfile.TemporaryDirectory() as d:
   l=Ledger(os.path.join(d,'db'));l.observe(S,N,'available');l.observe(S,N+1,'session_busy');l.observed_outcome(S,'attempted')
   self.assertEqual(l.db.execute('SELECT reason FROM observations').fetchall(),[('attempted',)]);l.db.close()
 def test_atomic_outcome_and_metrics(self):
  with tempfile.TemporaryDirectory() as d:
   l=Ledger(os.path.join(d,'db'));p=plan(S,Q,1000,N)
   l.open(S,p,'warm',N)
   self.assertEqual(l.db.execute('SELECT outcome FROM outcomes').fetchone()[0],'entry')
   self.assertTrue(l.close(S,'stop',p['stop'],-2.5,(4.,-30.,1000)))
   self.assertFalse(l.close(S,'target',p['target'],10.))
   self.assertEqual(l.db.execute('SELECT outcome FROM outcomes').fetchone()[0],'stop')
   self.assertEqual(l.db.execute('SELECT route,hold_ms FROM execution_metrics').fetchone(),('warm',1000));l.db.close()
 def test_process_lock(self):
  with tempfile.TemporaryDirectory() as d:
   path=os.path.join(d,'db');fd=process_lock(path)
   try:
    with self.assertRaises(BlockingIOError):process_lock(path)
   finally:os.close(fd)
   os.close(process_lock(path))
 def test_recovery_outcome(self):
  with tempfile.TemporaryDirectory() as d:
   path=os.path.join(d,'db');l=Ledger(path);l.open(S,plan(S,Q,1000,N));l.db.close();l=Ledger(path)
   self.assertEqual(l.db.execute('SELECT outcome FROM outcomes').fetchone()[0],'unresolved_restart');l.db.close()
 def test_latched_stop(self):
  p=plan(S,Q,1000,N)
  thin=(N+1,p['stop'],p['stop']+.01,.00001,100,11)
  self.assertEqual(exit_plan(p,thin,N+1)[0],'unresolved_depth')
  recovered=(N+2,p['entry'],p['entry']+.01,100,100,12)
  self.assertIsNone(exit_plan(p,recovered,N+2))
  self.assertEqual(exit_plan(p,recovered,N+2,'stop')[0],'stop')
 def test_extreme_timestamps(self):
  self.assertFalse(signal_shape(dict(S,decision_at=10**100)))
 def test_adaptive_plan(self):
  v=dict(baselineWindows=9,medianRangePct=.05,p90RangePct=.10,recentRangePct=.40)
  s=dict(S,volatility=v);p=plan(s,Q,1000,N,mode='adaptive')
  self.assertIsNotNone(p);self.assertAlmostEqual(p['stop_distance'],.002)
  self.assertAlmostEqual(exit_plan(p,(N+1,p['stop'],p['stop']+.01,100,100,11),N+1)[2],-2.5)
  self.assertEqual(plan_checked(S,Q,1000,N,mode='adaptive')[1],'volatility_missing')
 def test_bridge_volatility(self):
  v=dict(baselineWindows=9,medianRangePct=.05,p90RangePct=.10,recentRangePct=.40)
  e=dict(exchange='binance',marketType='futures',symbol='TESTUSDT',direction='up',turnoverSource='observed_trades',decisionAt=N,activity=dict(stage='impulse',at=N-100,price=100,shortVolatility=v))
  u=dict(config=dict(enabled=True),history=[e]);self.assertEqual(extract({'x':u})[0]['volatility'],v)
 def test_depth_plan_and_exit(self):
  from depth_book import DepthBook
  book=DepthBook('binance','TESTUSDT')
  q=book.update(dict(e='depthUpdate',s='TESTUSDT',E=N,u=10,b=[['99.99','1'],['99.98','100']],a=[['100.01','1'],['100.02','100']]))
  p=plan(S,q,1000,N,book=book);self.assertIsNotNone(p);self.assertEqual(p['entry_fill']['levels'],2)
  self.assertEqual(exit_plan(p,q,N+1,'stop',book)[0],'stop')
  self.assertLess(exit_plan(p,q,N+1,'stop',book)[2],0)
if __name__=='__main__':unittest.main()


