import unittest
from adaptive_stop import local_pivot,structural_distance
from depth_book import DepthBook

N=1800000000000
def scenario(sign,pivot_distance=.002):
    price=100.
    p=price*(1-sign*pivot_distance)
    s=dict(exchange='binance',symbol='TESTUSDT',direction='up' if sign==1 else 'down',
           signal_at=N-50,decision_at=N,price=price,quality={'accepted':True},
           volatility=dict(baselineWindows=9,medianRangePct=.04,p90RangePct=.08,recentRangePct=.1),
           stop_pivot=dict(version=1,kind='confirmed_1s_pivot',at=N-1000,price=p))
    b=DepthBook('binance','TESTUSDT')
    support=[[str(price*(1-sign*d)),str(1000 if d==pivot_distance else 10)] for d in (.0001,.001,pivot_distance,.003,.005)]
    opposing=[[str(price*(1+sign*.0001)),'100']]
    q=b.update(dict(e='depthUpdate',s='TESTUSDT',E=N,u=1,b=support if sign==1 else opposing,a=opposing if sign==1 else support))
    return s,b,q

class Tests(unittest.TestCase):
    def test_pivot_both_sides(self):
        end=N//1000
        for sign in (-1,1):
            rows=[]
            for i in range(3):
                low=99.8 if i==1 and sign==1 else 99.9
                high=100.2 if i==1 and sign==-1 else 100.1
                rows.append([end-3+i,100,100,low,high,500,500,5,(end-3+i)*1000+900])
            self.assertEqual(local_pivot(rows,N,sign)['price'],99.8 if sign==1 else 100.2)
            self.assertIsNone(local_pivot(rows[1:],N,sign))
    def test_structure_and_risk_bound_both_sides(self):
        for sign in (-1,1):
            s,b,q=scenario(sign)
            d,e=structural_distance(s,q,b,sign,.0015,.0002)
            self.assertEqual(e['label'],'pivot_with_visible_support')
            self.assertGreater(d,.0015);self.assertLessEqual(d,.005)
            for fill in (99.9,100.1):
                stop=fill*(1-sign*d)
                self.assertLessEqual(sign*(stop-e['anchor']*(1-sign*.0003)),1e-10)
    def test_cap_and_missing(self):
        for sign in (-1,1):
            s,b,q=scenario(sign)
            s['stop_pivot']['price']=100*(1-sign*.0045)
            self.assertIsNone(structural_distance(s,q,b,sign,.0015,.0002)[0])
            s['stop_pivot']['at']=N-4000
            self.assertEqual(structural_distance(s,q,b,sign,.0015,.0002)[0],.0015)
            self.assertEqual(structural_distance(s,q,None,sign,.0015,.0002)[0],.0015)
    def test_never_tighten(self):
        s,b,q=scenario(1)
        self.assertEqual(structural_distance(s,q,b,1,.0048,.0002)[0],.0048)
    def test_plan_budget_and_arrival(self):
        from trader import plan_checked
        from paper_execution import apply_entry
        for sign in (-1,1):
            s,b,q=scenario(sign)
            p,reason=plan_checked(s,q,1000,N,mode='adaptive',book=b)
            self.assertIsNone(reason)
            self.assertEqual(p['stop_source'],'structural_pivot')
            p.update(quality_version=1,planned_risk=2.5)
            for price in (99.9,100.1):
                a=apply_entry(p,dict(price=price,filled_qty=p['qty']),.0006,.0005,2.5,1000)
                self.assertFalse(a['risk_overrun'])
                self.assertLessEqual(sign*(a['stop']-p['stop_context']['anchor']*(1-sign*.0003)),1e-10)

if __name__=='__main__':unittest.main()
