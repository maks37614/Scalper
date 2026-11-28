import json
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from health import inspect

N=1800000000000
class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.db=Path(self.tmp.name)/'data.db'
        self.sig=Path(self.tmp.name)/'signals.json'
        with sqlite3.connect(self.db) as c:
            c.execute('CREATE TABLE diagnostics(key TEXT PRIMARY KEY,value TEXT)')
            c.execute('CREATE TABLE trades(closed INTEGER,reason TEXT,net REAL)')
            c.execute('INSERT INTO diagnostics VALUES (?,?)',('runtime',json.dumps(dict(at=N-100,can_trade=True,quote_ready=dict(binance=True)))))
        self.sig.write_text(json.dumps(dict(bridge_at=N-50,bridge_status='ok',signals=[],source=dict(kind='independent_market_v1',binance_catalog=1,binance_subscribed=1))))
    def tearDown(self):self.tmp.cleanup()
    def test_healthy_without_signals(self):
        r=inspect(self.db,self.sig,N,True)
        self.assertTrue(r['healthy']);self.assertTrue(r['entry_ready'])
        self.assertTrue(r['checks']['ledger']['integrity_ok'])
    def test_concurrent_heartbeat_after_inspection_start(self):
        with sqlite3.connect(self.db) as c:
            c.execute("UPDATE diagnostics SET value=? WHERE key='runtime'",(json.dumps(dict(at=N+10,can_trade=True,quote_ready=dict(binance=True))),))
        # The writer can commit after inspection starts but before the DB read.
        with patch('health.time.time',side_effect=[N/1000,(N+5)/1000,(N+20)/1000]):
            r=inspect(self.db,self.sig)
        self.assertTrue(r['healthy'])
        self.assertTrue(r['entry_ready'])
        self.assertEqual(r['checks']['trader']['heartbeat_age_ms'],10)
    def test_future_heartbeat_is_not_accepted(self):
        with sqlite3.connect(self.db) as c:
            c.execute("UPDATE diagnostics SET value=? WHERE key='runtime'",(json.dumps(dict(at=N+100,can_trade=True)),))
        r=inspect(self.db,self.sig,N)
        self.assertFalse(r['healthy'])
        self.assertEqual(r['checks']['trader']['clock_ahead_ms'],100)
    def test_concurrent_bridge_after_inspection_start(self):
        self.sig.write_text(json.dumps(dict(bridge_at=N+10,bridge_status='ok',signals=[],source=dict(kind='independent_market_v1',binance_catalog=1,binance_subscribed=1))))
        with patch('health.time.time',side_effect=[N/1000,(N+20)/1000,(N+30)/1000]):
            r=inspect(self.db,self.sig)
        self.assertTrue(r['healthy'])
        self.assertEqual(r['checks']['bridge']['age_ms'],10)
    def test_stale(self):
        self.assertFalse(inspect(self.db,self.sig,N+7000)['healthy'])
    def test_unresolved_read_only(self):
        with sqlite3.connect(self.db) as c:c.execute("INSERT INTO trades VALUES (1,'unresolved_restart',NULL)")
        before=self.db.read_bytes()
        r=inspect(self.db,self.sig,N)
        self.assertTrue(r['healthy']);self.assertFalse(r['entry_ready'])
        self.assertEqual(self.db.read_bytes(),before)
    def test_missing(self):
        self.sig.unlink();self.assertFalse(inspect(self.db,self.sig,N)['healthy'])
    def test_old_bridge_refused(self):
        self.sig.write_text(json.dumps(dict(bridge_at=N-50,bridge_status='ok',signals=[])))
        self.assertFalse(inspect(self.db,self.sig,N)['healthy'])
    def test_future(self):
        self.sig.write_text(json.dumps(dict(bridge_at=N+1,bridge_status='ok',signals=[])))
        self.assertFalse(inspect(self.db,self.sig,N)['healthy'])
if __name__=='__main__':unittest.main()
