import unittest
from micro_impulse import MicroTape

N=1800000000000

def sample(sign=1,confirmation=None,active=True):
    t=MicroTape()
    for i in range(4):t.push(N+i*25,100,100,sign)
    for i in range(6):
        r=t.push(N+100+i*15,100+sign*.04*(i+1),500,sign)
        if r is not None:raise AssertionError('premature')
    return t,t.push(N+200,100+sign*.24 if confirmation is None else confirmation,500,sign,active)

class Tests(unittest.TestCase):
    def test_long_short(self):
        for sign in (1,-1):
            _,r=sample(sign)
            self.assertEqual(r['window_ms'],100)
            self.assertGreater(sign*r['movePct'],.12)
            self.assertEqual(r['usd'],3000)
            self.assertEqual(r['events'],6)
    def test_reversal(self):
        self.assertIsNone(sample(1,100)[1])
        self.assertIsNone(sample(-1,100)[1])
    def test_disabled_still_collects(self):
        t,r=sample(active=False)
        self.assertIsNone(r);self.assertEqual(t.rows[-1][0],(N+200)//50)
    def test_gap(self):
        t=MicroTape();t.push(N,100,100,1)
        self.assertIsNone(t.push(N+500,120,9000,1))
    def test_bounded(self):
        t=MicroTape()
        for i in range(1000):t.push(N+i*50,100,1,1,False)
        self.assertLessEqual(len(t.rows),21)
    def test_no_baseline(self):
        t=MicroTape()
        for i in range(10):self.assertIsNone(t.push(N+i*10,100+i,1000,1))
    def test_opposing_delta(self):
        t=MicroTape()
        for i in range(4):t.push(N+i*25,100,100,1)
        for i in range(6):t.push(N+100+i*15,100+.04*(i+1),500,-1)
        self.assertIsNone(t.push(N+200,100.24,500,1))
    def test_longer_windows(self):
        for d in (250,500):
            t=MicroTape()
            for i in range(d//25):t.push(N+i*25,100,50,1,False)
            for i in range(d//10):t.push(N+d+i*10,100+.3*(i+1)/(d//10),200,1,False)
            r=t.push(N+2*d,100.3,1,1)
            self.assertEqual(r['window_ms'],d)
if __name__=='__main__':unittest.main()
