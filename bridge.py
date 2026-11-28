"""Host-only reader. Never writes to Hunter, exports only public signal fields."""
import json, os, sys, time, tempfile, re, math
from pathlib import Path
from strategy import volatility

def extract(raw, owner=''):
    if not isinstance(raw, dict): raise ValueError('invalid Hunter store')
    if owner:
        user = raw.get(owner)
    else:
        users = [v for v in raw.values() if isinstance(v,dict) and isinstance(v.get('config'),dict) and v['config'].get('enabled') is True]
        if len(users)!=1: return []
        user=users[0]
    if not isinstance(user,dict) or not isinstance(user.get('config'),dict) or user['config'].get('enabled') is not True: return []
    result=[]
    history=user.get('history',[])
    if not isinstance(history,list): raise ValueError('invalid history')
    for e in history[:25]:
        if not isinstance(e,dict): continue
        a=e.get('activity') or {}
        if not isinstance(a,dict) or a.get('stage')!='impulse' or e.get('turnoverSource')!='observed_trades' or e.get('marketType')!='futures': continue
        if e.get('exchange') not in ('binance','bybit') or e.get('direction') not in ('up','down'): continue
        symbol=e.get('symbol','')
        if not isinstance(symbol,str) or not re.fullmatch(r'[A-Z0-9]{1,32}USDT',symbol): continue
        at,decision,price=a.get('at'),e.get('decisionAt'),a.get('price')
        try:
            if type(at) is not int or type(decision) is not int or not 0<at<=decision<=9999999999999 or type(price) not in (int,float) or not math.isfinite(price) or price<=0: continue
        except OverflowError:continue
        row=dict(exchange=e['exchange'],symbol=symbol,direction=e['direction'],signal_at=at,decision_at=decision,price=price)
        v=volatility(a.get('shortVolatility'))
        if v is not None:row['volatility']=v
        result.append(row)
    return result

def publish(dst, signals, status='ok'):
    fd,name=tempfile.mkstemp(dir=dst.parent,prefix='.signals-')
    try:
        with os.fdopen(fd,'w') as f: json.dump({'signals':signals,'bridge_at':int(time.time()*1000),'bridge_status':status},f,allow_nan=False)
        os.chmod(name,0o644); os.replace(name,dst)
    finally:
        if os.path.exists(name): os.unlink(name)

def main():
    source,dst=map(Path,sys.argv[1:3]); owner=os.environ.get('HUNTER_USER_ID','')
    dst.parent.mkdir(parents=True,exist_ok=True); publish(dst,[],'starting')
    previous=None; signals=[]; status='starting'; last_publish=0.; pinned=owner; reported=None; published_status=None
    while True:
        try:
            st=source.stat(); signature=(st.st_ino,st.st_mtime_ns,st.st_size)
            if signature!=previous:
                if st.st_size>16*1024*1024: raise ValueError('store too large')
                with source.open() as fh: raw=json.load(fh)
                if not isinstance(raw,dict): raise ValueError('invalid store')
                enabled=[key for key,v in raw.items() if isinstance(v,dict) and isinstance(v.get('config'),dict) and v['config'].get('enabled') is True]
                if not pinned and len(enabled)==1: pinned=enabled[0]
                if not owner and len(enabled)>1: signals=[]; status='account_selection_required'
                elif not pinned or pinned not in enabled: signals=[]; status='account_disabled_or_missing'
                else: signals=extract(raw,pinned); status='ok'
                previous=signature
                publish(dst,signals,status); last_publish=time.monotonic(); published_status=status
        except (OSError,ValueError,TypeError,AttributeError,OverflowError):
            signals=[]; status='source_error'; previous=None
        if status!=reported:
            print('Hunter bridge: '+status,flush=True); reported=status
        if time.monotonic()-last_publish>=1 or status!=published_status:
            publish(dst,signals,status); last_publish=time.monotonic(); published_status=status
        time.sleep(.15)
if __name__=='__main__': main()
