"""Bounded pre-subscribed Binance public sockets; exclusive handoff to paper session."""
import asyncio
import json
import re
from collections import deque
import time
from websockets.protocol import State
from quote_entry import close_socket


HOT_LIMIT=4
SYMBOL=re.compile(r'[A-Z0-9]{1,32}USDT\Z')

def early_activity(tape,now):
    """Prewarm-only evidence from two completed, non-overlapping 500ms windows."""
    if not 0<=now-tape.last_at<=500:return None
    micro=getattr(tape,'micro',None)
    if micro is None:return None
    end=tape.last_at//50
    rows=micro.rows
    recent=[r for r in rows if end-10<=r[0]<end]
    prior=[r for r in rows if end-20<=r[0]<end-10]
    if len(recent)<5 or len(prior)<5 or recent[-1][0]!=end-1 or prior[-1][0]!=end-11:return None
    if recent[0][0]>end-9 or prior[0][0]>end-19:return None
    buy=sum(r[3] for r in recent);sell=sum(r[4] for r in recent);usd=buy+sell
    baseline=sum(r[3]+r[4] for r in prior)
    n=sum(r[5] for r in recent);old_n=sum(r[5] for r in prior)
    if usd<3000 or baseline<=0 or n<4 or old_n<3:return None
    pace=usd/max(1000.,baseline);speed=n/old_n
    delta=100*(buy-sell)/usd;move=100*(recent[-1][2]/prior[-1][2]-1)
    if pace<2 or speed<1.25 or abs(delta)<50 or abs(move)<.03 or delta*move<=0:return None
    return dict(pace=pace,delta=delta,move=move,score=min(60.,pace*8)+min(35.,abs(delta)*.35)+min(50.,abs(move)*100))


def select_hints(tapes,now,eligible=None,limit=HOT_LIMIT):
    ranked=[]
    for (exchange,symbol),tape in tapes.items():
        if exchange!='binance' or not 0<=now-tape.last_at<=1000:continue
        if eligible is not None and not eligible(symbol):continue
        rows=[r for r in list(tape.rows)[-3:] if now//1000-2<=r[0]<=now//1000]
        if not rows:continue
        usd=sum(r[5]+r[6] for r in rows)
        count=sum(r[7] for r in rows)
        if usd<2000 or count<3:continue
        move=abs(rows[-1][2]/rows[0][1]-1)*100
        early=early_activity(tape,now)
        if move<.04 and usd<10000 and early is None:continue
        # Favor observed price activity over habitual large turnover.
        score=min(100.,usd/2000)+2*min(100.,move*100)+(early['score'] if early else 0.)
        ranked.append((score,tape.last_at,symbol))
    return [r[2] for r in sorted(ranked,reverse=True)[:max(0,min(HOT_LIMIT,limit))]]

def select_hint(tapes,now):
    hints=select_hints(tapes,now,limit=1)
    return hints[0] if hints else None


class HotQuote:
    def __init__(self,connector,depth=False):
        self.connector=connector
        self.depth=depth
        self.task=None
        self.slot=None
        self.changed_at=0.
        self.symbol=None

    def update(self,symbol):
        now=time.monotonic()
        if self.task is not None and not self.task.done():
            if symbol==self.symbol or now-self.changed_at<10:return
            self.task.cancel()
            return
        if symbol is None or now-self.changed_at<2:return
        self.changed_at=now;self.symbol=symbol
        self.task=asyncio.create_task(self._run(symbol))

    async def _run(self,symbol):
        ws=None
        slot=None
        stream='depth20@100ms' if self.depth else 'bookTicker'
        try:
            ws=await self.connector(f'wss://fstream.binance.com/public/ws/{symbol.lower()}@{stream}',3)
            slot=dict(ws=ws,symbol=symbol,leased=False,received=None,depth_seed=deque(maxlen=2))
            self.slot=slot
            expected='depthUpdate' if self.depth else 'bookTicker'
            while True:
                msg=json.loads(await asyncio.wait_for(ws.recv(),timeout=5))
                if isinstance(msg,dict) and msg.get('e')==expected and msg.get('s')==symbol:
                    slot['received']=time.monotonic()
                    if self.depth:
                        history=slot['depth_seed']
                        if history and (msg.get('pu')!=history[-1].get('u') or type(msg.get('u')) is not int or type(history[-1].get('u')) is not int or msg['u']<=history[-1]['u']):history.clear()
                        history.append(msg)
                await asyncio.sleep(0)
        except asyncio.CancelledError:raise
        except Exception:
            # Regular warm/cold route remains available.
            pass
        finally:
            if self.slot is slot:self.slot=None
            if ws is not None and (slot is None or not slot['leased']):
                await close_socket(ws)

    def ready(self):
        slot=self.slot
        return bool(slot and slot['ws'].state is State.OPEN and slot['received'] is not None and 0<=time.monotonic()-slot['received']<=1)

    async def take(self,symbol,with_seed=False):
        slot=self.slot
        if not self.ready() or slot['symbol']!=symbol:return None
        # recv cancellation is safe in websockets. Wait for the sole reader to
        # exit before passing ownership; no cached quote is used for entry.
        slot['leased']=True;self.slot=None
        self.task.cancel()
        ws=slot['ws'];seed=list(slot['depth_seed']) if with_seed and slot['depth_seed'] else None
        try:
            await asyncio.gather(self.task,return_exceptions=True)
        except BaseException:
            await close_socket(ws)
            raise
        return (ws,seed) if with_seed else ws

    async def stop(self):
        if self.task is not None:
            self.task.cancel()
            await asyncio.gather(self.task,return_exceptions=True)


class HotPool:
    """Keep independent readers bounded; never share a leased socket."""
    def __init__(self,connector,depth=False,limit=HOT_LIMIT):
        self.connector=connector;self.depth=depth
        self.limit=max(1,min(HOT_LIMIT,limit));self.slots={}
        self.closed=False

    def update(self,symbols):
        if self.closed:return
        if isinstance(symbols,str):symbols=[symbols]
        if not isinstance(symbols,(list,tuple)):symbols=[]
        desired=list(dict.fromkeys(s for s in symbols if isinstance(s,str) and SYMBOL.fullmatch(s)))[:self.limit]
        now=time.monotonic()
        # Retain a healthy subscription for at least ten seconds to avoid churn.
        # A completed reader is retired immediately when no longer desired.
        for s,h in list(self.slots.items()):
            if s not in desired and h.task is not None and not h.task.done():
                if now-h.changed_at>=10:h.task.cancel()
            if s not in desired and (h.task is None or h.task.done()):
                self.slots.pop(s,None)
        # A cancelled reader still occupies a slot until its close completes.
        for s in desired:
            if s in self.slots:self.slots[s].update(s)
            elif len(self.slots)<self.limit:
                h=HotQuote(self.connector,self.depth);self.slots[s]=h;h.update(s)

    def ready_symbols(self):
        return sorted(s for s,h in self.slots.items() if h.ready())

    async def take(self,symbol,with_seed=False):
        h=self.slots.get(symbol)
        if h is None:return None
        return await h.take(symbol,with_seed)

    async def stop(self):
        self.closed=True
        await asyncio.gather(*(h.stop() for h in self.slots.values()))
        self.slots.clear()
