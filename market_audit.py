"""Observation only. Displayed depth changes are not proof of cancellations."""
from collections import deque
from statistics import median


class Vacuum:
    def __init__(self, buy):
        self.buy = buy
        self.anchor = None
        self.samples = deque(maxlen=20)
        self.last = None
        self.baseline = None
        self.low_since = None
        self.latched = False
        self.events = 0
        self.latest = None
        self.covered_samples = 0

    def reset(self):
        self.anchor = self.baseline = self.low_since = None
        self.samples.clear()
        self.latched = False

    def update(self, book, now):
        if self.last is not None and now-self.last < .1:
            return
        if self.last is not None and now-self.last > .6:
            self.reset()
        self.last = now
        side, other = book.side(self.buy), book.side(not self.buy)
        if not side or not other:
            self.reset(); return
        mid = (side[0][0]+other[0][0])/2
        direction = 1 if self.buy else -1
        if self.anchor is None:
            self.anchor = mid
        anchor = self.anchor
        # A fixed price band, not a moving band. Require visible outer coverage.
        edge = anchor*(1+direction*.001)
        if abs(mid/anchor-1) > .0002 or direction*(side[-1][0]-edge) < 0 or direction*(side[0][0]-edge) > 0:
            self.reset(); return
        amount = sum(p*q for p,q in side if 0 <= direction*(p-anchor) <= anchor*.001)
        self.covered_samples += 1
        if self.baseline is None:
            self.samples.append((now,amount))
            if len(self.samples) >= 4 and now-self.samples[0][0] >= .5:
                self.baseline = median(v for _,v in self.samples)
                if self.baseline < 10000:
                    self.reset()
            return
        if now-self.samples[0][0] > 3:
            self.reset(); return
        if amount <= .35*self.baseline:
            if self.low_since is None:
                self.low_since = now
            if not self.latched and now-self.low_since >= .2:
                self.events += 1; self.latched = True
                self.latest = dict(anchor=anchor, baseline_usd=self.baseline, remaining_usd=amount, remaining_pct=100*amount/self.baseline)
        else:
            self.low_since = None
            if amount >= .8*self.baseline:
                self.latched = False

    def summary(self):
        return dict(events=self.events, covered_samples=self.covered_samples, latest=self.latest)


class ImpulseAudit:
    def __init__(self, position):
        self.sign = position['sign']; self.entry = position['entry']
        self.last = self.start = self.peak = None
        self.candidate = None
        self.samples = 0

    def update(self, quote, now, elapsed_ms, flow=None):
        if self.last is not None and now-self.last > .6:
            self.start = self.peak = None
        if self.start is None:
            self.start = now; self.peak = self.sign*(quote/self.entry-1)
        self.last = now; self.samples += 1
        move = self.sign*(quote/self.entry-1)
        self.peak = max(self.peak,move)
        if self.candidate is not None or elapsed_ms < 3000 or now-self.start < 2:
            return
        reversal = self.peak >= .002 and self.peak-move >= .0025 and move <= -.0005
        stalled = self.peak < .001 and move <= -.0015
        if reversal or stalled:
            self.candidate = dict(kind='reversal' if reversal else 'no_follow_through', elapsed_ms=elapsed_ms, move_bps=move*10000, peak_bps=self.peak*10000, opposing_flow=bool(flow and flow.get('status')=='ready' and self.sign*flow.get('recent_delta_pct',0)<=-25))

    def summary(self):
        return dict(samples=self.samples,candidate=self.candidate)
