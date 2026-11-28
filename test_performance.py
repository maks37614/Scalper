import json
import sqlite3
import unittest
from performance import performance,read_performance,chart_svg


def row(net,reason='stop',exit=99):
    return dict(net=net,reason=reason,exit=exit,position=json.dumps(dict(sign=1,entry=100,qty=1)))


class Tests(unittest.TestCase):
    def test_drawdown(self):
        p=performance([row(100),row(-50),row(20),row(-80)])
        self.assertAlmostEqual(p['max_dd_usd'],110)
        self.assertAlmostEqual(p['max_dd_pct'],10)
        self.assertEqual(p['balance'],990)
    def test_expectancy(self):
        p=performance([row(6),row(-2),row(0),row(None)])
        self.assertAlmostEqual(p['expectancy'],4/3)
        self.assertEqual(p['profit_factor'],3)
        self.assertEqual(p['flat'],1)
    def test_empty(self):
        p=performance([row(None)])
        self.assertIsNone(p['expectancy']);self.assertIsNone(p['max_dd_pct'])
        self.assertEqual(p['balance'],1000)
    def test_cost_loss(self):
        p=performance([row(-.1,'timeout',100.01),row(-2,'stop',98)])
        self.assertEqual(p['cost_losses'],1)
        self.assertEqual(p['loss_reasons']['stop']['count'],1)
    def test_bounded_chart(self):
        p=performance([row(1)]*300,chart_limit=20)
        self.assertEqual(len(p['curve']),21);self.assertEqual(p['curve'][0],(280,1280))
        self.assertIn('<polyline',chart_svg(p['curve']))
    def test_sqlite_order(self):
        c=sqlite3.connect(':memory:');c.row_factory=sqlite3.Row
        c.execute('CREATE TABLE trades(id TEXT, closed INTEGER, net REAL, reason TEXT, position TEXT, exit REAL)')
        c.executemany('INSERT INTO trades VALUES (?,?,?,?,?,?)', [('b',2,-20,'stop','{}',99),('a',1,100,'target','{}',101),('c',None,None,None,'{}',None)])
        p=read_performance(c);self.assertEqual(p['resolved'],2);self.assertAlmostEqual(p['max_dd_pct'],20/1100*100)
        c.close()
if __name__=='__main__':unittest.main()
