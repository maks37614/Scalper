import sqlite3
import unittest
from risk_budget import daily_budget,minimum_budget,money,DAY_MS

N=1800000000000

class Tests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.execute('CREATE TABLE trades (closed INTEGER,net REAL)')
    def test_fresh(self):
        r=daily_budget(self.db,N)
        self.assertEqual((r['equity'],r['remaining'],r['minimum'],r['blocked']),(1000,500,.25,False))
    def test_dust(self):
        self.db.execute('INSERT INTO trades VALUES (?,?)',(N,-499.998376))
        r=daily_budget(self.db,N)
        self.assertAlmostEqual(r['remaining'],.001624)
        self.assertTrue(r['blocked'])
        self.assertAlmostEqual(r['equity'],500.001624)
    def test_rollover(self):
        self.db.execute('INSERT INTO trades VALUES (?,?)',(N,-10))
        r=daily_budget(self.db,(N//DAY_MS+1)*DAY_MS)
        self.assertEqual(r['day_pnl'],0)
        self.assertAlmostEqual(r['remaining'],495)
        self.assertFalse(r['blocked'])
    def test_prior_loss(self):
        self.db.executemany('INSERT INTO trades VALUES (?,?)',[(N-DAY_MS,-50),(N,-474.99),(None,None)])
        r=daily_budget(self.db,N)
        self.assertAlmostEqual(r['limit'],475)
        self.assertTrue(r['blocked'])
    def test_old_daily_halt_no_longer_blocks(self):
        self.db.execute('INSERT INTO trades VALUES (?,?)',(N,-10))
        r=daily_budget(self.db,N)
        self.assertEqual(r['remaining'],490)
        self.assertFalse(r['blocked'])
        self.assertAlmostEqual(r['minimum'],.2475)
    def test_floor(self):
        self.assertAlmostEqual(minimum_budget(990),.2475)
        self.assertEqual(minimum_budget(1),.01)
    def test_format(self):
        self.assertEqual(money(990.001624),'990.001624')
        self.assertEqual(money(-.000123),'-0.000123')
        self.assertEqual(money(0),'0.000000')
        self.assertIn('e-',money(-1e-12))
        self.assertEqual(money(None),'—')
if __name__=='__main__':unittest.main()
