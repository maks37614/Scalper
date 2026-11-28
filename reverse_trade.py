"""Market-depth paper reversal of a normally admitted signal."""
import math

REVERSE_DISTANCE=.003

def reverse_levels(entry,sign,fee=.0006,slip=.0005):
    """Indicative executable-side quotes before residual exit slippage."""
    def quote(net):
        fill=entry*(sign+fee+net)/(sign-fee)
        return fill/(1-sign*slip)
    return quote(-REVERSE_DISTANCE),quote(REVERSE_DISTANCE)


def net_return(position,price,fee):
    entry=position['entry'];sign=position['sign']
    return (sign*(price-entry)-fee*(price+entry))/entry


def reverse_net_exit(position,q,elapsed,fee,slip,book=None,full_fill=None,ioc_model=False):
    """Full-size modeled liquidation return, not a promise of final execution."""
    sign=position['sign'];qty=position['qty']
    quote=q[1] if sign==1 else q[2]
    if ioc_model:
        fill=full_fill if full_fill is not None and not full_fill['partial'] else None
    elif book is not None:
        fill=book.fill(sign==-1,qty,slip)
    else:
        fill={'price':quote*(1-sign*slip)} if qty<=(q[3] if sign==1 else q[4]) else None
    source='full_size'
    if fill is not None:
        value=net_return(position,fill['price'],fee)
        if value<=-REVERSE_DISTANCE+1e-12:return 'stop',value,source
        if value>=REVERSE_DISTANCE-1e-12:return 'target',value,source
    else:
        # Best displayed exit price is an optimistic bound. If even it is
        # below the loss threshold, latch a stop; never claim a profit fill.
        value=net_return(position,quote*(1-sign*slip),fee)
        source='bbo_upper_bound'
        if value<=-REVERSE_DISTANCE+1e-12:return 'stop',value,source
    return ('timeout' if elapsed>=15000 else None),value,source


def reverse_plan(original,signal,q,equity,budget,fee,slip,book=None):
    sign=-original['sign']
    _,bid,ask,bqty,aqty,_=q
    # Symmetric net return thresholds on the actual reverse fill.
    best=(ask if sign==1 else bid)*(1+sign*slip)
    def unit_risk(entry):
        stop,_=reverse_levels(entry,sign,fee,slip)
        stopfill=stop*(1-sign*slip)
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
        return math.isfinite(entry) and entry>0 and 0<risk<=budget and qty*entry<=equity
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
    entry=fill['price'];stop,target=reverse_levels(entry,sign,fee,slip)
    return dict(original,entry=entry,stop=stop,target=target,qty=qty,sign=sign,
                strategy='reverse_market_net30_30_'+original['strategy'],stop_distance=abs(stop/entry-1),
                stop_source='reverse_net_30_30',reverse_net_levels=True,net_stop_pct=-.30,net_target_pct=.30,fee=fee,entry_fill=fill,reverse=True,
                entry_model='market_depth' if book is not None else 'market_bbo',
                original_plan={k:original[k] for k in ('entry','stop','target','sign','qty','entry_fill') if k in original},
                planned_risk=qty*unit_risk(entry),
                entry_delta_bps=sign*(entry/original['entry']-1)*10000),None
