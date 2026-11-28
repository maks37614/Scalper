import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from polling import SnapshotCache,IdleGate


class Ledger:
    def __init__(self):
        self.calls=0
        self.reason=None
    def block_reason(self,now):
        self.calls+=1
        return self.reason


class Tests(unittest.TestCase):
    def test_same_file_decoded_once(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'s.json';path.write_text('{"bridge_at":1}')
            c=SnapshotCache()
            with patch('polling.json.loads',wraps=json.loads) as loads:
                for _ in range(20):self.assertEqual(c.read(path),{'bridge_at':1})
                self.assertEqual(loads.call_count,1)
    def test_atomic_replace(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'s.json';path.write_text('{"bridge_at":1}')
            c=SnapshotCache();c.read(path)
            other=Path(d)/'new';other.write_text('{"bridge_at":2}');os.replace(other,path)
            self.assertEqual(c.read(path),{'bridge_at':2})
    def test_error_invalidates_cache(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'s.json';path.write_text('{}');c=SnapshotCache();c.read(path)
            path.write_text('invalid')
            with self.assertRaises(ValueError):c.read(path)
            self.assertIsNone(c.signature)
            path.unlink()
            with self.assertRaises(OSError):c.read(path)
    def test_size(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'s.json';path.write_bytes(b' '*65537)
            with self.assertRaises(ValueError):SnapshotCache().read(path)
    def test_idle_gate(self):
        gate=IdleGate();ledger=Ledger()
        for i in range(10):self.assertIsNone(gate.get(ledger,1000+i*100,i/10,False,False))
        self.assertEqual(ledger.calls,1)
        gate.get(ledger,2000,1,False,False)
        self.assertEqual(ledger.calls,2)
    def test_signal_never_uses_cached_gate(self):
        gate=IdleGate();ledger=Ledger()
        gate.get(ledger,1000,0,False,False)
        ledger.reason='unresolved_halt'
        self.assertEqual(gate.get(ledger,1100,.1,True,False),'unresolved_halt')
        ledger.reason=None
        self.assertEqual(gate.get(ledger,1200,.2,True,False),None)
        self.assertEqual(ledger.calls,3)
    def test_session_transition_invalidates(self):
        gate=IdleGate();ledger=Ledger();gate.get(ledger,1000,0,False,False)
        self.assertEqual(gate.get(ledger,1100,.1,False,True),'session_busy')
        ledger.reason='cooldown'
        self.assertEqual(gate.get(ledger,1200,.2,False,False),'cooldown')
        self.assertEqual(ledger.calls,2)
if __name__=='__main__':unittest.main()
