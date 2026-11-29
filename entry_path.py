"""Displayed path and observed wall crossing; not a fill or continuation forecast."""
import math
from statistics import median


def wall_passage(previous,current,sign,traded):
    """Call only after trade IDs and timestamps have been aligned."""
    before=previous[3 if sign==1 else 4]
    other=current[4 if sign==1 else 3]
    mid=previous[2]
    near=[(p,p*q) for p,q in before if 0<=sign*(p/mid-1)*10000<=25+1e-9]
    out=dict(label='insufficient_levels',coverage='observed_aligned',near_levels=len(near))
    if len(near)<4 or not other:return out
    floor=max(10000.,4*median(v for _,v in near))
    out.update(label='no_crossed_wall',wall_floor_usd=floor)
    # Both current quotes must lie beyond the old price. Missing depth alone is not a crossing.
    best_support=other[0][0]
    crossed=[]
    for price,size in near:
        if size<floor or sign*(best_support-price)<=0:continue
        usd=traded.get(price,0.)
        crossed.append(dict(price=price,previous_usd=size,matched_aggressive_usd=usd,
                            matched_fraction=usd/size,trade_evidence=usd>=max(5000.,.5*size)))
    if not crossed:return out
    matched=[r for r in crossed if r['trade_evidence']]
    out.update(label='crossed_with_trade_evidence' if matched else 'crossed_without_sufficient_trade_evidence',
               crossed_levels=len(crossed),matched_levels=len(matched),
               wall=max(matched or crossed,key=lambda r:r['previous_usd']))
    return out


def visible_path(ahead,behind,pace):
    """Fixed bands in bps, compared with recent directional USD/sec; no hidden-depth inference."""
    result={}
    for horizon in (25,50):
        a=math.fsum(v for d,v in ahead if 0<=d<=horizon+1e-9)
        b=math.fsum(v for d,v in behind if 0<=d<=horizon+1e-9)
        full_a=bool(ahead) and max(d for d,_ in ahead)>=horizon-1e-9
        full_b=bool(behind) and max(d for d,_ in behind)>=horizon-1e-9
        ratio=a/pace if pace>0 else None
        label='limited_coverage'
        if full_a and full_b:
            if pace<=0:label='flow_unavailable'
            elif b>0 and a<=.25*pace and a<=.4*b:label='low_visible_resistance'
            else:label='not_low_resistance'
        result[str(horizon)]=dict(label=label,opposing_coverage='full_band' if full_a else 'partial_band',
                                  support_coverage='full_band' if full_b else 'partial_band',
                                  opposing_usd=a,support_usd=b,opposing_to_flow_seconds=ratio)
    return result
