import unittest
from shadow import Shadow,VARIANTS

def position(sign=1):return dict(entry=100.,qty=2.,sign=sign)
def quote(p,size=10):return (1,p,p+.001,size,size,1)

class Tests(unittest.TestCase):
    def test_matched_targets(self):
        a=Shadow(position());r=dict(a.update(quote(100.7),1000))
        self.assertEqual(r['fixed_20_60_10_v1']['reason'],'target')
        self.assertEqual(r['fixed_30_50_5_v1']['reason'],'target')
        self.assertNotIn('fixed_30_90_15_v1',r)
        self.assertTrue(a.pending())
    def test_short(self):
        a=Shadow(position(-1));r=dict(a.update(quote(99.2),1000))
        self.assertGreater(r['fixed_20_60_10_v1']['net'],0)
    def test_stop_latched(self):
        a=Shadow(position());self.assertEqual(a.update(quote(99.79,.1),100),[])
        r=dict(a.update(quote(100),200))
        self.assertEqual(r['fixed_20_60_10_v1']['reason'],'stop')
        self.assertLess(r['fixed_20_60_10_v1']['net'],0)
    def test_depth_deadline(self):
        a=Shadow(position());a.update(quote(99.79,.1),100)
        r=dict(a.update(quote(100),850))
        self.assertIsNone(r['fixed_20_60_10_v1']['net'])
    def test_timeout_and_abort(self):
        a=Shadow(position());r=dict(a.update(quote(100),5000))
        self.assertEqual(r['fixed_30_50_5_v1']['reason'],'timeout')
        self.assertEqual(len(a.abort('unresolved_stream',6000)),3);self.assertFalse(a.pending())
        self.assertEqual(a.abort('unresolved_stream',7000),[])
    def test_depth_fill(self):
        class Book:
            def fill(self,buy,qty,slip):return dict(price=100.6)
        a=Shadow(position());r=dict(a.update(quote(100.7,.1),1000,Book()))
        self.assertEqual(r['fixed_20_60_10_v1']['exit'],100.6)
if __name__=='__main__':unittest.main()
