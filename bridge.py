"""Host-only reader. Never writes to Hunter, exports only public signal fields."""
import json, os, sys, time, tempfile, re, math
from pathlib import Path
from strategy import volatility
from signal_diagnostics import first_seen, valid_time
from impulse_entry import extract_flow

def extract(raw, owner=''):
    if not isinstance(raw, dict): raise ValueError('invalid Hunter store')
    if owner:
        user = raw.get(owner)
    else:
        users = [v for v in raw.values() if isinstance(v,dict) and isinstance(v.get('config'),dict) and v['config'].get('enabled') is True]
        if len(users)!=1: return []
        user=users[0]
    if not isinstance(user,dict) or not isinstance(user.get('config'),dict) or user['config'].get('enabled') is not True: return []
    return inspect_history(user.get('history',[]))[0]

def inspect_history(history):
    result=[];excluded={};latest=None
    def reject(reason):excluded[reason]=excluded.get(reason,0)+1
    if not isinstance(history,list): raise ValueError('invalid history')
    for e in history[:25]:
        if not isinstance(e,dict):reject('invalid_row');continue
        if valid_time(e.get('at')):latest=max(latest or 0,e['at'])
        a=e.get('activity') or {}
        if not isinstance(a,dict) or a.get('stage')!='impulse':reject('not_impulse');continue
        if e.get('turnoverSource')!='observed_trades':reject('not_observed');continue
        if e.get('marketType')!='futures':reject('not_futures');continue
        if e.get('exchange') not in ('binance','bybit') or e.get('direction') not in ('up','down'):reject('unsupported_market');continue
        symbol=e.get('symbol','')
        if not isinstance(symbol,str) or not re.fullmatch(r'[A-Z0-9]{1,32}USDT',symbol):reject('invalid_symbol');continue
        at,decision,price=a.get('at'),e.get('decisionAt'),a.get('price')
        try:
            if type(at) is not int or type(decision) is not int or not 0<at<=decision<=9999999999999 or type(price) not in (int,float) or not math.isfinite(price) or price<=0:reject('invalid_time_or_price');continue
        except OverflowError:reject('invalid_time_or_price');continue
        row=dict(exchange=e['exchange'],symbol=symbol,direction=e['direction'],signal_at=at,decision_at=decision,price=price)
        v=volatility(a.get('shortVolatility'))
        if v is not None:row['volatility']=v
        flow=extract_flow(a)
        if flow is not None:row['flow_windows']=flow
        result.append(row)
    return result,dict(history_total=len(history),exported=len(result),excluded=excluded,latest_event_at=latest)

def publish(dst, signals, status='ok', source=None, seen=None):
    fd,name=tempfile.mkstemp(dir=dst.parent,prefix='.signals-')
    try:
        with os.fdopen(fd,'w') as f: json.dump({'signals':signals,'bridge_at':int(time.time()*1000),'bridge_status':status,'source':source or {},'first_seen':seen or {}},f,allow_nan=False)
        os.chmod(name,0o644); os.replace(name,dst)
    finally:
        if os.path.exists(name): os.unlink(name)

def main():
    source,dst=map(Path,sys.argv[1:3]); owner=os.environ.get('HUNTER_USER_ID','')
    dst.parent.mkdir(parents=True,exist_ok=True); publish(dst,[],'starting')
    previous=None; signals=[]; status='starting'; last_publish=0.; pinned=owner; reported=None; published_status=None; source_meta={}; seen={}
    while True:
        try:
            st=source.stat(); signature=(st.st_ino,st.st_mtime_ns,st.st_size)
            if signature!=previous:
                if st.st_size>16*1024*1024: raise ValueError('store too large')
                with source.open('rb') as fh:
                    opened=os.fstat(fh.fileno())
                    content=fh.read(16*1024*1024+1)
                    if len(content)>16*1024*1024:raise ValueError('store too large')
                    raw=json.loads(content)
                signature=(opened.st_ino,opened.st_mtime_ns,opened.st_size)
                source_meta=dict(mtime_ms=opened.st_mtime_ns//1000000,read_at=int(time.time()*1000))
                if not isinstance(raw,dict): raise ValueError('invalid store')
                enabled=[key for key,v in raw.items() if isinstance(v,dict) and isinstance(v.get('config'),dict) and v['config'].get('enabled') is True]
                if not pinned and len(enabled)==1: pinned=enabled[0]
                if not owner and len(enabled)>1: signals=[]; status='account_selection_required'
                elif not pinned or pinned not in enabled: signals=[]; status='account_disabled_or_missing'
                else:
                    signals,details=inspect_history(raw[pinned].get('history',[]));source_meta.update(details);status='ok'
                seen=first_seen(signals,seen,int(time.time()*1000))
                previous=signature
                publish(dst,signals,status,source_meta,seen); last_publish=time.monotonic(); published_status=status
        except (OSError,ValueError,TypeError,AttributeError,OverflowError):
            signals=[]; status='source_error'; previous=None; source_meta={};seen={}
        if status!=reported:
            print('Hunter bridge: '+status,flush=True); reported=status
        if time.monotonic()-last_publish>=1 or status!=published_status:
            publish(dst,signals,status,source_meta,seen); last_publish=time.monotonic(); published_status=status
        time.sleep(.15)
if __name__=='__main__': main()
