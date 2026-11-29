"""Independent public USDT perpetual trade scanner, paper candidates only."""
import asyncio
import json
import math
import os
import re
import tempfile
import time
import urllib.request
from urllib.parse import urlencode
from collections import deque
from pathlib import Path
from signal_diagnostics import first_seen,key as signal_key
from fast_impulse import shock_window,live_candidate
from activity_profile import profile,qualifies
from micro_impulse import MicroTape
from impulse_context import context
from impulse_quality import assess as assess_quality, still_valid, REASONS as QUALITY_REASONS
from market_universe import Universe,volume_trade,MIN_24H,TICKER_TTL
from entry_trade_match import CandidateTape,publish_tape,MAX_ROWS
from rejection_audit import RejectionAudit
from feed_watchdog import FeedWatchdog
from entry_score import selection_key
from adaptive_stop import local_pivot
from relative_market import context as relative_market_context
from websockets.exceptions import WebSocketException
import websockets

NOW=lambda:int(time.time()*1000)
SYMBOL=re.compile(r'[A-Z0-9]{1,32}USDT\Z')
CAP=2048
SHARD=80
MAX_SIGNALS=25
MICRO=os.getenv('SCALPER_MICRO','0')=='1'
QUALITY=os.getenv('SCALPER_QUALITY','0')=='1'
BINANCE_ONLY=os.getenv('SCALPER_BINANCE_UNIVERSE','0')=='1'
URLS={'binance':'wss://fstream.binance.com/market/ws','bybit':'wss://stream.bybit.com/v5/public/linear'}

def catalog_rows(exchange,rows):
    if not isinstance(rows,list):raise ValueError('invalid catalog')
    out=set()
    for r in rows:
        if not isinstance(r,dict):continue
        s=r.get('symbol')
        if not isinstance(s,str) or not SYMBOL.fullmatch(s):continue
        if exchange=='binance':
            ok=r.get('status')=='TRADING' and r.get('contractType')=='PERPETUAL' and r.get('quoteAsset')=='USDT'
        else:
            ok=r.get('status')=='Trading' and r.get('contractType')=='LinearPerpetual' and r.get('settleCoin')=='USDT'
        if ok:out.add(s)
    return out

def get_json(url):
    req=urllib.request.Request(url,headers={'User-Agent':'h00k-paper-scanner/1'})
    with urllib.request.urlopen(req,timeout=8) as response:
        raw=response.read(4*1024*1024+1)
    if len(raw)>4*1024*1024:raise ValueError('catalog too large')
    return json.loads(raw)

def catalog(exchange):
    if exchange=='binance':
        out=catalog_rows(exchange,get_json('https://fapi.binance.com/fapi/v1/exchangeInfo')['symbols'])
    else:
        out=set();cursor='';seen=set()
        for _ in range(12):
            data=get_json('https://api.bybit.com/v5/market/instruments-info?'+urlencode(dict(category='linear',limit=500,cursor=cursor)))
            if data.get('retCode')!=0:raise ValueError('bybit catalog error')
            result=data['result'];out.update(catalog_rows(exchange,result['list']))
            cursor=result.get('nextPageCursor') or ''
            if not cursor:break
            if cursor in seen:raise ValueError('repeated cursor')
            seen.add(cursor)
        else:raise ValueError('catalog page limit')
    if not 1<=len(out)<=CAP:raise ValueError('catalog outside capacity')
    return sorted(out)

def trade_rows(exchange,msg,allowed):
    """Only actual public trade packets; Binance counts aggregate events."""
    if not isinstance(msg,dict):return
    if exchange=='binance':
        if msg.get('e')!='aggTrade':return
        raw=[msg]
    else:
        if not str(msg.get('topic','')).startswith('publicTrade.') or not isinstance(msg.get('data'),list):return
        raw=msg['data']
        if len(raw)>1024:raise ValueError('oversize trade packet')
    for r in raw:
        try:
            s=r['s']
            if s not in allowed:continue
            at=r['T'];price=float(r['p'])
            if exchange=='binance':
                if r.get('st',1)!=1 or type(r.get('m')) is not bool:continue
                size=float(r.get('nq',r['q']));sign=-1 if r['m'] else 1;event=r['a']
                if type(event) is not int:continue
            else:
                if r.get('S') not in ('Buy','Sell') or r.get('BT') is True or r.get('RPI') is True:continue
                size=float(r['v']);sign=1 if r['S']=='Buy' else -1;event=r['i']
                if not isinstance(event,str) or not 1<=len(event)<=100:continue
            usd=price*size
            if type(at) is not int or not 0<price<=1e12 or not 0<usd<=1e13 or not math.isfinite(usd):continue
            yield s,at,price,usd,sign,event
        except (KeyError,TypeError,ValueError,OverflowError):continue

