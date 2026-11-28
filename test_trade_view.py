import unittest
from trade_view import samples,net_series,exit_quality,chart,link,ID

D=dict(position=dict(entry=100,qty=2,sign=1),fee=.0006,frames=[[100,1,100,101,1,1,1,100],[200,2,101,102,1,1,2,None],[300,3,102,103,1,1,3,102],[400,4,109,110,1,1,4,109]])
class Tests(unittest.TestCase):
    def test_post_exit_excluded(self):
        points=net_series(D,300)
        self.assertEqual(len(points),3);self.assertIsNone(points[1][1]);self.assertAlmostEqual(points[2][1],3.7576)
    def test_short(self):
        points=net_series(dict(D,position=dict(entry=103,qty=2,sign=-1)),100)
        self.assertAlmostEqual(points[0][1],5.7564)
    def test_unknown_hold(self):self.assertEqual(net_series(D,None),[])
    def test_quality(self):
        self.assertEqual(exit_quality(4,1),(3,25));self.assertEqual(exit_quality(4,-1),(5,None));self.assertEqual(exit_quality(None,1),(None,None))
    def test_invalid_order(self):
        with self.assertRaises(ValueError):samples(dict(D,frames=D['frames'][::-1]))
    def test_chart_gap_and_escape(self):
        svg=chart([('<x>',[(0,1),(100,2),(200,None),(300,3)],'#fff')],hold=100)
        self.assertIn('&lt;x&gt;',svg);self.assertIn('M52.00',svg);self.assertEqual(svg.count('<circle'),3);self.assertIn('<rect',svg)
    def test_id(self):
        s='binance:XUSDT:up:1800000000000';self.assertTrue(ID.fullmatch(s));self.assertIn('%3A',link(s));self.assertFalse(ID.fullmatch('x/../'))
if __name__=='__main__':unittest.main()
