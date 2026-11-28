"""Offline, read-only comparison of retained recordings; no orders or network."""
import argparse
import json
import sqlite3
import zlib
from contextlib import closing
from pathlib import Path
from replay_capture import decode
from trail_replay import evaluate,summarize

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--db',default='/data/trader.sqlite3')
    parser.add_argument('--limit',type=int,default=200,choices=range(1,201),metavar='1..200')
    args=parser.parse_args()
    groups={};invalid=0;scanned=0;skipped_ioc=0
    with closing(sqlite3.connect(Path(args.db).resolve().as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
        db.execute('PRAGMA query_only=ON')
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
