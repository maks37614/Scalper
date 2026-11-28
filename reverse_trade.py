"""Market-depth paper reversal of a normally admitted signal."""
import math


def reverse_plan(original,signal,q,equity,budget,fee,slip,book=None):
    sign=-original['sign']
    stop=original['target'];target=original['stop']
    _,bid,ask,bqty,aqty,_=q
    # Preserve the original absolute exit levels, not the impossible shared fill.
    best=(ask if sign==1 else bid)*(1+sign*slip)
    exit_quote=bid if sign==1 else ask
    def between(price):
        return math.isfinite(price) and sign*(price-stop)>0 and sign*(target-price)>0
    if not between(best) or not between(exit_quote):return None,'reverse_levels'
    stopfill=stop*(1-sign*slip)
    def unit_risk(entry):
        return sign*(entry-stopfill)+fee*(entry+stopfill)
    unit=unit_risk(best)
    if not math.isfinite(unit) or unit<=0 or budget<=0 or equity<=0:return None,'reverse_risk'
    # A market order is sized using visible liquidity. No separate signal
    # deviation or impact gate: depth and fees affect the modeled fill and risk.
    available=sum(size for _,size in book.side(sign==1)) if book is not None else (aqty if sign==1 else bqty)
    cap=min(equity/best,budget/unit,available)
    if not math.isfinite(cap) or cap<=0:return None,'reverse_depth'
    def fill_at(qty):
        if book is not None:return book.fill(sign==1,qty,slip)
        return dict(price=best,vwap=ask if sign==1 else bid,levels=1,impact_bps=0.,residual_slip_bps=slip*10000)
    def feasible(qty,fill):
        if fill is None:return False
        entry=fill['price'];risk=qty*unit_risk(entry)
        return between(entry) and 0<risk<=budget and qty*entry<=equity
    qty=cap;fill=fill_at(qty)
    if not feasible(qty,fill):
        # Reduce planned size, rather than fabricate an opposite-side fill.
        # Adverse average fill and total modeled risk are monotone with size.
        lo,hi=0.,cap
        for _ in range(32):
            mid=(lo+hi)/2
            if feasible(mid,fill_at(mid)):lo=mid
            else:hi=mid
        qty=lo
        if qty<=0:return None,'reverse_depth_or_risk'
        fill=fill_at(qty)
        if not feasible(qty,fill):return None,'reverse_depth_or_risk'
    entry=fill['price']
    return dict(original,entry=entry,stop=stop,target=target,qty=qty,sign=sign,
                strategy='reverse_market_'+original['strategy'],stop_distance=abs(stop/entry-1),
                stop_source='swapped_original_target',entry_fill=fill,reverse=True,
                entry_model='market_depth' if book is not None else 'market_bbo',
                original_plan={k:original[k] for k in ('entry','stop','target','sign','qty','entry_fill') if k in original},
                planned_risk=qty*unit_risk(entry),
                entry_delta_bps=sign*(entry/original['entry']-1)*10000),None
