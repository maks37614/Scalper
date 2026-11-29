"""Binance USD-M universe; rolling completed-minute quote turnover, not 24h/1440."""
import math
from collections import deque

MIN_24H=100_000_000
MIN_AV=100_000
TICKER_TTL=45_000

def ticker_volumes(rows):
    if not isinstance(rows,list):raise ValueError('invalid ticker list')
    values={}
    for row in rows:
        try:
            symbol=row['symbol'];usd=float(row['quoteVolume'])
            if isinstance(symbol,str) and math.isfinite(usd) and usd>=0:values[symbol]=usd
        except (KeyError,TypeError,ValueError,OverflowError):continue
    if not values:raise ValueError('empty ticker list')
    return values

def volume_trade(msg,allowed):
    try:
        if msg.get('e')!='aggTrade' or msg['s'] not in allowed:return None
        at=msg['T'];event=msg['a'];price=float(msg['p']);qty=float(msg['q'])
        usd=price*qty
        if type(at) is not int or type(event) is not int or not 0<price<=1e12 or not 0<usd<=1e13 or not math.isfinite(usd):return None
        return msg['s'],at,event,usd
    except (AttributeError,KeyError,TypeError,ValueError,OverflowError):return None

class MinuteVolume:
    """Completed exchange-time second buckets; current partial second excluded."""
    def __init__(self):
        self.rows=deque();self.cached_end=None;self.cached_value=None;self.started=None;self.last_at=None;self.last_id=None
    def reset(self):
        self.rows.clear();self.cached_end=None;self.cached_value=None;self.started=None;self.last_at=None;self.last_id=None
    def push(self,at,event,usd,now):
        if self.last_id is not None and event<=self.last_id:return
        if not 0<=now-at<=1500:
            if self.last_at is None or at>self.last_at:self.reset()
            return
        if self.last_at is not None and (at<self.last_at or at-self.last_at>10000):
            if at<self.last_at:return
            self.reset()
        if self.started is None:self.started=at
        self.last_at=at;self.last_id=event
        sec=at//1000
        if self.cached_end is not None and sec<self.cached_end:self.cached_end=None
        if self.rows and self.rows[-1][0]==sec:self.rows[-1][1]+=usd
        else:
            self.rows.append([sec,usd])
        while self.rows and self.rows[0][0]<sec-60:
            self.rows.popleft()
    def value(self,now):
        end=now//1000
        if self.started is None or self.started>end*1000-60000 or not 0<=now-self.last_at<=1500:return None
        # The current wall second may be ahead of the last trade's second.
        # Sum only the bounded 60 completed seconds at query time.
        if self.cached_end!=end:
            self.cached_value=math.fsum(r[1] for r in self.rows if end-60<=r[0]<end);self.cached_end=end
        return self.cached_value

class Universe:
    def __init__(self):
        self.volumes={};self.ticker_at=None;self.minutes={}
    def update(self,rows,now):
        self.volumes=ticker_volumes(rows);self.ticker_at=now
    def daily(self,symbol,now):
        if self.ticker_at is None or not 0<=now-self.ticker_at<=TICKER_TTL:return None
        return self.volumes.get(symbol)
    def record(self,symbol,at,event,usd,now):
        minute=self.minutes.get(symbol)
        if minute is None:minute=self.minutes[symbol]=MinuteVolume()
        minute.push(at,event,usd,now)
    def clear(self,symbol):
        self.minutes.pop(symbol,None)
    def evidence(self,symbol,now):
        day=self.daily(symbol,now)
        if day is None or day<MIN_24H:return None
        minute=self.minutes.get(symbol)
        av=minute.value(now) if minute else None
        if av is None or av<MIN_AV:return None
        return dict(version=1,volume_24h=day,av_1m=av,ticker_at=self.ticker_at,at=now)

def admitted(signal,now):
    if signal.get('exchange')!='binance':return False
    u=signal.get('universe')
    if not isinstance(u,dict) or u.get('version')!=1:return False
    for k,minimum in (('volume_24h',MIN_24H),('av_1m',MIN_AV)):
        v=u.get(k)
        if type(v) not in (float,int) or not math.isfinite(v) or v<minimum:return False
    return (type(u.get('ticker_at')) is int and 0<=now-u['ticker_at']<=TICKER_TTL
            and type(u.get('at')) is int and 0<=now-u['at']<=1500)
