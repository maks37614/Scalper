"""Bounded post-entry public trade-flow evidence; never a source of fill prices."""
import asyncio
import json
import math
import time
from collections import deque
from warm_quotes import connect

def positive(x):
    try:
        v=float(x)
        return v if not isinstance(x,bool) and math.isfinite(v) and v>0 else None
    except (TypeError,ValueError,OverflowError):return None

def row(key,at,side,price,qty):
    p,q=positive(price),positive(qty)
    if type(at) is not int or at<=0 or not key or p is None or q is None or not math.isfinite(p*q) or p*q>1e12:raise ValueError('invalid trade')
    return key,at,side,p*q

def parse_trades(exchange,symbol,msg):
    if not isinstance(msg,dict):return []
    if exchange=='binance':
        if msg.get('e')!='aggTrade' or msg.get('s')!=symbol:return []
        if msg.get('st',1)!=1:return []
        if type(msg.get('m')) is not bool or type(msg.get('a')) is not int:raise ValueError('invalid aggTrade')
        qty=msg.get('nq',msg.get('q'))
        if str(qty) in ('0','0.0','0.000','0.00000000'):return []
        if positive(qty) is None:
            try:
                if float(qty)==0:return []
            except (ValueError,TypeError):pass
        return [row(str(msg['a']),msg.get('T'),-1 if msg['m'] else 1,msg.get('p'),qty)]
    if exchange!='bybit' or msg.get('topic')!='publicTrade.'+symbol:return []
    data=msg.get('data')
    if not isinstance(data,list) or len(data)>1024:raise ValueError('invalid trade batch')
    result=[]
    for d in data:
        if not isinstance(d,dict) or d.get('s')!=symbol:raise ValueError('symbol mismatch')
        if d.get('BT') is True or d.get('RPI') is True:continue
        if d.get('S') not in ('Buy','Sell') or not isinstance(d.get('i'),str):raise ValueError('invalid trade side or id')
        result.append(row(d['i'],d.get('T'),1 if d['S']=='Buy' else -1,d.get('p'),d.get('v')))
    return result

class Flow:
    def __init__(self,opened_at,limit=8192):
        self.opened_at=opened_at;self.limit=limit;self.rows=deque();self.ids=set()
        self.first=None;self.last=None;self.state='connecting';self.cached=None;self.cached_at=-1.;self.cached_sign=None
    def reset(self):
        self.rows.clear();self.ids.clear();self.first=self.last=None;self.cached=None
    def ingest(self,rows,wall,mono):
        if self.last is not None and mono-self.last>1:self.reset()
        while self.rows and self.rows[0][0]<mono-4.1:
            old=self.rows.popleft();self.ids.discard(old[1])
        for key,at,side,usd in rows:
            if key in self.ids or at<self.opened_at:continue
            if not -250<=wall-at<=750:
                self.reset();self.state='stale';return
            if len(self.rows)>=self.limit:
                self.reset();self.state='overflow';return
            self.rows.append((mono,key,side,usd));self.ids.add(key)
            if self.first is None:self.first=mono
            self.last=mono
        if self.last is not None:self.state='collecting'
    def snapshot(self,mono,sign):
        result={'status':self.state}
        if self.state!='collecting':return result
        if self.first is None or mono-self.first<4 or self.last is None or mono-self.last>.6:
            result['status']='warming_or_stale';return result
        if self.cached is not None and self.cached_sign==sign and 0<=mono-self.cached_at<.1:return dict(self.cached)
        prev=[r for r in self.rows if mono-4<=r[0]<mono-2]
        recent=[r for r in self.rows if mono-2<=r[0]<=mono]
        def stats(part):
            total=sum(r[3] for r in part)
            delta=sum(r[2]*r[3] for r in part)
            return total,delta/total if total else 0.
        a,da=stats(prev);b,db=stats(recent)
        result.update(previous_usd=a,recent_usd=b,previous_delta_pct=100*da,recent_delta_pct=100*db,previous_events=len(prev),recent_events=len(recent))
        if min(len(prev),len(recent))<5 or min(a,b)<1000:
            result['status']='insufficient'
            self.cached=dict(result);self.cached_at=mono;self.cached_sign=sign
            return result
        result.update(status='ready',pace_ratio=b/a,opposite_flow=sign*da>=.20 and sign*db<=-.25 and b>=.5*a)
        self.cached=dict(result);self.cached_at=mono;self.cached_sign=sign
        return result

def should_exit(snapshot,position,quote,peak,elapsed_ms):
    if snapshot.get('status')!='ready' or not snapshot.get('opposite_flow') or elapsed_ms<5000:return False
    sign=position['sign'];entry=position['entry']
    return sign*(peak-quote)/entry>=.0015 and sign*(quote/entry-1)<=.001

async def collect(exchange,symbol,flow):
    ws=None
    try:
        url=f'wss://fstream.binance.com/market/ws/{symbol.lower()}@aggTrade' if exchange=='binance' else 'wss://stream.bybit.com/v5/public/linear'
        ws=await connect(url,2)
        if exchange=='bybit':await ws.send(json.dumps({'op':'subscribe','args':['publicTrade.'+symbol]}))
        flow.state='waiting'
        while True:
            msg=json.loads(await asyncio.wait_for(ws.recv(),timeout=4))
            if isinstance(msg,dict) and (msg.get('success') is False or 'code' in msg and 'msg' in msg):raise ValueError('subscription rejected')
            flow.ingest(parse_trades(exchange,symbol,msg),int(time.time()*1000),time.monotonic())
            await asyncio.sleep(0)
    except asyncio.CancelledError:raise
    except Exception as exc:
        flow.reset();flow.state='unavailable_'+type(exc).__name__
    finally:
        if ws is not None:
            try:await ws.close()
            except Exception:pass