class Tape:
    # One bucket per observed second: [second, first, last, low, high, buy, sell, count, last_at].
    def __init__(self,quality=False):
        self.quality=quality;self.quality_rejection=None;self.rejected_context=None
        self.rows=deque(maxlen=61);self.last_at=0;self.last_id=None;self.started=0;self.last_signal=0
        self.micro=MicroTape() if MICRO or quality else None
        self.recent_trades=deque(maxlen=MAX_ROWS) if quality else None

    def push(self,at,price,usd,sign,event,now,exchange,symbol,allow_signal=True):
        self.quality_rejection=None;self.rejected_context=None
        if not 0<=now-at<=1500:return None
        if exchange=='binance' and self.last_id is not None and event<=self.last_id:return None
        if event==self.last_id:return None
        if at<self.last_at:return None
        if self.last_at and at-self.last_at>10000:
            self.rows.clear();self.started=0
            if self.micro is not None:self.micro.rows.clear()
            if self.recent_trades is not None:self.recent_trades.clear()
        if not self.started:self.started=at
        self.last_at=at;self.last_id=event
        if self.recent_trades is not None and exchange=='binance':
            self.recent_trades.append((at,event,price,usd,sign))
            while self.recent_trades and self.recent_trades[0][0]<at-1000:self.recent_trades.popleft()
        second=at//1000;candidate=None
        if not self.rows or self.rows[-1][0]!=second:
            # Evaluate completed seconds only; no future trades enter the features.
            if allow_signal and self.rows and self.rows[-1][0]==second-1:
                candidate=self.detect(second,now,exchange,symbol)
            self.rows.append([second,price,price,price,price,0.,0.,0,at])
        r=self.rows[-1]
        r[2]=price;r[3]=min(r[3],price);r[4]=max(r[4],price)
        r[5 if sign==1 else 6]+=usd;r[7]+=1;r[8]=at
        while self.rows and self.rows[0][0]<second-60:self.rows.popleft()
        if allow_signal and candidate is None and now-self.last_signal>=15000:
            w=shock_window(r,self.rows[-2] if len(self.rows)>1 else None,at)
            if w is not None:
                candidate=self.make_signal(w,at,now,exchange,symbol,price,'shock_1s')
                candidate['shock_window']=w
        if self.micro is not None:
            evidence=self.micro.push(at,price,usd,sign,allow_signal and MICRO and candidate is None and now-self.last_signal>=15000)
            if evidence is not None:
                candidate=self.make_signal(evidence,at,now,exchange,symbol,price,'micro_'+str(evidence['window_ms'])+'ms')
                candidate['micro_window']=evidence
        if candidate is not None:
            candidate['impulse_context']=context(self.rows,at,price,candidate['direction'])
            if self.quality:
                quality,vol=assess_quality(candidate,self.rows,self.micro.rows,at,price)
                if not quality['accepted']:
                    self.quality_rejection=quality['reason']
                    self.rejected_context=dict(direction=candidate['direction'],route=candidate['scanner_route'],**{k:quality[k] for k in ('progress_pct','move_floor_pct','delta_pct','pace_ratio','adaptive_threshold','early_relaxation_used') if k in quality})
                    # Retry only after a short bounded pause instead of blocking a fresh impulse for 15s.
                    self.last_signal=now-14500;return None
                candidate.update(quality=quality,volatility=vol,scanner_rank=quality['flow_score']['score'],window_reference_price=candidate['price'],price=price)
                pivot=local_pivot(self.rows,at,1 if candidate['direction']=='up' else -1)
                if pivot is not None:candidate['stop_pivot']=pivot
        return candidate

    def make_signal(self,w,at,now,exchange,symbol,price,route):
        direction='up' if w['movePct']>0 else 'down'
        rank=min(1000.,abs(w['movePct'])*100)+min(100.,w['usd']/1000)+abs(w['deltaPct'])/10
        self.last_signal=now
        return dict(exchange=exchange,symbol=symbol,direction=direction,signal_at=at,decision_at=now,price=price,scanner_rank=round(rank,4),scanner_route=route,source='independent_market_v1')

    @staticmethod
    def window(rows):
        buy=sum(r[5] for r in rows);sell=sum(r[6] for r in rows);usd=buy+sell
        return dict(usd=usd,events=sum(r[7] for r in rows),deltaPct=100*(buy-sell)/usd,movePct=100*(rows[-1][2]/rows[0][1]-1))

    def detect(self,end,now,exchange,symbol):
        if now-self.last_signal<15000:return None
        rows=[r for r in self.rows if end-60<=r[0]<end]
        if not rows:return None
        last=rows[-1];at=last[8]
        if not 0<=now-at<=1500:return None
        recent=[r for r in rows if r[0]>=end-5]
        fifteen=[r for r in rows if r[0]>=end-15]
        prior=[r for r in rows if r[0]<end-15]
        five=self.window(recent)
        if len(recent)<3 or len(fifteen)<6 or len(prior)<12 or end*1000-self.started<59000:return None
        long=self.window(fifteen)
        # Avoid building a profile for a clearly nonqualifying window.
        if abs(five['movePct'])<.06 or abs(five['deltaPct'])<25 or five['usd']*12<15000 or five['events']<5:return None
        thresholds=profile(prior,end)
        if not qualifies(five,long,thresholds):return None
        result=self.make_signal(five,at,now,exchange,symbol,last[2],'flow_5s')
        result['activity_profile']=thresholds
        result['relative_acceleration']=five['usd']*12/thresholds['baseline']
        if long is not None:
            result['flow_windows']={'5':five,'15':long,'60':self.window(rows)}
        # Same non-overlapping completed 5s ranges as the adaptive stop expects.
        ranges=[]
        for start in range(end-60,end-15,5):
            part=[r for r in rows if start<=r[0]<start+5]
            if len(part)==5:ranges.append(100*(max(r[4] for r in part)/min(r[3] for r in part)-1))
        if len(ranges)>=7 and len(recent)==5:
            ranges.sort()
            value=dict(baselineWindows=len(ranges),medianRangePct=ranges[math.ceil(len(ranges)*.5)-1],p90RangePct=ranges[math.ceil(len(ranges)*.9)-1],recentRangePct=100*(max(r[4] for r in recent)/min(r[3] for r in recent)-1))
            if all(0<=v<=100 for k,v in value.items() if k!='baselineWindows'):result['volatility']=value
        return result

