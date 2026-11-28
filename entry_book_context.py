"""Contemporaneous quote and displayed-depth context; no proof of absorption."""
from statistics import median
import math


def evaluate(signal,quote,now,book=None,context=None):
    at,bid,ask,_,_,seq=quote
    sign=1 if signal['direction']=='up' else -1
    ref=signal['price']
    # Use the far side of the spread: both sides must have moved adversely.
    far=ask if sign==1 else bid
    drift=sign*(far/ref-1)*10000
    out=dict(version=1,label='unavailable',book_status='unavailable',reversal_bps=None)
    if not 0<=now-at<=1000 or at<signal['signal_at']:return out
    out.update(label='quote_reversal' if drift<=-8+1e-9 else 'no_book',reversal_bps=max(0.,-drift))
    if book is None or book.at!=at or book.seq!=seq:return out
    side=book.side(sign==1);other=book.side(sign==-1)
    if not side or not other:return out
    mid=(bid+ask)/2
    if side[0][0]!=(ask if sign==1 else bid) or other[0][0]!=(bid if sign==1 else ask):return out
    visible=[(p,p*q,abs(p/mid-1)*10000) for p,q in side if abs(p/mid-1)*10000<=10+1e-9]
    out['book_status']='sampled'
    out['levels']=len(visible)
    if out['label']!='quote_reversal':out['label']='insufficient_levels' if len(visible)<4 else 'no_wall'
    if len(visible)<4:return out
    floor=max(10000.,4*median(v[1] for v in visible))
    near=[v for v in visible if v[2]<=5+1e-9 and v[1]>=floor]
    out['wall_floor_usd']=floor
    if not near:return out
    wall=max(near,key=lambda v:v[1])
    out.update(wall_price=wall[0],wall_usd=wall[1],wall_distance_bps=wall[2])
    if out['label']=='quote_reversal':return out
    out['label']='opposing_wall'
    if not isinstance(context,dict) or context.get('label')!='stall_candidate':return out
    usd,delta=context.get('recent_usd'),context.get('delta_recent')
    if not all(type(v) in (int,float) and math.isfinite(v) for v in (usd,delta)) or usd<=0 or not 40<=delta<=100:return out
    directional=usd*(1+delta/100)/2
    out['recent_directional_usd']=directional
    if directional>=max(10000.,.5*wall[1]):out['label']='stall_with_wall'
    return out


def corridor(book,quote,sign,windows,hurdle):
    """Displayed opposing turnover vs observed aggressive flow; not a forecast."""
    mid=(quote[1]+quote[2])/2
    side=book.side(sign==1);support=book.side(sign==-1)
    def directional(w):
        if not isinstance(w,dict):return 0.
        usd,delta=w.get('usd'),w.get('delta')
        if not all(type(v) in (int,float) and math.isfinite(v) for v in (usd,delta)) or usd<=0 or not -100<=delta<=100:return 0.
        return usd*(1+delta/100)/2
    pace=max(2*directional(windows.get('500')),directional(windows.get('1000')))
    horizon=min(50.,max(10.,hurdle+10.))
    ahead=[(sign*(p/mid-1)*10000,p*q) for p,q in side]
    behind=[(-sign*(p/mid-1)*10000,p*q) for p,q in support]
    extent=max((d for d,_ in ahead),default=0.)
    def band(levels,distance):return math.fsum(v for d,v in levels if 0<=d<=distance+1e-9)
    near=band(ahead,10);total=band(ahead,horizon)
    near_ratio=near/pace if pace>0 else None
    path_ratio=total/pace if pace>0 else None
    label='observed_not_blocked' if extent>=horizon-1e-9 else 'limited_coverage'
    if pace<=0:label='flow_unavailable'
    elif (near>=20000 and near_ratio>=2) or (total>=20000 and path_ratio>=4):label='opposing_barrier'
    return dict(label=label,coverage='full_band' if extent>=horizon-1e-9 else 'partial_band',
                visible_extent_bps=extent,horizon_bps=horizon,opposing_10bps_usd=near,
                opposing_25bps_usd=band(ahead,25),opposing_50bps_usd=band(ahead,50),
                opposing_horizon_usd=total,support_10bps_usd=band(behind,10),
                aggressive_usd_per_second=pace,near_flow_ratio=near_ratio,path_flow_ratio=path_ratio)
