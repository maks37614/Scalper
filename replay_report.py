"""Read-only replay report, same admitted entry and size."""
import argparse
import json
import sqlite3
from replay_capture import decode,replay
from shadow import Shadow

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--id',help='exact trade id; default latest recording')
    parser.add_argument('--db',default='/data/trader.sqlite3')
    args=parser.parse_args()
    with sqlite3.connect('file:'+args.db+'?mode=ro',uri=True) as db:
        if args.id:
            row=db.execute('SELECT id,payload FROM replay_records WHERE id=?',(args.id,)).fetchone()
        else:
            row=db.execute('SELECT id,payload FROM replay_records ORDER BY at DESC LIMIT 1').fetchone()
        if row is None:
            print('No recording found');return
        data=decode(row[1])
        if data.get('execution_model')=='delayed_ioc_depth' or data.get('net_exit'):
            print(json.dumps(dict(id=row[0],frames=len(data['frames']),note='Delayed IOC recording: legacy shadow replay cannot reproduce order arrival or partial execution.')));return
        results=replay(data,Shadow)
        stored={r[0]:dict(reason=r[1],net=r[2],exit=r[3],hold_ms=r[4]) for r in db.execute('SELECT variant,reason,net,exit,hold_ms FROM shadow_results WHERE id=?',(row[0],))}
        print(json.dumps(dict(id=row[0],frames=len(data['frames']),truncated=data['truncated'],end_reason=data['end_reason'],replay=results,stored_shadow=stored,exact_match=results==stored if stored and not data['truncated'] else None),indent=2,allow_nan=False))
if __name__=='__main__':main()
