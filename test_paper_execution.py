import unittest
from paper_execution import rules,order_qty,ioc,apply_entry,net_pnl,RuleCache,entry_limit
from depth_book import DepthBook

RULE=dict(step='0.1',minimum='0.1',maximum='10',notional='5')
Q=(1000,99.99,100.01,1.3,2.2,1)
class Tests(unittest.TestCase):
    def test_binance_rules(self):
        row=dict(status='TRADING',contractType='PERPETUAL',quoteAsset='USDT',filters=[
            dict(filterType='LOT_SIZE',stepSize='0.1',minQty='0.1',maxQty='100'),
            dict(filterType='MARKET_LOT_SIZE',stepSize='0.1',minQty='0.1',maxQty='10'),
            dict(filterType='MIN_NOTIONAL',notional='5')])
        self.assertEqual(rules('binance',row),RULE)
        row['filters'].append(dict(filterType='PRICE_FILTER',tickSize='0.0100'))
        self.assertEqual(rules('binance',row),dict(RULE,price_tick='0.0100'))
    def test_bybit_rules(self):
        row=dict(status='Trading',contractType='LinearPerpetual',settleCoin='USDT',lotSizeFilter=dict(qtyStep='0.1',minOrderQty='0.1',maxMktOrderQty='10',minNotionalValue='5'))
        self.assertEqual(rules('bybit',row),RULE)
        row['priceFilter']=dict(tickSize='0.0001')
        self.assertEqual(rules('bybit',row),dict(RULE,price_tick='0.0001'))
    def test_round_and_minimum(self):
        self.assertEqual(order_qty(1.29,RULE,100),1.2)
        self.assertEqual(order_qty(.19,RULE,10),0)
        self.assertEqual(order_qty(100,RULE,100),10)
    def test_partial_and_fee(self):
        fill=ioc(Q,None,False,2.,RULE,.0005,.005)
        self.assertEqual(fill['filled_qty'],1.3);self.assertEqual(fill['remaining_qty'],.7)
        self.assertTrue(fill['partial'])
        p=dict(entry=100.,sign=-1)
        self.assertAlmostEqual(net_pnl(p,fill,.0006),(-1*(fill['price']-100)-.0006*(fill['price']+100))*1.3)
    def test_submission_limit_no_chasing(self):
        for sign in (1,-1):
            limit=entry_limit({'price':100},Q,sign,.0005,.005)
            self.assertIsNotNone(ioc(Q,None,sign==1,1.,RULE,.0005,.005,limit=limit))
            late=(2000,100.19,100.20,10,10,2) if sign==1 else (2000,99.80,99.81,10,10,2)
            self.assertIsNone(ioc(late,None,sign==1,1.,RULE,.0005,.005,limit=limit))
            self.assertIsNotNone(ioc(late,None,sign==1,1.,RULE,.0005,.005))
    def test_submission_limit_partial(self):
        b=DepthBook('binance','TESTUSDT')
        q=b.update(dict(e='depthUpdate',s='TESTUSDT',E=1000,u=1,b=[['99.99','10']],a=[['100.01','0.5'],['100.08','10']]))
        limit=entry_limit({'price':100},q,1,.0005,.005)
        r=ioc(q,b,True,1.,RULE,.0005,.005,limit=limit)
        self.assertEqual(r['filled_qty'],.5);self.assertTrue(r['partial'])
        self.assertLessEqual(r['price'],100.1)
    def test_depth_tolerance(self):
        b=DepthBook('binance','TESTUSDT')
        q=b.update(dict(e='depthUpdate',s='TESTUSDT',E=1000,u=1,b=[['99.99','1.3'],['99','100']],a=[['100.01','2']]))
        r=ioc(q,b,False,2.,RULE,.0005,.005)
        self.assertEqual(r['filled_qty'],1.3)
        self.assertEqual(r['levels'],1)
    def test_arrival_risk_overrun_not_discarded(self):
        plan=dict(sign=-1,entry=100,stop=101,target=99,planned_risk=2.5,strategy='reverse_market_adaptive',original_plan={'entry':100})
        fill=dict(price=99.5,filled_qty=2.,partial=False)
        p=apply_entry(plan,fill,.0006,.0005,2.5,1000)
        self.assertEqual(p['qty'],2.);self.assertTrue(p['risk_overrun'])
        self.assertEqual(p['strategy'],'reverse_exec_adaptive')
    def test_fixed_levels_rebased_on_arrival(self):
        for sign in (1,-1):
            plan=dict(sign=sign,entry=100,stop=100*(1-sign*.003),target=100*(1+sign*.003),planned_risk=2.5,strategy='reverse_market_30_30_adaptive',original_plan={'entry':100},reverse_fixed_levels=True)
            fill=dict(price=101.,filled_qty=2.,partial=False)
            p=apply_entry(plan,fill,.0006,.0005,2.5,1000)
            self.assertAlmostEqual(p['stop'],101*(1-sign*.003))
            self.assertAlmostEqual(p['target'],101*(1+sign*.003))
            self.assertAlmostEqual(p['stop_distance'],.003)
            self.assertEqual(p['strategy'],'reverse_exec_30_30_adaptive')
            self.assertAlmostEqual(p['arrival_stop_risk'],2*(sign*(101-p['stop']*(1-sign*.0005))+.0006*(101+p['stop']*(1-sign*.0005))))
    def test_net_levels_rebased_on_arrival(self):
        from reverse_trade import net_return
        for sign in (1,-1):
            plan=dict(sign=sign,entry=100,stop=99,target=101,planned_risk=2.5,strategy='reverse_market_net30_30_adaptive',original_plan={'entry':100},reverse_net_levels=True)
            fill=dict(price=101.,filled_qty=2.,partial=False)
            p=apply_entry(plan,fill,.0006,.0005,2.5,1000)
            self.assertAlmostEqual(net_return(p,p['stop']*(1-sign*.0005),.0006),-.003)
            self.assertAlmostEqual(net_return(p,p['target']*(1-sign*.0005),.0006),.003)
            self.assertAlmostEqual(p['arrival_stop_risk'],101*2*.003)
            self.assertEqual(p['strategy'],'reverse_exec_net30_30_adaptive')
    def test_forward_quality_rebases_executed_entry(self):
        for sign in (1,-1):
            p=dict(sign=sign,entry=100.,stop=100*(1-sign*.003),target=100*(1+sign*.009),planned_risk=2.5,strategy='quality_exec_adaptive',quality_version=1,base_strategy='adaptive')
            r=apply_entry(p,dict(price=101.,filled_qty=2.,partial=False),.0006,.0005,2.5,1000)
            self.assertAlmostEqual(r['stop'],101*(1-sign*.003))
            self.assertAlmostEqual(r['target'],101*(1+sign*.009))
            self.assertEqual(r['sign'],sign);self.assertEqual(r['strategy'],'quality_exec_adaptive')
            self.assertAlmostEqual(r['entry_delta_bps'],sign*100)
    def test_missing_rules(self):
        self.assertIsNone(RuleCache().get('binance','TESTUSDT'))
if __name__=='__main__':unittest.main()
