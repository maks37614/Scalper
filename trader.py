"""Standalone paper-only trading. No keys, authenticated calls or order endpoints."""
import asyncio, json, math, os, re, sqlite3, time
from datetime import datetime, timezone
from pathlib import Path
import websockets

NOW=lambda:int(time.time()*1000)
SIGNALS=Path(os.getenv('SIGNALS_FILE','/signals/signals.json'))
DB=os.getenv('TRADER_DB','/data/trader.sqlite3')
FEE=.0006; SLIP=.0005; STOP=.003; TARGET=.009; RISK=.0025; INITIAL=1000.; MAX_HOLD=15000

def pos(x): return isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x) and x>0

def fresh(at,now,limit): return type(at) is int and 0<=now-at<=limit

def eligible(s,now):
    return isinstance(s,dict) and s.get('exchange') in ('binance','bybit') and s.get('direction') in ('up','down') and isinstance(s.get('symbol'),str) and bool(re.fullmatch(r'[A-Z0-9]{2,32}USDT',s['symbol'])) and pos(s.get('price')) and fresh(s.get('decision_at'),now,1000) and fresh(s.get('signal_at'),now,2500) and s['signal_at']<=s['decision_at']

def ident(s): return f"{s['exchange']}:{s['symbol']}:{s['direction']}:{s['signal_at']}"

def parse_quote(exchange,symbol,m):
    try:
        if not isinstance(m,dict): return None
        if exchange=='binance':
            if m.get('e')!='bookTicker' or m.get('s')!=symbol: return None
            q=(int(m['E']),float(m['b']),float(m['a']),float(m['B']),float(m['A']),int(m['u']))
        else:
            if m.get('topic')!=f'orderbook.1.{symbol}' or m.get('type')!='snapshot': return None
            d=m['data']; b,a=d['b'][0],d['a'][0]
            if d.get('s')!=symbol: return None
            q=(int(m['ts']),float(b[0]),float(a[0]),float(b[1]),float(a[1]),int(d['u']))
        if not all(pos(x) for x in q) or q[1]>=q[2]: return None
        return q
    except (KeyError,ValueError,TypeError,IndexError,OverflowError,AttributeError): return None

def plan(s,q,equity,now,risk_budget=None):
    return plan_checked(s,q,equity,now,risk_budget)[0]

def plan_checked(s,q,equity,now,risk_budget=None):
    if not eligible(s,now): return None,'signal_expired'
    if not fresh(q[0],now,1000) or q[0]<s['signal_at']-250: return None,'quote_stale'
    _,bid,ask,bqty,aqty,_=q
    if not all(pos(x) for x in (bid,ask,bqty,aqty,equity)) or ask<=bid: return None,'invalid_quote'
    if (ask-bid)/((ask+bid)/2)>.0008: return None,'spread'
    sign=1 if s['direction']=='up' else -1
    entry=(ask if sign==1 else bid)*(1+sign*SLIP)
    if abs(entry/s['price']-1)>.001: return None,'price_deviation'
    stop=entry*(1-sign*STOP); target=entry*(1+sign*TARGET); stopfill=stop*(1-sign*SLIP)
    budget=equity*RISK if risk_budget is None else min(equity*RISK,risk_budget)
    qty=min(equity/entry,budget/(abs(entry-stopfill)+FEE*(entry+stopfill)))
    if not pos(qty): return None,'risk_budget'
    if qty>(aqty if sign==1 else bqty): return None,'entry_depth'
    return dict(entry=entry,stop=stop,target=target,qty=qty,sign=sign,opened_at=now),None

def exit_plan(p,q,now):
    _,bid,ask,bqty,aqty,_=q; sign=p['sign']; quote=bid if sign==1 else ask
    reason='stop' if sign*(quote-p['stop'])<=0 else 'target' if sign*(quote-p['target'])>=0 else 'timeout' if now-p['opened_at']>=MAX_HOLD else None
    if not reason:return None
    if p['qty']>(bqty if sign==1 else aqty): return ('unresolved_depth',None,None)
    price=quote*(1-sign*SLIP); net=sign*(price-p['entry'])*p['qty']-FEE*(price+p['entry'])*p['qty']
    return reason,price,net

