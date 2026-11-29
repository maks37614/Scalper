import unittest
from entry_path import wall_passage,visible_path


def pair(sign,cross=True):
    mid=100.
    old_side=tuple((mid+sign*d/100,1000 if d==2 else 10) for d in (1,2,3,4,5))
    support=((mid-sign*.01,10),)
    old=(1000,10,mid,old_side if sign==1 else support,support if sign==1 else old_side)
    new_mid=mid+sign*(.04 if cross else .02)
    side=((new_mid+sign*.01,10),)
    other=((new_mid-sign*.01,10),)
    new=(1100,11,new_mid,side if sign==1 else other,other if sign==1 else side)
    return old,new,mid+sign*.02


class Tests(unittest.TestCase):
    def test_cross_both_directions(self):
        for sign in (-1,1):
            a,b,p=pair(sign)
            r=wall_passage(a,b,sign,{p:60000})
            self.assertEqual(r['label'],'crossed_with_trade_evidence')
            self.assertEqual(r['wall']['price'],p)
            self.assertEqual(r['matched_levels'],1)
    def test_wrong_price_and_small_flow(self):
        a,b,p=pair(1)
        for trades in ({p+.01:100000},{p:1000},{}):
            self.assertEqual(wall_passage(a,b,1,trades)['label'],'crossed_without_sufficient_trade_evidence')
    def test_missing_is_not_crossing(self):
        for sign in (-1,1):
            a,b,p=pair(sign,False)
            self.assertEqual(wall_passage(a,b,sign,{p:100000})['label'],'no_crossed_wall')
    def test_vacuum_needs_two_sided_coverage(self):
        a=[(1,1000),(26,1000),(51,1000)]
        b=[(1,10000),(26,10000),(51,10000)]
        r=visible_path(a,b,20000)
        self.assertEqual(r['25']['label'],'low_visible_resistance')
        self.assertEqual(r['50']['label'],'low_visible_resistance')
        self.assertEqual(visible_path(a,b[:1],20000)['25']['label'],'limited_coverage')
        self.assertEqual(visible_path(a[:2],b,20000)['50']['label'],'limited_coverage')
        self.assertEqual(visible_path(a,b,0)['25']['label'],'flow_unavailable')
    def test_visible_resistance_not_low(self):
        a=[(1,20000),(51,1000)];b=[(1,20000),(51,1000)]
        self.assertEqual(visible_path(a,b,10000)['25']['label'],'not_low_resistance')

if __name__=='__main__':unittest.main()
