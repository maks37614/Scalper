import json
import sqlite3
import unittest
from contextlib import closing
from rejection_audit import RejectionAudit,HORIZONS
from candidate_report import summarize

N=1800000000000
def row(identity):
    return dict(event='candidate_move_audit',signal_id=identity,status='complete',mfe_bps=30,mae_bps=-5,
                points={str(h):dict(move_bps=h/1000) for h in HORIZONS})
class Tests(unittest.TestCase):
    def test_join_and_dedup(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript("CREATE TABLE trades(id TEXT); CREATE TABLE outcomes(id TEXT,outcome TEXT); CREATE TABLE observations(id TEXT,reason TEXT); INSERT INTO trades VALUES ('a'); INSERT INTO outcomes VALUES ('a','stop'),('b','signal_withdrawn'); INSERT INTO observations VALUES ('c','session_busy');")
            rows=[row(x) for x in 'abcd']
            rows.append(row('b'));rows.append(dict(row('e'),status='trade_gap'))
            out=summarize(map(json.dumps,rows),db)
            self.assertEqual(out['sampled'],5);self.assertEqual(out['duplicates'],1)
            self.assertEqual(out['groups']['entered']['complete'],1)
            self.assertEqual(out['groups']['signal_withdrawn']['moves']['30000']['median_bps'],30)
            self.assertEqual(out['groups']['observation:session_busy']['complete'],1)
            self.assertEqual(out['groups']['not_observed_or_retained']['incomplete'],1)
    def test_forward_candidate_identity_and_gap(self):
        for sign in (-1,1):
            logs=[];a=RejectionAudit(logs.append);k=('binance','XUSDT')
            a.start(k,'scanner_accepted',sign,N,100,N,1,signal_id='id')
            for i in range(1,31):a.update(k,N+i*1000,100+sign*i*.01,i+1,N+i*1000)
            self.assertEqual(logs[0]['event'],'candidate_move_audit')
            self.assertEqual(logs[0]['signal_id'],'id')
            self.assertEqual(logs[0]['status'],'complete')
            a.start(k,'scanner_accepted',sign,N,100,N,1,signal_id='id2')
            a.update(k,N+1000,100,3,N+1000)
            self.assertEqual(logs[-1]['status'],'aggregate_id_gap')
    def test_market_cohorts(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript('CREATE TABLE trades(id TEXT); CREATE TABLE outcomes(id TEXT,outcome TEXT); CREATE TABLE observations(id TEXT,reason TEXT);')
            a=row('a');a['quality']={'relative_market':{'version':1,'label':'relative_strength'}}
            b=row('b');c=row('c');c['quality']={'relative_market':{'version':1,'label':'relative_strength'}};c['status']='trade_gap'
            r=summarize(map(json.dumps,[a,b,c]),db)
            self.assertEqual(r['market_groups']['relative_strength']['samples'],2)
            self.assertEqual(r['market_groups']['relative_strength']['complete'],1)
            self.assertEqual(r['market_groups']['unknown']['samples'],1)
    def test_partial_never_used_in_summary(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript('CREATE TABLE trades(id TEXT); CREATE TABLE outcomes(id TEXT,outcome TEXT); CREATE TABLE observations(id TEXT,reason TEXT);')
            r=row('x');del r['points']['1000']
            g=summarize([json.dumps(r)],db)['groups']['not_observed_or_retained']
            self.assertEqual(g['complete'],0);self.assertIsNone(g['mfe']['median_bps'])
if __name__=='__main__':unittest.main()
