"""Join sampled scanner forward paths to read-only Trader outcomes. No fill or PnL inference."""
import argparse
import json
import math
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from statistics import median
from rejection_audit import HORIZONS
from relative_market import LABELS

MAX_RECORDS=100000

def finite(v):
    return type(v) in (int,float) and math.isfinite(v)

def summarize(lines,db):
    groups={};market_groups={};seen=set();invalid=duplicates=0;truncated=False
    def group(mapping,key):
        return mapping.setdefault(key,dict(samples=0,complete=0,incomplete=0,statuses={},mfe=[],mae=[],moves={str(h):[] for h in HORIZONS}))
    for line in lines:
        if len(line)>32768:invalid+=1;continue
        try:r=json.loads(line)
        except (ValueError,TypeError):continue
        if not isinstance(r,dict) or r.get('event')!='candidate_move_audit':continue
        identity=r.get('signal_id')
        if not isinstance(identity,str) or not 1<=len(identity)<=120 or not isinstance(r.get('status'),str):
            invalid+=1;continue
        if identity in seen:duplicates+=1;continue
        if len(seen)>=MAX_RECORDS:truncated=True;break
        seen.add(identity)
        trade=db.execute('SELECT 1 FROM trades WHERE id=?',(identity,)).fetchone()
        outcome=db.execute('SELECT outcome FROM outcomes WHERE id=?',(identity,)).fetchone()
        observation=db.execute('SELECT reason FROM observations WHERE id=?',(identity,)).fetchone()
        if trade:reason='entered'
        elif outcome:reason='pending_attempt' if outcome[0]=='attempt' else outcome[0]
        elif observation:reason='observation:'+observation[0]
        else:reason='not_observed_or_retained'
        quality=r.get('quality');market=quality.get('relative_market') if isinstance(quality,dict) else None
        label=market.get('label') if isinstance(market,dict) and market.get('version')==1 else 'unknown'
        if label not in LABELS:label='unknown'
        targets=(group(groups,reason),group(market_groups,label))
        status=r['status']
        for g in targets:
            g['samples']+=1;g['statuses'][status]=g['statuses'].get(status,0)+1
        p=r.get('points')
        values={str(h):p.get(str(h),{}).get('move_bps') for h in HORIZONS} if isinstance(p,dict) and all(isinstance(p.get(str(h)),dict) for h in HORIZONS) else {}
        if status!='complete' or len(values)!=len(HORIZONS) or not all(finite(v) for v in values.values()) or not all(finite(r.get(k)) for k in ('mfe_bps','mae_bps')):
            for g in targets:g['incomplete']+=1
            continue
        for g in targets:
            g['complete']+=1;g['mfe'].append(r['mfe_bps']);g['mae'].append(r['mae_bps'])
            for h,v in values.items():g['moves'][h].append(v)
    def stats(v):
        return dict(n=len(v),median_bps=round(median(v),3) if v else None)
    for g in (*groups.values(),*market_groups.values()):
        g['mfe']=stats(g['mfe']);g['mae']=stats(g['mae'])
        g['moves']={h:stats(v) for h,v in g['moves'].items()}
    return dict(version=1,basis='public_trade_from_scanner_confirmation_not_rejection_or_execution',
                sampled=len(seen),duplicates=duplicates,invalid=invalid,truncated=truncated,groups=groups,market_groups=market_groups)

def main():
    import os
    parser=argparse.ArgumentParser()
    parser.add_argument('--db',default=os.getenv('TRADER_DB','/data/trader.sqlite3'))
    args=parser.parse_args()
    with closing(sqlite3.connect(Path(args.db).resolve().as_uri()+'?mode=ro',uri=True,timeout=1)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        print(json.dumps(summarize(sys.stdin,db),indent=2,allow_nan=False))
if __name__=='__main__':main()
