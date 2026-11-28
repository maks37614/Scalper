"""Causal micro-flow windows, aggregated in bounded 50ms exchange-time buckets."""
from collections import deque

BUCKET_MS=50
WINDOWS=((100,1500.,.12),(250,2500.,.18),(500,4000.,.25))

class MicroTape:
    def __init__(self):
        self.rows=deque(maxlen=21)

    def push(self,at,price,usd,sign,enabled=True):
        bucket=at//BUCKET_MS
        new=not self.rows or bucket>self.rows[-1][0]
        if self.rows and bucket<self.rows[-1][0]:return None
        evidence=self.evaluate(bucket,at,price) if new and enabled else None
        if new:self.rows.append([bucket,price,price,0.,0.,0,at])
        r=self.rows[-1];r[2]=price;r[3 if sign==1 else 4]+=usd;r[5]+=1;r[6]=at
        while self.rows and self.rows[0][0]<bucket-20:self.rows.popleft()
        return evidence

    def evaluate(self,end,at,price):
        if not self.rows or self.rows[-1][0]!=end-1:return None
        last=self.rows[-1]
        if not 0<=at-last[6]<=100:return None
        for duration,minimum,move_floor in WINDOWS:
            n=duration//BUCKET_MS
            recent=[r for r in self.rows if end-n<=r[0]<end]
            prior=[r for r in self.rows if end-2*n<=r[0]<end-n]
            coverage=max(2,(n+1)//2)
            if len(recent)<coverage or len(prior)<coverage or prior[-1][0]!=end-n-1:continue
            # Require the first observation in both windows to be near the boundary.
            if recent[0][0]>end-n+1 or prior[0][0]>end-2*n+1:continue
            buy=sum(r[3] for r in recent);sell=sum(r[4] for r in recent);usd=buy+sell
            baseline=sum(r[3]+r[4] for r in prior)
            events=sum(r[5] for r in recent);old_events=sum(r[5] for r in prior)
            if usd<minimum or baseline<=0 or events<3 or old_events<2:continue
            pace=usd/max(baseline,minimum/3);speed=events/old_events
            if pace<3 or speed<1.5:continue
            delta=100*(buy-sell)/usd;move=100*(last[2]/prior[-1][2]-1)
            if abs(delta)<50 or abs(move)<move_floor or move*delta<=0:continue
            sign=1 if move>0 else -1
            # The current trade may confirm, but not supply completed-window volume.
            if sign*100*(price/last[2]-1)<-.05:continue
            return dict(window_ms=duration,usd=usd,events=events,deltaPct=delta,movePct=move,
                        pace_ratio=pace,event_ratio=speed,window_end_ms=end*BUCKET_MS)
        return None
