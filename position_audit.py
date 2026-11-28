"""Sampled liquidation PnL for an admitted paper position, not actual fills."""
import math
from cost_model import net_band,TARGETS

class PositionAudit:
    def __init__(self, position, fee=.0006, slip=.0005):
        self.entry=position['entry']; self.qty=position['qty']; self.sign=position['sign']
        self.fee=fee; self.slip=slip
        self.samples=0; self.missing=0; self.last_ms=None; self.last_known_ms=None
        self.best=None; self.worst=None; self.peak=0.; self.drawdown=0.; self.max_gap_ms=0
        self.first_target_ms={str(t):None for t in TARGETS}

    def observe(self, q, elapsed, book=None):
        if type(elapsed) is not int or elapsed<0 or (self.last_ms is not None and elapsed<self.last_ms):
            raise ValueError('invalid sample time')
        self.last_ms=elapsed
        sign=self.sign
        if book is not None:
            fill=book.fill(sign==-1,self.qty,self.slip)
            price=fill['price'] if fill is not None else None
        else:
            quote=q[1] if sign==1 else q[2]
            price=quote*(1-sign*self.slip) if self.qty<=(q[3] if sign==1 else q[4]) else None
        if price is None or not math.isfinite(price) or price<=0:
            self.missing+=1; return
        net=(sign*(price-self.entry)-self.fee*(price+self.entry))*self.qty
        if not math.isfinite(net):
            self.missing+=1; return
        if self.last_known_ms is not None:
            self.max_gap_ms=max(self.max_gap_ms,elapsed-self.last_known_ms)
        self.last_known_ms=elapsed
        self.samples+=1
        bps=net/(self.entry*self.qty)*10000
        for t in TARGETS:
            if bps>=t and self.first_target_ms[str(t)] is None:self.first_target_ms[str(t)]=elapsed
        self.best=net if self.best is None else max(self.best,net)
        self.worst=net if self.worst is None else min(self.worst,net)
        self.peak=max(self.peak,net)
        self.drawdown=max(self.drawdown,self.peak-net)

    def summary(self):
        notional=self.entry*self.qty
        peak_bps=self.best/notional*10000 if self.best is not None else None
        return dict(version=2,peak_net_bps=peak_bps,peak_net_band=net_band(peak_bps),
                    first_target_ms=dict(self.first_target_ms),samples=self.samples,missing=self.missing,last_known_ms=self.last_known_ms,
                    max_gap_ms=self.max_gap_ms if self.samples>=2 else None,
                    best_net=self.best,worst_net=self.worst,
                    drawdown_usd=self.drawdown if self.samples else None,
                    drawdown_notional_bps=self.drawdown/notional*10000 if self.samples else None)
