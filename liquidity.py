"""Bounded observational liquidity evidence; not attribution to individual orders."""
from collections import deque
from statistics import median

class LiquidityAudit:
    def __init__(self, sign):
        self.sign=sign; self.samples=deque(maxlen=24); self.last=None
        self.counts=dict(depletion=0,refill=0,absorption_candidate=0)
        self.wall=None; self.trough=None; self.last_event={}; self.largest_usd=0.
        self.last_sample=None

    def update(self, book, mono, flow=None):
        if self.last_sample is not None and mono-self.last_sample<.1:return
        self.last_sample=mono
        side=book.side(self.sign==1)
        other=book.side(self.sign==-1)
        if not side or not other:
            self.samples.clear();self.wall=self.trough=None;self.last=None;return
        mid=(side[0][0]+other[0][0])/2
        visible={p:p*q for p,q in side if abs(p/mid-1)<=.001}
        if not visible:
            self.samples.clear();self.wall=self.trough=None;self.last=None;return
        if self.last is not None and mono-self.last>.6:
            self.samples.clear();self.wall=self.trough=None
        self.last=mono
        typical=median(visible.values())
        # Require several comparable levels; an isolated quote is not a baseline.
        floor=max(10000.,4*typical) if len(visible)>=4 else None
        large=max(visible,key=visible.get)
        if floor is not None and visible[large]>=floor:
            self.largest_usd=max(self.largest_usd,visible[large])
        if self.wall is not None:
            price,base,started=self.wall
            # Compare only if fixed price is still inside observed side and band.
            comparable=min(side[0][0],side[-1][0])<price<max(side[0][0],side[-1][0]) and abs(price/mid-1)<=.001
            # A present boundary level is comparable; a missing boundary is not.
            comparable=comparable or price in visible
            if not comparable or mono-started>3:
                self.wall=self.trough=None
            else:
                amount=visible.get(price,0.)
                if self.trough is None and amount<=.4*base:
                    self.trough=amount;self._event('depletion',mono,price=price,initial_usd=base,remaining_usd=amount)
                elif self.trough is not None:
                    self.trough=min(self.trough,amount)
                    if amount>=.8*base:
                        self._event('refill',mono,price=price,initial_usd=base,trough_usd=self.trough,restored_usd=amount)
                        self.wall=self.trough=None
        if self.wall is None and floor is not None and visible[large]>=floor:
            self.wall=(large,visible[large],mono);self.trough=None
        self.samples.append((mono,mid,dict(visible)))
        # Align with two-second flow evidence using a stable, fixed-price wall.
        if not flow or flow.get('status')!='ready' or not self.wall or self.trough is not None:return
        if self.sign*flow.get('recent_delta_pct',0)<35:return
        price,base,started=self.wall
        if mono-started<1.8 or mono-started>3:return
        prior=min(self.samples,key=lambda x:abs(x[0]-(mono-2)))
        if abs(prior[0]-(mono-2))>.25:return
        if price not in prior[2] or visible.get(price,0)<.7*base or prior[2][price]<.7*base:return
        directional=flow.get('recent_usd',0)*(1+self.sign*flow['recent_delta_pct']/100)/2
        if directional>=max(10000.,.5*base) and abs(mid/prior[1]-1)<=.0004 and abs(price/mid-1)<=.0005:
            self._event('absorption_candidate',mono,price=price,aggressive_usd=directional,displayed_usd=visible[price])

    def _event(self,name,mono,**data):
        previous=self.last_event.get(name)
        if previous and mono-previous['mono']<1:return
        self.counts[name]+=1;self.last_event[name]=dict(mono=mono,**data)

    def summary(self):
        return dict(counts=dict(self.counts),largest_usd=self.largest_usd,last_events={k:{a:b for a,b in v.items() if a!='mono'} for k,v in self.last_event.items()})
