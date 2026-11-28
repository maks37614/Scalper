import unittest
from cost_model import required_moves,net_band,TARGETS

class Tests(unittest.TestCase):
    def test_targets_both_directions(self):
        for sign,px in ((1,99.9),(-1,100.1)):
            moves=required_moves(sign,100,px,.0006)
            for target in TARGETS:
                fill=px*(1+sign*moves[str(target)]/10000)
                net=(sign*(fill-100)-.0006*(fill+100))/100*10000
                self.assertAlmostEqual(net,target,places=8)
    def test_depth_increases_cost(self):
        for sign in (1,-1):
            top=required_moves(sign,100,100-sign*.02,.0006)
            deep=required_moves(sign,100,100-sign*.15,.0006)
            self.assertGreater(deep['0'],top['0'])
    def test_already_profitable(self):
        self.assertEqual(required_moves(1,100,101,.0006)['0'],0)
        self.assertEqual(required_moves(-1,100,99,.0006)['0'],0)
    def test_no_cost(self):
        self.assertAlmostEqual(required_moves(1,100,100,0)['25'],25)
    def test_bad_input(self):
        for a in ((0,100,100,0),(1,0,100,0),(1,100,float('nan'),0),(1,100,100,.01)):
            self.assertIsNone(required_moves(*a))
    def test_bands(self):
        self.assertEqual([net_band(x) for x in (None,-1,0,10,25,50,100)],['missing','negative','0_10','10_25','25_50','50_100','100_plus'])
if __name__=='__main__':unittest.main()
