"""Explicit offline acknowledgement of unknown paper outcomes; never fabricates PnL."""
import argparse
import fcntl
import json
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

DAY=86400000
SCHEMA="""CREATE TABLE IF NOT EXISTS recovery_ack(
    id TEXT PRIMARY KEY REFERENCES trades(id),
    acknowledged_at INTEGER NOT NULL,
    note TEXT NOT NULL
)"""

def init(db):
    db.execute(SCHEMA)

def state(db,now):
    exists=db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='recovery_ack'").fetchone()
    if exists:
        pending,acknowledged=db.execute("""SELECT
            count(CASE WHEN a.id IS NULL THEN 1 END),
            count(CASE WHEN a.id IS NOT NULL THEN 1 END)
            FROM trades t LEFT JOIN recovery_ack a ON a.id=t.id
            WHERE t.reason LIKE 'unresolved%'""").fetchone()
        latest=db.execute('SELECT max(acknowledged_at) FROM recovery_ack').fetchone()[0]
    else:
        pending=db.execute("SELECT count(*) FROM trades WHERE reason LIKE 'unresolved%'").fetchone()[0]
        acknowledged=0;latest=None
    until=(latest//DAY+1)*DAY if latest is not None else None
    return dict(pending=pending,acknowledged=acknowledged,blocked_until=until if until is not None and now<until else None)

def acknowledge(db,trade_id,note,now):
    if not isinstance(note,str) or not 5<=len(note.strip())<=500:raise ValueError('note must contain 5-500 characters')
    if type(now) is not int or now<=0:raise ValueError('invalid time')
    db.execute('BEGIN IMMEDIATE')
    try:
        init(db)
        if db.execute('SELECT 1 FROM trades WHERE closed IS NULL LIMIT 1').fetchone():raise ValueError('active trade exists')
        row=db.execute('SELECT closed,reason,exit,net FROM trades WHERE id=?',(trade_id,)).fetchone()
        if not row or row[0] is None or not isinstance(row[1],str) or not row[1].startswith('unresolved') or row[2] is not None or row[3] is not None:raise ValueError('not an unresolved paper trade')
        if now<row[0]:raise ValueError('clock earlier than trade closure')
        if db.execute('SELECT 1 FROM recovery_ack WHERE id=?',(trade_id,)).fetchone():raise ValueError('already acknowledged')
        db.execute('INSERT INTO recovery_ack VALUES (?,?,?)',(trade_id,now,note.strip()))
        db.commit()
    except BaseException:
        db.rollback();raise
    return state(db,now)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db',default=os.getenv('TRADER_DB','/data/trader.sqlite3'))
    sub=parser.add_subparsers(dest='action',required=True)
    sub.add_parser('list')
    ack=sub.add_parser('ack');ack.add_argument('id');ack.add_argument('--note',required=True)
    args=parser.parse_args();path=Path(args.db).resolve();now=int(time.time()*1000)
    uri=path.as_uri()
    try:
        if args.action=='list':
            with closing(sqlite3.connect(uri+'?mode=ro',uri=True,timeout=1)) as db:
                db.execute('BEGIN')
                result=state(db,now)
                result['trades']=[dict(id=r[0],closed=r[1],reason=r[2]) for r in db.execute("SELECT id,closed,reason FROM trades WHERE reason LIKE 'unresolved%' ORDER BY closed DESC LIMIT 100")]
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='recovery_ack'").fetchone():
                    for row in result['trades']:
                        a=db.execute('SELECT acknowledged_at,note FROM recovery_ack WHERE id=?',(row['id'],)).fetchone()
                        row['acknowledged_at']=a[0] if a else None
                        if a:row['note']=a[1]
                print(json.dumps(result,indent=2,ensure_ascii=False))
            return
        # Same exclusive lock as trader. Stop only the trader service first.
        fd=os.open(str(path)+'.lock',os.O_CREAT|os.O_RDWR,0o600)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with closing(sqlite3.connect(uri+'?mode=rw',uri=True,timeout=2)) as db:
                db.execute('PRAGMA synchronous=FULL')
                print(json.dumps(acknowledge(db,args.id,args.note,now),indent=2))
        finally:os.close(fd)
    except (OSError,sqlite3.Error,ValueError) as exc:
        parser.exit(1,'Recovery refused: '+str(exc)+'\n')
if __name__=='__main__':main()