class Ledger:
    def __init__(self,path):
        self.db=sqlite3.connect(path); self.db.execute('PRAGMA journal_mode=WAL');self.db.execute('PRAGMA synchronous=FULL')
        self.db.executescript('''CREATE TABLE IF NOT EXISTS trades(id TEXT PRIMARY KEY, signal TEXT NOT NULL, opened INTEGER NOT NULL, position TEXT NOT NULL, closed INTEGER, reason TEXT, exit REAL, net REAL); CREATE TABLE IF NOT EXISTS attempts(id TEXT PRIMARY KEY, at INTEGER NOT NULL);''')
        with self.db:
            self.db.execute("UPDATE trades SET closed=?,reason='unresolved_restart' WHERE closed IS NULL",(NOW(),))
            self.db.execute('CREATE TABLE IF NOT EXISTS diagnostics(key TEXT PRIMARY KEY, value TEXT NOT NULL)')
            self.db.execute('CREATE TABLE IF NOT EXISTS outcomes(id TEXT PRIMARY KEY, at INTEGER NOT NULL, symbol TEXT NOT NULL, exchange TEXT NOT NULL, outcome TEXT NOT NULL)')
    def record(self,s,outcome):
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO outcomes VALUES (?,?,?,?,?)',(ident(s),NOW(),s['symbol'],s['exchange'],outcome))
            self.db.execute('DELETE FROM outcomes WHERE at<?',(NOW()-7*86400000,))
    def diagnostics(self,**data):
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO diagnostics VALUES (?,?)',('runtime',json.dumps(data,allow_nan=False)))
    def remaining_risk(self,now):
        day=now//86400000*86400000
        pnl=self.db.execute('SELECT coalesce(sum(net),0) FROM trades WHERE closed>=?',(day,)).fetchone()[0]
        return max(0.,.01*(self.equity()-pnl)+pnl)
    def reserve(self,s,now):
        with self.db:
            self.db.execute('DELETE FROM attempts WHERE at<?',(now-86400000,))
            return self.db.execute('INSERT OR IGNORE INTO attempts VALUES (?,?)',(ident(s),now)).rowcount==1
    def equity(self): return INITIAL+self.db.execute('SELECT coalesce(sum(net),0) FROM trades').fetchone()[0]
    def can_trade(self,now):
        if self.db.execute("SELECT 1 FROM trades WHERE closed IS NULL OR reason LIKE 'unresolved%' LIMIT 1").fetchone(): return False
        day=now//86400000*86400000
        pnl=self.db.execute('SELECT coalesce(sum(net),0) FROM trades WHERE closed>=?',(day,)).fetchone()[0]
        last=self.db.execute('SELECT coalesce(max(opened),0) FROM trades').fetchone()[0]
        return self.equity()>0 and self.remaining_risk(now)>0 and now-last>=30000
    def open(self,s,p):
        with self.db:self.db.execute('INSERT INTO trades(id,signal,opened,position) VALUES(?,?,?,?)',(ident(s),json.dumps(s),p['opened_at'],json.dumps(p)))
    def close(self,s,reason,price=None,net=None):
        with self.db:self.db.execute('UPDATE trades SET closed=?,reason=?,exit=?,net=? WHERE id=? AND closed IS NULL',(NOW(),reason,price,net,ident(s)))
    def summary(self):
        n,w,l,unresolved,net,gain,loss=self.db.execute("SELECT count(*),coalesce(sum(net>0),0),coalesce(sum(net<0),0),coalesce(sum(reason LIKE 'unresolved%'),0),coalesce(sum(net),0),coalesce(sum(CASE WHEN net>0 THEN net END),0),coalesce(-sum(CASE WHEN net<0 THEN net END),0) FROM trades").fetchone()
        return dict(mode='paper',entries=n,wins=w,losses=l,unresolved=unresolved,net=round(net,6),equity=round(INITIAL+net,6),profit_factor=gain/loss if loss else None)

def log(event,**kwargs): print(json.dumps(dict(event=event,at=NOW(),**kwargs),allow_nan=False),flush=True)

