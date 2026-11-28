"""Read-only local diagnostics. Never opens Ledger or accesses private Hunter data."""
import argparse
import json
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from recovery import state as recovery_state
from signal_diagnostics import sanitize_source


def age(at,now):
    return now-at if type(at) is int and 0<at<=now else None


def inspect(db_path,signal_path,now=None,integrity=False):
    # Read timestamps against a clock sampled after each concurrent read.
    # Explicit now remains fixed for deterministic/offline inspection.
    fixed_now=now
    def clock():return int(time.time()*1000) if fixed_now is None else fixed_now
    now=clock()
    result={'at':now,'checks':{},'warnings':[]}
    checks=result['checks'];warnings=result['warnings']
    try:
        with open(signal_path,'rb') as fh:raw=fh.read(65537)
        if len(raw)>65536:raise ValueError('oversize')
        doc=json.loads(raw)
        if not isinstance(doc,dict) or not isinstance(doc.get('signals'),list):raise ValueError('invalid snapshot')
        now=clock()
        a=age(doc.get('bridge_at'),now)
        status=doc.get('bridge_status')
        allowed=('ok','starting','account_selection_required','account_disabled_or_missing','source_error')
        source=sanitize_source(doc.get('source'))
        independent=source.get('kind')=='independent_market_v1'
        checks['bridge']={'status':status if status in allowed else 'unknown','age_ms':a,'signals':len(doc['signals']),'ok':independent and status=='ok' and a is not None and a<=3000 and any(source.get(e+'_subscribed',0)>0 for e in ('binance','bybit'))}
        checks['scanner_coverage']=source
        exchanges=('binance',) if source.get('binance_universe')==1 else ('binance','bybit')
        checks['scanner_coverage']['complete_subscriptions']=independent and all(source.get(e+'_catalog',0)>0 and source.get(e+'_subscribed',0)==source.get(e+'_catalog',0) for e in exchanges)
        if source.get('binance_universe')==1:
            ticker_age=age(source.get('universe_ticker_at'),now)
            checks['bridge']['ok']=checks['bridge']['ok'] and ticker_age is not None and ticker_age<=45000
    except (OSError,ValueError,TypeError):
        checks['bridge']={'ok':False,'status':'unavailable'}
    try:
        uri=Path(db_path).resolve().as_uri()+'?mode=ro'
        with closing(sqlite3.connect(uri,uri=True,timeout=1)) as db:
            db.execute('PRAGMA query_only=ON')
            db.execute('BEGIN')
            row=db.execute("SELECT value FROM diagnostics WHERE key='runtime'").fetchone()
            runtime=json.loads(row[0]) if row else {}
            if not isinstance(runtime,dict):raise ValueError('bad runtime')
            now=clock()
            heartbeat=runtime.get('at')
            a=age(heartbeat,now)
            checks['trader']={'ok':a is not None and a<=6000,'heartbeat_age_ms':a,'heartbeat_at':heartbeat if type(heartbeat) is int else None,'checked_at':now,'can_trade':runtime.get('can_trade') is True}
            if type(heartbeat) is int and heartbeat>now:
                checks['trader']['clock_ahead_ms']=heartbeat-now
            reason=runtime.get('block_reason')
            if reason in ('session_busy','unresolved_halt','position_open','daily_risk_halt','daily_risk_floor','recovery_day_halt','cooldown','attempt_cooldown','execution_rules_missing'):checks['trader']['block_reason']=reason
            ready=runtime.get('quote_ready')
            checks['warm_sockets']={e:bool(isinstance(ready,dict) and ready.get(e) is True and checks['trader']['ok']) for e in ('binance','bybit')}
            hot=runtime.get('hot_ready')
            if isinstance(hot,list):checks['hot_ready_symbols']=hot[:4] if checks['trader']['ok'] else []
            if runtime.get('execution_enabled') is True:
                loaded=runtime.get('execution_rules') or {}
                checks['execution_rules']={e:loaded.get(e,0) for e in ('binance','bybit')}
                if not any(checks['execution_rules'].values()):warnings.append('execution_rules_unavailable')
            active,unresolved,resolved=db.execute("SELECT count(CASE WHEN closed IS NULL THEN 1 END),count(CASE WHEN reason LIKE 'unresolved%' THEN 1 END),count(net) FROM trades").fetchone()
            checks['ledger']={'ok':True,'active':active,'unresolved':unresolved,'resolved':resolved}
            if active>1:warnings.append('multiple_active_positions')
            recovery=recovery_state(db,now);checks['ledger']['recovery']=recovery
            if recovery['pending']:warnings.append('unresolved_trades_block_entries')
            if recovery['blocked_until'] is not None:warnings.append('recovery_day_halt')
            if acknowledged:=recovery['acknowledged']:checks['ledger']['known_pnl_only']=True
            if integrity:
                good=all(r[0]=='ok' for r in db.execute('PRAGMA quick_check'))
                checks['ledger']['integrity_ok']=good
                checks['ledger']['ok']=good
    except (sqlite3.Error,OSError,ValueError,TypeError,AttributeError):
        checks['ledger']={'ok':False,'status':'unavailable'}
    result['healthy']=all(checks.get(k,{}).get('ok') is True for k in ('bridge','trader','ledger')) and 'multiple_active_positions' not in warnings
    result['entry_ready']=result['healthy'] and not warnings and checks['trader']['can_trade']
    return result


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--db',default=os.getenv('TRADER_DB','/data/trader.sqlite3'))
    parser.add_argument('--signals',default=os.getenv('SIGNALS_FILE','/signals/signals.json'))
    parser.add_argument('--integrity',action='store_true')
    args=parser.parse_args()
    result=inspect(args.db,args.signals,integrity=args.integrity)
    print(json.dumps(result,indent=2,allow_nan=False))
    raise SystemExit(0 if result['healthy'] else 1)
if __name__=='__main__':main()
