import unittest
from replay_capture import Capture,decode,replay,MAX_BLOB
from shadow import Shadow
P=dict(entry=100.,qty=2.,sign=1,fill_model='bbo')

def q(price,size=10):return (1,price,price+.001,size,size,1)

class Tests(unittest.TestCase):
    def test_roundtrip_matches_live(self):
        live=Shadow(P);cap=Capture(P);expected={}
        for elapsed,price in ((100,100.1),(1000,100.7),(2000,100.95)):
            cap.add(q(price),elapsed);expected.update(live.update(q(price),elapsed))
        expected.update(live.abort('unresolved_observation_end',2000))
        self.assertEqual(replay(decode(cap.encode(2000,'finished')),Shadow),expected)
    def test_depth_price(self):
        class Book:
            def fill(self,*args):return {'price':100.6}
        cap=Capture(dict(P,fill_model='depth'));cap.add(q(100.7,.1),1000,Book())
        r=replay(decode(cap.encode(1000,'finished')),Shadow)
        self.assertEqual(r['fixed_20_60_10_v1']['exit'],100.6)
    def test_truncated_is_unresolved(self):
        cap=Capture(P,limit=1);cap.add(q(100),100);cap.add(q(101),200)
        r=replay(decode(cap.encode(200,'finished')),Shadow)
        self.assertTrue(all(x['reason']=='unresolved_recording_truncated' for x in r.values()))
    def test_thin_depth_not_fabricated(self):
        cap=Capture(P);cap.add(q(99.79,.1),100);cap.add(q(100),200)
        r=replay(decode(cap.encode(200,'finished')),Shadow)
        self.assertEqual(r['fixed_20_60_10_v1']['reason'],'stop')
    def test_bad_blob(self):
        with self.assertRaises(ValueError):decode(b'x'*(MAX_BLOB+1))
if __name__=='__main__':unittest.main()