async def session(s,ledger):
    p=None; last=None; started=time.monotonic(); exchange=s['exchange']; symbol=s['symbol']
    url=f'wss://fstream.binance.com/public/ws/{symbol.lower()}@bookTicker' if exchange=='binance' else 'wss://stream.bybit.com/v5/public/linear'
    try:
        async with asyncio.timeout(max(.001,min(1,(s['decision_at']+1000-NOW())/1000))):
            ws=await websockets.connect(url,open_timeout=1,close_timeout=.2,max_size=65536,max_queue=8,ping_interval=15)
            try:
                if exchange=='bybit': await ws.send(json.dumps({'op':'subscribe','args':[f'orderbook.1.{symbol}']}))
                while True:
                    q=parse_quote(exchange,symbol,json.loads(await ws.recv()))
                    if q and fresh(q[0],NOW(),1000):break
                now=NOW()
                p,rejection=plan_checked(s,q,ledger.equity(),now,ledger.remaining_risk(now))
            except BaseException:
                await ws.close(); raise
        try:
            if not p:
                ledger.record(s,rejection);log('rejected_quote',symbol=symbol,reason=rejection);return
            ledger.open(s,p);ledger.record(s,'entry');log('entry',signal=s,position=p,decision_latency_ms=p['opened_at']-s['decision_at']);last=q
            last_monotonic=time.monotonic(); opened_monotonic=last_monotonic
            gap=4.5 if exchange=='bybit' else 3.
            while True:
                remain=min(gap-(time.monotonic()-last_monotonic),MAX_HOLD/1000+gap-(time.monotonic()-opened_monotonic))
                if remain<=0: raise TimeoutError('quote gap or exit deadline')
                q=parse_quote(exchange,symbol,json.loads(await asyncio.wait_for(ws.recv(),timeout=remain)))
                now=NOW()
                if not q or not fresh(q[0],now,1000):continue
                if q[5]<last[5] or q[0]<last[0]:raise RuntimeError('book reset')
                if q[5]==last[5]:
                    if q[1:5]!=last[1:5]: raise RuntimeError('inconsistent sequence')
                    if exchange!='bybit' or q[0]<=last[0]:continue
                last=q;last_monotonic=time.monotonic()
                result=exit_plan(p,q,now)
                if result:
                    reason,price,net=result;ledger.close(s,reason,price,net);ledger.record(s,reason);log('exit',symbol=symbol,reason=reason,price=price,net=net,summary=ledger.summary());p=None;return
        finally: await ws.close()
    except Exception as exc:
        if p:ledger.close(s,'unresolved_stream');ledger.record(s,'unresolved_stream');log('unresolved',symbol=symbol,error=type(exc).__name__)
        else:
            ledger.record(s,'no_fill_'+type(exc).__name__);log('no_fill',symbol=symbol,error=type(exc).__name__,elapsed_ms=int((time.monotonic()-started)*1000))

def read_signals(now):
    try:
        if SIGNALS.stat().st_size>65536: raise ValueError('oversize')
        with SIGNALS.open() as fh: data=json.load(fh)
        if not isinstance(data,dict) or not isinstance(data.get('signals'),list): raise ValueError('invalid signals')
        at=data.get('bridge_at')
        status=data.get('bridge_status','unknown')
        if not fresh(at,now,3000): return [],'bridge_stale',at if type(at) is int else None
        if status!='ok':return [],status if status in ('starting','account_selection_required','account_disabled_or_missing','source_error') else 'bridge_unknown',at
        return data['signals'][:25],status,at
    except (OSError,ValueError,AttributeError,TypeError):return [],'bridge_unavailable',None

async def main():
    ledger=Ledger(DB);log('startup',summary=ledger.summary()); last_attempt=0.; last_status=0.; last_diag=0.; last_bridge=None
    while True:
        now=NOW(); signals,bridge_status,bridge_at=read_signals(now)
        valid=[s for s in signals if eligible(s,now)]
        newest=max((s for s in signals if isinstance(s,dict) and type(s.get('decision_at')) is int),key=lambda s:s['decision_at'],default=None)
        can_trade=ledger.can_trade(now)
        if time.monotonic()-last_diag>=2 or bridge_status!=last_bridge:
            ledger.diagnostics(at=now,bridge_status=bridge_status,bridge_at=bridge_at,history_count=len(signals),fresh_count=len(valid),newest=newest,can_trade=can_trade)
            last_diag=time.monotonic()
            if bridge_status!=last_bridge:log('bridge',status=bridge_status);last_bridge=bridge_status
        if time.monotonic()-last_status>=60:
            log('status',summary=ledger.summary(),can_trade=can_trade,bridge=bridge_status,history_count=len(signals),newest_age_ms=now-newest['decision_at'] if newest else None)
            last_status=time.monotonic()
        if can_trade and time.monotonic()-last_attempt>=3:
            for s in valid:
                if ledger.reserve(s,now):
                    last_attempt=time.monotonic()
                    ledger.record(s,'attempt')
                    log('signal',symbol=s['symbol'],exchange=s['exchange'],direction=s['direction'],decision_age_ms=now-s['decision_at'])
                    await session(s,ledger);break
        await asyncio.sleep(.1)
if __name__=='__main__': asyncio.run(main())
