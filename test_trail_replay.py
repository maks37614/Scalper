import unittest
from trail_replay import evaluate,summarize,timeout_followthrough,summarize_timeout

P=dict(entry=100.,qty=10.,sign=1,stop=99.7,target=100.9)
def data(points,p=P,fee=0):
    return dict(position={k:p[k] for k in ('entry','qty','sign')},fee=fee,frames=[[t,1,b,a,100,100,i+1,f] for i,(t,b,a,f) in enumerate(points)],truncated=False)
def points(*rows):return [(t,price,price+.01,price) for t,price in rows]
class Tests(unittest.TestCase):
    def test_trailing_vs_control(self):
        r=evaluate(data(points((100,100.4),(200,100.2),(300,99.7))),P)
        self.assertEqual(r['net_trail_20_15_v1']['reason'],'net_trailing_stop')
        self.assertAlmostEqual(r['net_trail_20_15_v1']['net'],2)
        self.assertEqual(r['fixed_control_v1']['reason'],'stop')
    def test_short(self):
        p=dict(P,sign=-1,stop=100.3,target=99.1)
        r=evaluate(data([(100,99.59,99.6,99.6),(200,99.79,99.8,99.8)],p),p)
        self.assertAlmostEqual(r['net_trail_20_15_v1']['net'],2)
    def test_fees_prevent_activation(self):
        r=evaluate(data(points((100,100.3),(200,100.1)),fee=.0006),P)
        self.assertIsNone(r['net_trail_20_15_v1']['net'])
    def test_latched_depth(self):
        d=data([(100,99.6,99.61,None),(200,100,100.01,100)])
        self.assertEqual(evaluate(d,P)['fixed_control_v1']['reason'],'stop')
        d=data([(100,99.6,99.61,None),(850,100,100.01,100)])
        self.assertEqual(evaluate(d,P)['fixed_control_v1']['reason'],'unresolved_depth')
    def test_timeout(self):
        r=evaluate(data(points((15000,100.1))),P)
        self.assertTrue(all(v['reason']=='timeout' for v in r.values()))
    def test_no_future_invention(self):
        d=data(points((100,100.1)));d['truncated']=True
        self.assertTrue(all(v['net'] is None and v['reason']=='unresolved_recording_truncated' for v in evaluate(d,P).values()))
    def test_target_priority(self):
        r=evaluate(data(points((100,101))),P)
        self.assertTrue(all(v['reason']=='target' for v in r.values()))
    def test_invalid(self):
        with self.assertRaises(ValueError):evaluate(data(points((200,100),(100,100))),P)
        with self.assertRaises(ValueError):evaluate(data([]),dict(P,qty=20))
    def test_matched_only(self):
        full=evaluate(data(points((100,100.4),(200,100.2),(300,99.7))),P)
        partial=evaluate(data(points((100,100.4),(200,100.2))),P)
        r=summarize([full,partial]);self.assertEqual((r['recordings'],r['paired']),(2,1))
        self.assertEqual(r['variants']['net_trail_20_15_v1']['resolved'],2)
        self.assertAlmostEqual(r['variants']['net_trail_20_15_v1']['delta_vs_control'],5)
    def test_timeout_followthrough_first_sample_and_costs(self):
        d=data([(15000,100,100.01,100),(19999,100.2,100.21,100.2),(20010,100.3,100.31,100.29),(20020,101,101.01,101),(25010,99.9,99.91,99.89)],fee=.0006)
        o=timeout_followthrough(d,P,15100,-2)
        self.assertEqual(o['20000']['sample_ms'],20010)
        self.assertAlmostEqual(o['20000']['mark_bps'],30)
        self.assertAlmostEqual(o['20000']['instantaneous_net'],(100.29-100-.0006*200.29)*10)
        self.assertAlmostEqual(o['20000']['delta_vs_closed_net'],o['20000']['instantaneous_net']+2)
        self.assertLess(o['25000']['instantaneous_net'],0)
    def test_timeout_short_and_missing_depth(self):
        p=dict(P,sign=-1,stop=100.3,target=99.1)
        d=data([(20000,99.69,99.7,None),(20001,99.59,99.6,99.6),(25501,99.49,99.5,99.5)],p)
        o=timeout_followthrough(d,p,15100,0)
        self.assertAlmostEqual(o['20000']['mark_bps'],30)
        self.assertIsNone(o['20000']['instantaneous_net'])
        self.assertIsNone(o['25000'])
        s=summarize_timeout([o,{}])['20000']
        self.assertEqual((s['total'],s['observed_quotes'],s['full_size_samples'],s['missing_depth'],s['missing_quotes']),(2,1,0,1,1))
        self.assertIsNone(s['mean_delta_vs_closed_net'])
    def test_timeout_does_not_invent_future(self):
        d=data(points((15000,100),(19000,101)))
        self.assertTrue(all(v is None for v in timeout_followthrough(d,P,15000,0).values()))
        d=data(points((20000,101),(25000,101)))
        self.assertIsNone(timeout_followthrough(d,P,20000,0)['20000'])
        with self.assertRaises(ValueError):timeout_followthrough(d,dict(P,qty=20),15000,0)
        with self.assertRaises(ValueError):timeout_followthrough(data(points((25000,100),(20000,100))),P,15000,0)
    def test_timeout_report_preserves_missing_recordings(self):
        import json,sqlite3,zlib
        from trail_report import report_timeouts
        with sqlite3.connect(':memory:') as db:
            db.executescript("""CREATE TABLE trades(id TEXT,position TEXT,reason TEXT,closed INT,net REAL);
                CREATE TABLE replay_records(id TEXT,payload BLOB);
                CREATE TABLE execution_metrics(id TEXT,hold_ms INT);""")
            p=dict(P,strategy='quality_exec_structural_adaptive',fill_model='depth',entry_model='delayed_ioc_depth')
            for i,reason in [('a','timeout'),('b','timeout'),('c','stop')]:
                db.execute('INSERT INTO trades VALUES (?,?,?,?,?)',(i,json.dumps(p),reason,100,0))
            d=data(points((20000,100.2),(25000,100.3)),p);d['version']=1
            db.execute('INSERT INTO replay_records VALUES (?,?)',('a',zlib.compress(json.dumps(d).encode())))
            db.execute('INSERT INTO execution_metrics VALUES (?,?)',('a',15100))
            r=report_timeouts(db,200)
            self.assertEqual((r['scanned'],r['missing_recordings'],r['invalid']),(2,1,0))
            h=r['groups'][0]['horizons']['25000']
            self.assertEqual((h['total'],h['full_size_samples'],h['missing_quotes']),(2,1,1))
if __name__=='__main__':unittest.main()
