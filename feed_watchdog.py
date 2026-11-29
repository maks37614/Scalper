"""Monotonic per-connection freshness watchdog; no trading decisions."""

class FeedWatchdog:
    def __init__(self,now):
        self.started=now;self.last_fresh=None;self.stale_since=None;self.streak=0
        self.received=0;self.late=0;self.future=0;self.last_age=None

    def observe(self,age,now):
        self.received+=1;self.last_age=age
        if 0<=age<=1500:
            self.last_fresh=now;self.stale_since=None;self.streak=0
        elif age>1500:
            self.late+=1;self.streak+=1
            if self.stale_since is None:self.stale_since=now
        else:
            # Future timestamps may indicate a common clock problem. Do not
            # use them as evidence of an old socket queue.
            self.future+=1;self.stale_since=None;self.streak=0

    def reason(self,now):
        if self.streak>=32 and self.stale_since is not None and now-self.stale_since>=2:
            return 'stale_burst'
        anchor=self.last_fresh if self.last_fresh is not None else self.started
        if now-anchor>=12:return 'no_fresh_trade'
        return None

    def stable(self,now):
        return now-self.started>=30 and self.last_fresh is not None and 0<=now-self.last_fresh<=2 and self.streak==0

    def snapshot(self,now):
        return dict(received=self.received,late=self.late,future=self.future,
                    stale_streak=self.streak,last_trade_age_ms=self.last_age,
                    fresh_age_ms=round(1000*(now-self.last_fresh)) if self.last_fresh is not None else None)