def publish(path,signals,status,meta,previous_seen=None):
    now=NOW();seen=first_seen(signals,previous_seen or {},now)
    doc=dict(bridge_at=now,bridge_status=status,source=meta,signals=signals,first_seen=seen)
    fd,name=tempfile.mkstemp(dir=path.parent,prefix='.scan-')
    try:
        with os.fdopen(fd,'w') as fh:json.dump(doc,fh,allow_nan=False,separators=(',',':'))
        os.chmod(name,0o644);os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)
    return seen

from hot_quote import select_hints

class Scanner:
    def __init__(self,binance_only=False):
        self.universe=Universe() if binance_only else None
        self.exchanges=('binance',) if binance_only else tuple(URLS)
        self.universe_counts={};self.universe_count_at=0
        self.catalogs={};self.shards={};self.tapes={};self.candidates={};self.entry_tapes={}
        self.changed=asyncio.Event()
        self.hints=[];self.hint_at=0
        self.stale_log_at={};self.rejection_audit=RejectionAudit();self.candidate_audit=RejectionAudit();self.audit_at=0
        self.watchdogs={};self.watchdog_reconnects=0;self.watchdog_stale_reconnects=0;self.watchdog_idle_reconnects=0;self.watchdog_mixed_reconnects=0
        self.quality_rejected={k:0 for k in QUALITY_REASONS};self.detected=0;self.micro_counts={100:0,250:0,500:0};self.stale_events=0;self.reconnects=0;self.catalog_errors=0

    def withdraw(self,key,reason,now,trade_at=None,price=None):
        prior=self.candidates.pop(key,None)
        self.entry_tapes.pop(key,None)
        if prior is not None:
            # One record per removed candidate, with the same identity as Trader.
            data=dict(event='candidate_removed',exchange=key[0],symbol=key[1],
                      direction=prior.get('direction'),signal_at=prior.get('signal_at'),
                      decision_at=prior.get('decision_at'),at=now,reason=reason)
            if trade_at is not None:data['trade_at']=trade_at
            ref=prior.get('price')
            if price is not None and isinstance(ref,(float,int)) and ref>0:
                data['signed_move_bps']=(1 if prior.get('direction')=='up' else -1)*10000*(price/ref-1)
            print(json.dumps(data,allow_nan=False),flush=True)
            self.changed.set()
        return prior

    def note_stale(self,scope,symbol,at,now,msg):
        self.stale_events+=1
        # Bound diagnostic output to one sample per shard per ten seconds.
        mono=time.monotonic()
        if scope in self.stale_log_at and mono-self.stale_log_at[scope]<10:return
        self.stale_log_at[scope]=mono
        data=dict(event='scanner_stale_sample',exchange=scope[0],shard=scope[1],
                  symbol=symbol,at=now,trade_at=at,trade_age_ms=now-at,
                  reason='future_trade' if at>now else 'late_trade',
                  stale_total=self.stale_events)
        publication=msg.get('E')
        if scope[0]=='binance' and type(publication) is int:
            data.update(event_age_ms=now-publication,publication_delay_ms=publication-at)
        print(json.dumps(data),flush=True)

    def clear(self,exchange,symbols):
        for s in symbols:
            now=NOW();self.tapes.pop((exchange,s),None);self.withdraw((exchange,s),'shard_reset',now)
            self.rejection_audit.invalidate((exchange,s),'shard_reset',now)
            self.candidate_audit.invalidate((exchange,s),'shard_reset',now)
            if self.universe is not None:self.universe.clear(s)
        self.changed.set()

    async def stream(self,exchange,symbols,index):
        scope=(exchange,index);allowed=set(symbols);delay=1
        while True:
            watchdog=None
            try:
                async with websockets.connect(URLS[exchange],open_timeout=8,close_timeout=.5,max_queue=8,max_size=1024*1024,ping_interval=15,ping_timeout=10) as ws:
                    topics=[s.lower()+'@aggTrade' if exchange=='binance' else 'publicTrade.'+s for s in symbols]
                    req=dict(method='SUBSCRIBE',params=topics,id=1) if exchange=='binance' else dict(op='subscribe',args=topics,req_id='1')
                    await ws.send(json.dumps(req))
                    ack=False;ping=time.monotonic();ack_deadline=ping+10
                    while True:
                        mono=time.monotonic()
                        if not ack and mono>=ack_deadline:raise TimeoutError('subscription acknowledgement')
                        if watchdog is not None and watchdog.reason(mono):raise TimeoutError('feed freshness watchdog')
                        if exchange=='bybit' and time.monotonic()-ping>=18:
                            await ws.send('{"op":"ping"}');ping=time.monotonic()
                        # Control frames must not extend the fresh-trade deadline.
                        deadline=ack_deadline if watchdog is None else (watchdog.last_fresh if watchdog.last_fresh is not None else watchdog.started)+12
                        if watchdog is not None and watchdog.streak>=32 and watchdog.stale_since is not None:
                            deadline=min(deadline,watchdog.stale_since+2)
                        # asyncio.timeout avoids creating a new recv task for every frame.
                        async with asyncio.timeout(max(.001,min(12,deadline-time.monotonic()))):
                            raw=await ws.recv()
                        msg=json.loads(raw)
                        if not isinstance(msg,dict):continue
                        if msg.get('success') is False or ('code' in msg and 'msg' in msg):raise ValueError('subscription rejected')
                        if (exchange=='binance' and msg.get('id')==1 and 'result' in msg and msg['result'] is None) or (exchange=='bybit' and msg.get('op')=='subscribe' and msg.get('success') is True):
                            if not ack:
                                ack=True;watchdog=FeedWatchdog(time.monotonic());self.watchdogs[scope]=watchdog
                                self.shards[scope]=(len(symbols),NOW());self.changed.set()
                        if not ack:continue
                        now=NOW()
                        observation=volume_trade(msg,allowed) if exchange=='binance' else None
                        if observation is not None:
                            vs,vat,vid,vusd=observation
                            watchdog.observe(now-vat,time.monotonic())
                            if self.universe is not None:self.universe.record(vs,vat,vid,vusd,now)
                            if 0<=now-vat<=1500:self.shards[scope]=(len(symbols),now)
                        for s,at,price,usd,sign,event in trade_rows(exchange,msg,allowed):
                            if observation is None:watchdog.observe(now-at,time.monotonic())
                            key=(exchange,s)
                            if not 0<=now-at<=1500:
                                self.note_stale(scope,s,at,now,msg)
                                self.rejection_audit.invalidate(key,'stale_trade',now)
                                self.candidate_audit.invalidate(key,'stale_trade',now)
                                # A newer skipped trade breaks continuity; do not keep its candidate.
                                tape=self.tapes.get(key)
                                if tape is not None and at>tape.last_at:
                                    self.tapes.pop(key,None);self.withdraw(key,'stale_trade',now,at,price)
                                continue
                            self.shards[scope]=(len(symbols),now)
                            self.rejection_audit.update(key,at,price,event,now)
                            self.candidate_audit.update(key,at,price,event,now)
                            universe_evidence=None
                            if self.universe is not None:
                                day=self.universe.daily(s,now)
                                if day is None or day<MIN_24H:
                                    self.tapes.pop(key,None);self.withdraw(key,'daily_volume_unavailable_or_low',now,at,price);continue
                                universe_evidence=self.universe.evidence(s,now)
                            tape=self.tapes.get(key)
                            if tape is None:tape=self.tapes[key]=Tape(QUALITY)
                            candidate=tape.push(at,price,usd,sign,event,now,exchange,s,self.universe is None or universe_evidence is not None)
                            if tape.quality_rejection:
                                self.quality_rejected[tape.quality_rejection]+=1
                                ctx=tape.rejected_context
                                if ctx is not None:self.rejection_audit.start(key,tape.quality_rejection,1 if ctx['direction']=='up' else -1,at,price,now,event,ctx)
                                self.withdraw(key,'quality_'+tape.quality_rejection,now,at,price)
                            prior=self.candidates.get(key)
                            if QUALITY and prior and at>=prior['signal_at'] and at==tape.last_at and event==tape.last_id:
                                withdrawn=still_valid(prior,tape,at,price)
                                if withdrawn:
                                    self.withdraw(key,withdrawn,now,at,price);self.quality_rejected[withdrawn]+=1
                            if candidate:
                                if key in self.candidates:self.withdraw(key,'replaced',now,at,price)
                                if QUALITY and exchange=='binance':
                                    active=CandidateTape(candidate);active.rows.extend(tape.recent_trades or ())
                                    self.entry_tapes[key]=active
                                if universe_evidence is not None:candidate['universe']=universe_evidence
                                if QUALITY:
                                    q=candidate['quality'];ctx={k:q[k] for k in ('flow_score','progress_pct','move_floor_pct','delta_pct','pace_ratio','early_relaxation_used') if k in q}
                                    market=relative_market_context(self.tapes,exchange,s,at,1 if candidate['direction']=='up' else -1)
                                    candidate['quality']['relative_market']=market
                                    ctx['relative_market']=market
                                    ctx['route']=candidate['scanner_route']
                                    self.candidate_audit.start(key,'scanner_accepted',1 if candidate['direction']=='up' else -1,at,price,now,event,ctx,signal_key(candidate))
                                self.detected+=1
                                if 'micro_window' in candidate:self.micro_counts[candidate['micro_window']['window_ms']]+=1
                                self.candidates[key]=candidate
                                self.changed.set()
                            active=self.entry_tapes.get(key)
                            if active is not None and key in self.candidates and at==tape.last_at and event==tape.last_id:
                                active.push(at,event,price,usd,sign)
                            elif key not in self.candidates:self.entry_tapes.pop(key,None)
                        if watchdog.stable(time.monotonic()):delay=1
                        # Yield even while the websocket queue is continuously full.
                        await asyncio.sleep(0)
            except asyncio.CancelledError:raise
            except (OSError,ValueError,TypeError,TimeoutError,WebSocketException) as exc:
                self.reconnects+=1
                mono=time.monotonic()
                reason=watchdog.reason(mono) if watchdog is not None and isinstance(exc,TimeoutError) else None
                if reason:
                    self.watchdog_reconnects+=1
                    if reason=='stale_burst':self.watchdog_stale_reconnects+=1
                    elif reason=='mixed_stale':self.watchdog_mixed_reconnects+=1
                    else:self.watchdog_idle_reconnects+=1
                    print(json.dumps(dict(event='scanner_watchdog_reconnect',exchange=exchange,shard=index,reason=reason,backoff_seconds=delay,**watchdog.snapshot(mono))),flush=True)
                print(json.dumps(dict(event='scanner_reconnect',exchange=exchange,shard=index,error=type(exc).__name__,backoff_seconds=delay)),flush=True)
            finally:
                self.watchdogs.pop(scope,None);self.shards.pop(scope,None);self.clear(exchange,symbols)
            await asyncio.sleep(delay);delay=min(30,delay*2)

    async def exchange(self,exchange):
        tasks=[];previous=None
        try:
            while True:
                try:
                    symbols=await asyncio.to_thread(catalog,exchange)
                    if symbols!=previous:
                        for t in tasks:t.cancel()
                        await asyncio.gather(*tasks,return_exceptions=True);tasks=[]
                        previous=symbols;self.catalogs[exchange]=len(symbols)
                        for i in range(0,len(symbols),SHARD):
                            tasks.append(asyncio.create_task(self.stream(exchange,symbols[i:i+SHARD],i//SHARD)))
                            await asyncio.sleep(.15)
                    done,_=await asyncio.wait(tasks,timeout=600,return_when=asyncio.FIRST_COMPLETED)
                    if done:
                        for task in done:task.result()
                        raise RuntimeError('market shard stopped')
                except asyncio.CancelledError:raise
                except (OSError,ValueError,TypeError,KeyError,TimeoutError) as exc:
                    self.catalog_errors+=1
                    print(json.dumps(dict(event='scanner_catalog_error',exchange=exchange,error=type(exc).__name__)),flush=True)
                    await asyncio.sleep(30)
        finally:
            for t in tasks:t.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)

    async def refresh_universe(self):
        while True:
            try:
                rows=await asyncio.to_thread(get_json,'https://fapi.binance.com/fapi/v1/ticker/24hr')
                self.universe.update(rows,NOW());self.changed.set()
            except (OSError,ValueError,TypeError,KeyError,TimeoutError) as exc:
                self.catalog_errors+=1
                print(json.dumps(dict(event='universe_refresh_error',error=type(exc).__name__)),flush=True)
            await asyncio.sleep(15)

    def snapshot(self,now):
        if now-self.audit_at>=1000:
            self.rejection_audit.expire(now);self.candidate_audit.expire(now);self.audit_at=now
        for k,s in list(self.candidates.items()):
            if not live_candidate(s,now):self.withdraw(k,'expired',now)
            elif self.universe is not None and self.universe.evidence(k[1],now) is None:self.withdraw(k,'universe_unavailable_or_low',now)
        for k in list(self.entry_tapes):
            if k not in self.candidates:self.entry_tapes.pop(k,None)
        ordered=sorted(self.candidates.values(),key=lambda s:selection_key(s,now,quality=QUALITY),reverse=True)
        signals=ordered[:MAX_SIGNALS]
        # Bound snapshot bytes including the extra quality windows.
        while len(json.dumps(signals,separators=(',',':')).encode())>48000:signals.pop()
        meta=dict(kind='independent_market_v1',detected=self.detected,overflow=max(0,len(ordered)-len(signals)),reconnects=self.reconnects,catalog_errors=self.catalog_errors,stale_events=self.stale_events,exported=len(signals))
        meta.update(quality_enabled=int(QUALITY),quality_rejected=sum(self.quality_rejected.values()),quality_reasons=self.quality_rejected.copy(),micro_enabled=int(MICRO),micro_100=self.micro_counts[100],micro_250=self.micro_counts[250],micro_500=self.micro_counts[500])
        if self.universe is not None:
            if now-self.universe_count_at>=1000:
                self.universe_count_at=now
                tracked=self.universe.minutes
                self.universe_counts=dict(universe_daily=sum((self.universe.daily(s,now) or 0)>=MIN_24H for s in tracked),universe_eligible=sum(self.universe.evidence(s,now) is not None for s in tracked))
            meta.update(self.universe_counts,binance_universe=1,universe_ticker_at=self.universe.ticker_at or 0)
        for e in self.exchanges:
            meta[e+'_catalog']=self.catalogs.get(e,0)
            meta[e+'_subscribed']=sum(n for (exchange,_),(n,at) in self.shards.items() if exchange==e and 0<=now-at<=15000)
            meta[e+'_fresh']=sum(1 for (exchange,_),t in self.tapes.items() if exchange==e and 0<=now-t.last_at<=60000)
        mono=time.monotonic()
        meta.update(watchdog_reconnects=self.watchdog_reconnects,watchdog_stale_reconnects=self.watchdog_stale_reconnects,watchdog_idle_reconnects=self.watchdog_idle_reconnects,watchdog_mixed_reconnects=self.watchdog_mixed_reconnects,
                    watchdog_shards={f'{e}:{i}':w.snapshot(mono) for (e,i),w in self.watchdogs.items()})
        meta.update(audit_started=self.rejection_audit.started,audit_finished=self.rejection_audit.finished,audit_skipped=self.rejection_audit.skipped,audit_active=self.rejection_audit.count)
        meta.update(candidate_audit_started=self.candidate_audit.started,candidate_audit_finished=self.candidate_audit.finished,candidate_audit_skipped=self.candidate_audit.skipped,candidate_audit_active=self.candidate_audit.count)
        if now-self.hint_at>=200:
            allowed=(lambda s:self.universe.evidence(s,now) is not None) if self.universe is not None else None
            self.hints=select_hints(self.tapes,now,allowed);self.hint_at=now
        meta['binance_hot_hints']=self.hints
        if self.hints:meta['binance_hot_hint']=self.hints[0]
        status='ok' if any(meta[e+'_subscribed'] for e in self.exchanges) else 'starting'
        if self.universe is not None and (self.universe.ticker_at is None or not 0<=now-self.universe.ticker_at<=TICKER_TTL):status='starting'
        return signals if status=='ok' else [],status,meta

async def main():
    path=Path(os.getenv('SIGNALS_FILE','/signals/signals.json'));scanner=Scanner(BINANCE_ONLY)
    path.parent.mkdir(parents=True,exist_ok=True)
    publish(path,[],'starting',dict(kind='independent_market_v1'))
    tasks=[asyncio.create_task(scanner.exchange(e)) for e in scanner.exchanges]
    if scanner.universe is not None:tasks.append(asyncio.create_task(scanner.refresh_universe()))
    last=0;previous=None;seen={};tape_last=0.;tape_signature=None
    tape_path=path.with_name('entry_tape.json')
    if QUALITY:publish_tape(tape_path,[],{},NOW())
    try:
        while True:
            scanner.changed.clear()
            signals,status,meta=scanner.snapshot(NOW())
            signature=(status,tuple((s['exchange'],s['symbol'],s['signal_at']) for s in signals),tuple(meta.get('binance_hot_hints',())),meta.get('binance_subscribed',0),meta.get('bybit_subscribed',0))
            if signature!=previous or time.monotonic()-last>=.8:
                seen=publish(path,signals,status,meta,seen);previous=signature;last=time.monotonic()
            if QUALITY and time.monotonic()-tape_last>=.05:
                sig=tuple((t.identity,t.rows[-1][1] if t.rows else None) for s in signals if (t:=scanner.entry_tapes.get((s['exchange'],s['symbol']))) is not None)
                if sig!=tape_signature or (sig and time.monotonic()-tape_last>=.2):
                    publish_tape(tape_path,signals,scanner.entry_tapes,NOW());tape_signature=sig;tape_last=time.monotonic()
            # Wake immediately on a new candidate, with a 20ms minimum interval
            # to coalesce bursts and bound file writes. Idle heartbeat is unchanged.
            await asyncio.sleep(.02)
            try:await asyncio.wait_for(scanner.changed.wait(),timeout=.08)
            except TimeoutError:pass
            for task in tasks:
                if task.done():task.result();raise RuntimeError('exchange task stopped')
    finally:
        for task in tasks:task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)

if __name__=='__main__':asyncio.run(main())
