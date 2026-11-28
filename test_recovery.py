import sqlite3
import unittest
from recovery import init,state,acknowledge,DAY

N=1800000000000

class Tests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.db.execute('CREATE TABLE trades(id TEXT PRIMARY KEY,closed INTEGER,reason TEXT,exit REAL,net REAL)')
        self.db.execute("INSERT INTO trades VALUES ('x',?,'unresolved_stream',NULL,NULL)",(N-1,))
        self.db.commit()
    def tearDown(self):self.db.close()
    def test_legacy(self):
        self.assertEqual(state(self.db,N)['pending'],1)
    def test_ack_preserves_unknown(self):
        r=acknowledge(self.db,'x','reviewed interruption',N)
        self.assertEqual(r['pending'],0)
        self.assertEqual(r['acknowledged'],1)
        self.assertEqual(r['blocked_until'],(N//DAY+1)*DAY)
        self.assertEqual(self.db.execute('SELECT reason,exit,net FROM trades').fetchone(),('unresolved_stream',None,None))
        self.assertIsNone(state(self.db,r['blocked_until'])['blocked_until'])
    def test_duplicate(self):
        acknowledge(self.db,'x','reviewed interruption',N)
        with self.assertRaises(ValueError):acknowledge(self.db,'x','duplicate review',N)
        self.assertEqual(self.db.execute('SELECT count(*) FROM recovery_ack').fetchone()[0],1)
    def test_active_rejected(self):
        with self.db:self.db.execute("INSERT INTO trades VALUES ('y',NULL,NULL,NULL,NULL)")
        with self.assertRaises(ValueError):acknowledge(self.db,'x','reviewed interruption',N)
        self.assertEqual(state(self.db,N)['pending'],1)
    def test_resolved_rejected(self):
        with self.db:self.db.execute("UPDATE trades SET reason='stop',exit=1,net=-1")
        with self.assertRaises(ValueError):acknowledge(self.db,'x','reviewed interruption',N)
    def test_multiple_pending(self):
        with self.db:self.db.execute("INSERT INTO trades VALUES ('y',?,'unresolved_restart',NULL,NULL)",(N-1,))
        self.assertEqual(acknowledge(self.db,'x','reviewed interruption',N)['pending'],1)
    def test_clock_and_note(self):
        with self.assertRaises(ValueError):acknowledge(self.db,'x','reviewed interruption',N-2)
        with self.assertRaises(ValueError):acknowledge(self.db,'x','',N)
        self.assertEqual(state(self.db,N)['pending'],1)
if __name__=='__main__':unittest.main()
