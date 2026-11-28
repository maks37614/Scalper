"""Limited displayed depth, no hidden-liquidity or real-fill claims."""
import math
from decimal import Decimal, InvalidOperation

def levels(raw,limit,delta=False):
    if not isinstance(raw,list) or len(raw)>2*limit:raise ValueError('bad depth size')
    out={}
    for item in raw:
        if not isinstance(item,list) or len(item)!=2:raise ValueError('bad level')
        try:p,q=map(Decimal,item)
        except (InvalidOperation,TypeError,ValueError):raise ValueError('bad number')
        if not p.is_finite() or not q.is_finite() or not 0<p<=Decimal('1e12') or not 0<=q<=Decimal('1e18') or (q==0 and not delta) or p in out:raise ValueError('bad level value')
        if not math.isfinite(float(p*q)):raise ValueError('bad notional')
        out[p]=q
    return out

class DepthBook:
    def __init__(self,exchange,symbol):
        if exchange not in ('binance','bybit'):raise ValueError('unknown exchange')
        self.exchange=exchange;self.symbol=symbol
        self.limit=20 if exchange=='binance' else 50
        self.bids={};self.asks={};self.seq=None;self.at=None;self.transaction_at=None;self._sides={}
    def update(self,msg):
        if not isinstance(msg,dict):return None
        if self.exchange=='binance':
            if msg.get('e')!='depthUpdate' or msg.get('s')!=self.symbol:return None
            at,u=msg.get('E'),msg.get('u')
            if self.seq is not None and msg.get('pu')!=self.seq:raise ValueError('depth sequence gap')
            bids=levels(msg.get('b'),self.limit);asks=levels(msg.get('a'),self.limit)
        else:
            if msg.get('topic')!='orderbook.50.'+self.symbol:return None
            data=msg.get('data')
            if not isinstance(data,dict) or data.get('s')!=self.symbol:raise ValueError('depth symbol mismatch')
            at,u=msg.get('ts'),data.get('u');kind=msg.get('type')
            if kind=='snapshot':
                if self.seq is not None:raise ValueError('depth resnapshot')
                bids=levels(data.get('b'),self.limit);asks=levels(data.get('a'),self.limit)
            elif kind=='delta':
                if self.seq is None:return None
                bids=self.bids.copy();asks=self.asks.copy()
                for book,key in ((bids,'b'),(asks,'a')):
                    for p,q in levels(data.get(key),self.limit,True).items():
                        if q:book[p]=q
                        else:book.pop(p,None)
            else:raise ValueError('unknown depth update')
        if type(at) is not int or type(u) is not int or at<=0 or u<=0:raise ValueError('invalid depth timestamp')
        if self.seq is not None and (u<=self.seq or at<self.at):raise ValueError('depth sequence reversal')
        if not bids or not asks or len(bids)>self.limit or len(asks)>self.limit or max(bids)>=min(asks):raise ValueError('invalid depth book')
        tx=msg.get('T') if self.exchange=='binance' else None
        self.transaction_at=tx if type(tx) is int and 0<tx<=at and at-tx<=250 else None
        self.bids=bids;self.asks=asks;self.at=at;self.seq=u;self._sides.clear()
        bid=max(bids);ask=min(asks)
        return at,float(bid),float(ask),float(bids[bid]),float(asks[ask]),u
    def side(self,buy):
        if buy not in self._sides:
            book=self.asks if buy else self.bids
            self._sides[buy]=tuple((float(p),float(book[p])) for p in sorted(book,reverse=not buy))
        return self._sides[buy]
    def fill(self,buy,quantity,slip):
        return walk(self.side(buy),quantity,buy,slip)
    def evidence(self,sign,band_bps=10):
        mid=(float(max(self.bids))+float(min(self.asks)))/2
        b=sum(float(p*q) for p,q in self.bids.items() if (mid-float(p))/mid<=band_bps/10000)
        a=sum(float(p*q) for p,q in self.asks.items() if (float(p)-mid)/mid<=band_bps/10000)
        return {'bid_usd':b,'ask_usd':a,'opposing_usd':a if sign==1 else b,'imbalance_pct':100*(b-a)/(b+a) if b+a else None,'band_bps':band_bps}

def walk(side,quantity,buy,slip=0.0005):
    if not math.isfinite(quantity) or quantity<=0 or not 0<=slip<=.01:return None
    left=quantity;notional=0.;used=0
    for price,size in side:
        take=min(left,size)
        if take<=0:continue
        notional+=take*price;left-=take;used+=1
        if left<=quantity*1e-12:break
    if left>quantity*1e-12 or not used:return None
    raw=notional/quantity
    best=side[0][0]
    impact=(raw/best-1)*(1 if buy else -1)*10000
    price=raw*(1+slip if buy else 1-slip)
    return {'price':price,'vwap':raw,'levels':used,'impact_bps':max(0.,impact),'residual_slip_bps':slip*10000}
