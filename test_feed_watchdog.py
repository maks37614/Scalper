import unittest
from feed_watchdog import FeedWatchdog

class Tests(unittest.TestCase):
    def test_sustained_stale_burst(self):
        w=FeedWatchdog(0)
        for i in range(32):w.observe(1700,i/16)
        self.assertIsNone(w.reason(1.99))
        self.assertEqual(w.reason(2),'stale_burst')
    def test_transient_recovery(self):
        w=FeedWatchdog(0)
        for i in range(100):w.observe(1800,i/100)
        self.assertIsNone(w.reason(1))
        w.observe(1500,1.1)
        self.assertIsNone(w.reason(3))
        self.assertEqual(w.snapshot(1.2)['stale_streak'],0)
    def test_no_fresh_even_with_control_frames(self):
        w=FeedWatchdog(10)
        self.assertIsNone(w.reason(21.999))
        self.assertEqual(w.reason(22),'no_fresh_trade')
        w.observe(100,23)
        self.assertIsNone(w.reason(34))
        self.assertEqual(w.reason(35),'no_fresh_trade')
    def test_future_is_separate(self):
        w=FeedWatchdog(0)
        for i in range(64):w.observe(-10,i/10)
        self.assertIsNone(w.reason(7))
        self.assertEqual(w.snapshot(7)['future'],64)
        self.assertEqual(w.reason(12),'no_fresh_trade')
    def test_stable_only_after_fresh_traffic(self):
        w=FeedWatchdog(0)
        self.assertFalse(w.stable(30))
        w.observe(100,29)
        self.assertFalse(w.stable(29))
        self.assertTrue(w.stable(30))
        w.observe(2000,30.1)
        self.assertFalse(w.stable(30.1))
    def test_mixed_late_with_fresh_events(self):
        w=FeedWatchdog(0)
        for sec in range(3):
            for i in range(30):w.observe(1800 if i%5 else 200,sec+i/30)
        self.assertIsNone(w.reason(2.99))
        self.assertEqual(w.reason(3),'mixed_stale')
        self.assertEqual(w.snapshot(3)['recent_late_pct'],80)
        self.assertEqual(w.snapshot(3)['recent_received'],90)
    def test_mixed_requires_contiguous_and_sufficient_traffic(self):
        for seconds,count in (([0,1,3],30),([0,1,2],20)):
            w=FeedWatchdog(0)
            for sec in seconds:
                for i in range(count):w.observe(1800 if i%5 else 200,sec+i/count)
            self.assertIsNone(w.reason(seconds[-1]+1))
    def test_mixed_future_and_recovery(self):
        for future in (False,True):
            w=FeedWatchdog(0)
            for sec in range(3):
                for i in range(30):w.observe(-1 if future and i==1 else 1800 if i%5 else 200,sec+i/30)
            self.assertEqual(w.reason(3),None if future else 'mixed_stale')
            for i in range(30):w.observe(200,3+i/30)
            self.assertIsNone(w.reason(4))
    def test_independent_connections(self):
        a,b=FeedWatchdog(0),FeedWatchdog(0)
        for i in range(33):a.observe(2000,i/16)
        b.observe(200,2)
        self.assertEqual(a.reason(2),'stale_burst')
        self.assertIsNone(b.reason(2))

if __name__=='__main__':unittest.main()
