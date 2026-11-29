"""Monotonic per-connection freshness watchdog; no trading decisions."""

from collections import deque

class FeedWatchdog:
    def __init__(self,now):
        self.started=now;self.last_fresh=None;self.stale_since=None;self.streak=0
        self.received=0;self.late=0;self.future=0;self.last_age=None
        # Three completed monotonic-second buckets, plus the current bucket.
        self.buckets=deque(maxlen=4)

    def observe(self,age,now):
        self.received+=1;self.last_age=age
        sec=int(now)
        if not self.buckets or self.buckets[-1][0]!=sec:self.buckets.append([sec,0,0,0])
        bucket=self.buckets[-1];bucket[1]+=1
        if age>1500:bucket[2]+=1
        elif age<0:bucket[3]+=1
        if 0<=age<=1500:
            self.last_fresh=now;self.stale_since=None;self.streak=0
        elif age>1500:
            self.late+=1;self.streak+=1
            if self.stale_since is None:self.stale_since=now
        else:
            # Future timestamps may indicate a common clock problem. Do not
            # use them as evidence of an old socket queue.
            self.future+=1;self.stale_since=None;self.streak=0

    def completed(self,now):
        sec=int(now)
        return [r for r in self.buckets if sec-3<=r[0]<sec]

    def mixed_stale(self,now):
        rows=self.completed(now)
        # Require three contiguous completed seconds, each with significant
        # traffic and at least 80% late events. Future clocks cannot trigger it.
        return len(rows)==3 and all(r[0]==int(now)-3+i and r[1]>=24 and r[2]*5>=r[1]*4 and r[3]==0 for i,r in enumerate(rows))

    def reason(self,now):
        if self.streak>=32 and self.stale_since is not None and now-self.stale_since>=2:
            return 'stale_burst'
        if self.mixed_stale(now):return 'mixed_stale'
        anchor=self.last_fresh if self.last_fresh is not None else self.started
        if now-anchor>=12:return 'no_fresh_trade'
        return None

    def stable(self,now):
        return now-self.started>=30 and self.last_fresh is not None and 0<=now-self.last_fresh<=2 and self.streak==0 and not self.mixed_stale(now)

    def snapshot(self,now):
        rows=self.completed(now)
        total=sum(r[1] for r in rows);late=sum(r[2] for r in rows)
        return dict(received=self.received,late=self.late,future=self.future,
                    recent_received=total,recent_late=late,recent_future=sum(r[3] for r in rows),
                    recent_late_pct=round(100*late/total) if total else None,
                    stale_streak=self.streak,last_trade_age_ms=self.last_age,
                    fresh_age_ms=round(1000*(now-self.last_fresh)) if self.last_fresh is not None else None)
