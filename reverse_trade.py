"""Reverse a normally admissible paper plan, preserving its absolute exit levels."""

def reverse_plan(original,signal,q,equity,budget,fee,slip,book=None):
    sign=-original['sign']
    stop=original['target'];target=original['stop']
    _,bid,ask,bqty,aqty,_=q
    ref=signal['price']
    entry=(ask if sign==1 else bid)*(1+sign*slip)
    if abs(entry/ref-1)>.001:return None,'reverse_deviation'
    if sign*(entry-stop)<=0 or sign*(target-entry)<=0:return None,'reverse_levels'
    # Worst risk among admitted entry prices, including modeled stop fill and fees.
    lower,upper=ref*.999,ref*1.001
    stopfill=stop*(1-sign*slip)
    unit=max(sign*(x-stopfill)+fee*(x+stopfill) for x in (lower,upper))
    if unit<=0:return None,'reverse_risk'
    qty=min(equity/upper,budget/unit)
    if qty<=0:return None,'reverse_risk'
    fill=None
    if book is not None:
        fill=book.fill(sign==1,qty,slip)
        if fill is None:return None,'reverse_depth'
        entry=fill['price']
        if fill['impact_bps']>5:return None,'reverse_impact'
        if abs(entry/ref-1)>.001:return None,'reverse_deviation'
    elif qty>(aqty if sign==1 else bqty):return None,'reverse_depth'
    # Require both executable exit quote and entry to remain between swapped levels.
    quote=bid if sign==1 else ask
    if any(sign*(x-stop)<=0 or sign*(target-x)<=0 for x in (entry,quote)):return None,'reverse_levels'
    risk=qty*(sign*(entry-stopfill)+fee*(entry+stopfill))
    if not 0<risk<=budget*(1+1e-12):return None,'reverse_risk'
    return dict(original,entry=entry,stop=stop,target=target,qty=qty,sign=sign,
                strategy='reverse_'+original['strategy'],stop_distance=abs(stop/entry-1),
                stop_source='swapped_original_target',entry_fill=fill,reverse=True,
                original_plan={k:original[k] for k in ('entry','stop','target','sign','qty')},
                planned_risk=risk),None
