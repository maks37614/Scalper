"""Host-only reader. Never writes to Hunter, exports only public signal fields."""
import json, os, sys, time, tempfile, re
from pathlib import Path

def extract(raw, owner=''):
    if not isinstance(raw, dict): raise ValueError('invalid Hunter store')
    if owner:
        user = raw.get(owner)
    else:
        users = [v for v in raw.values() if isinstance(v,dict) and v.get('config',{}).get('enabled') is True]
        if len(users)!=1: return []
        user=users[0]
    if not isinstance(user,dict) or user.get('config',{}).get('enabled') is not True: return []
    result=[]
    for e in user.get('history',[])[:25]:
        if not isinstance(e,dict): continue
        a=e.get('activity') or {}
        if not isinstance(a,dict) or a.get('stage')!='impulse' or e.get('turnoverSource')!='observed_trades' or e.get('marketType')!='futures': continue
        if e.get('exchange') not in ('binance','bybit') or e.get('direction') not in ('up','down'): continue
        symbol=e.get('symbol','')
        if not isinstance(symbol,str) or not re.fullmatch(r'[A-Z0-9]{2,32}USDT',symbol): continue
        result.append(dict(exchange=e['exchange'],symbol=symbol,direction=e['direction'],signal_at=a.get('at'),decision_at=e.get('decisionAt'),price=a.get('price')))
    return result

def publish(dst, signals):
    fd,name=tempfile.mkstemp(dir=dst.parent,prefix='.signals-')
    try:
        with os.fdopen(fd,'w') as f: json.dump({'signals':signals},f,allow_nan=False)
        os.chmod(name,0o644); os.replace(name,dst)
    finally:
        if os.path.exists(name): os.unlink(name)

def main():
    source,dst=map(Path,sys.argv[1:3]); owner=os.environ.get('HUNTER_USER_ID','')
    dst.parent.mkdir(parents=True,exist_ok=True); publish(dst,[])
    previous=None
    while True:
        try:
            st=source.stat(); signature=(st.st_ino,st.st_mtime_ns,st.st_size)
            if signature!=previous:
                if st.st_size>16*1024*1024: raise ValueError('store too large')
                with source.open() as f: raw=json.load(f)
                signals=extract(raw,owner)
                publish(dst,signals); previous=signature
        except (OSError,ValueError,TypeError,AttributeError):
            if previous is not None: publish(dst,[])
            previous=None
        time.sleep(.15)
if __name__=='__main__': main()
