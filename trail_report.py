"""Offline, read-only comparison of retained recordings; no orders or network."""
import argparse
import json
import sqlite3
import zlib
from contextlib import closing
from pathlib import Path
from replay_capture import decode
from trail_replay import evaluate,summarize,timeout_followthrough,summarize_timeout

def report_timeouts(db,limit):
    groups={};invalid=missing_recordings=0
    rows=db.execute("""SELECT t.position,r.payload,t.net,e.hold_ms
        FROM trades t LEFT JOIN replay_records r ON t.id=r.id
        LEFT JOIN execution_metrics e ON t.id=e.id
        WHERE t.reason='timeout' AND t.closed IS NOT NULL AND t.net IS NOT NULL
        ORDER BY t.closed DESC,t.id DESC LIMIT ?""",(limit,))
    for raw,blob,net,hold in rows:
        key=('unknown','unknown','unknown');observation={}
        try:
            p=json.loads(raw)
            key=tuple(str(p.get(k,'legacy')) for k in ('strategy','fill_model','entry_model'))
            if blob is None:missing_recordings+=1
            elif hold is None:invalid+=1
            else:observation=timeout_followthrough(decode(blob),p,hold,net)
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError,IndexError,zlib.error):invalid+=1
        groups.setdefault(key,[]).append(observation)
    return dict(basis='observed_post_close_depth_not_counterfactual_ioc_or_strategy_pnl',
                scanned=sum(map(len,groups.values())),invalid=invalid,missing_recordings=missing_recordings,
                groups=[dict(strategy=k[0],model=k[1],execution_model=k[2],horizons=summarize_timeout(v))
                        for k,v in sorted(groups.items())])

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--db',default='/data/trader.sqlite3')
    parser.add_argument('--limit',type=int,default=200,choices=range(1,201),metavar='1..200')
    parser.add_argument('--timeout-followthrough',action='store_true',help='observe 20s/25s snapshots after recorded resolved timeouts')
    args=parser.parse_args()
    groups={};invalid=0;scanned=0;skipped_ioc=0
    with closing(sqlite3.connect(Path(args.db).resolve().as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        if args.timeout_followthrough:
            print(json.dumps(report_timeouts(db,args.limit),indent=2,allow_nan=False));return
        for raw,blob in db.execute('SELECT t.position,r.payload FROM replay_records r JOIN trades t ON t.id=r.id WHERE t.closed IS NOT NULL ORDER BY r.at DESC,r.id DESC LIMIT ?',(args.limit,)):
            scanned+=1
            try:
                p=json.loads(raw);data=decode(blob)
                if p.get('entry_model')=='delayed_ioc_depth' or p.get('reverse_net_levels'):
                    skipped_ioc+=1;continue
                result=evaluate(data,p)
                key=(p.get('strategy','fixed'),p.get('fill_model','bbo'))
                groups.setdefault(key,[]).append(result)
            except (ValueError,TypeError,KeyError,OverflowError,IndexError,zlib.error):invalid+=1
    print(json.dumps(dict(scanned=scanned,invalid=invalid,skipped_delayed_ioc=skipped_ioc,groups=[dict(strategy=k[0],model=k[1],**summarize(v)) for k,v in sorted(groups.items())]),indent=2,allow_nan=False))
if __name__=='__main__':main()
