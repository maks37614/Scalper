"""Causal local pivot protection for paper quality entries; never tighten baseline."""
import math
from statistics import median

CAP=.005

def num(v):
    return type(v) in (float,int) and math.isfinite(v) and v>0

def local_pivot(rows,at,sign):
    end=at//1000
    part=[r for r in rows if end-3<=r[0]<end]
    if len(part)!=3 or any(r[0]!=end-3+i or r[7]<3 for i,r in enumerate(part)):return None
    index=3 if sign==1 else 4
    a,b,c=(r[index] for r in part)
    if not all(num(v) for v in (a,b,c,part[-1][2])):return None
    if sign*(a-b)<=0 or sign*(c-b)<=0 or sign*(part[-1][2]-b)<=0:return None
    return dict(version=1,price=b,at=(end-1)*1000,kind='confirmed_1s_pivot')

def structural_distance(signal,quote,book,sign,baseline,spread):
    out=dict(version=1,label='volatility_only',baseline=baseline,distance=baseline)
    pivot=signal.get('stop_pivot')
    if not isinstance(pivot,dict) or pivot.get('version')!=1 or pivot.get('kind')!='confirmed_1s_pivot':return baseline,out
    p=pivot.get('price');at=pivot.get('at')
    if not num(p) or type(at) is not int or not 0<=signal['decision_at']-at<=3500:return baseline,out
    if book is None or book.at!=quote[0] or book.seq!=quote[5]:return baseline,out
    mid=(quote[1]+quote[2])/2
    exit_quote=quote[1] if sign==1 else quote[2]
    distance=sign*(mid/p-1)*10000
    if sign*(exit_quote-p)<=0 or not 5<=distance<=50:return baseline,out
    anchor=p
    out.update(label='local_pivot',pivot_price=p,pivot_at=at,pivot_distance_bps=distance)
    support=[(price,price*qty) for price,qty in book.side(sign==-1)
             if 0<=-sign*(price/mid-1)*10000<=55]
    if len(support)>=4:
        floor=max(10000.,4*median(v for _,v in support))
        walls=[(price,size) for price,size in support if size>=floor and abs(price/p-1)*10000<=5]
        if walls:
            price,size=max(walls,key=lambda x:x[1])
            anchor=min(anchor,price) if sign==1 else max(anchor,price)
            out.update(label='pivot_with_visible_support',wall_price=price,wall_usd=size)
    buffer=max(.0003,spread)
    # Rebase to any permitted IOC fill without moving inside the structural anchor.
    stop=anchor*(1-sign*buffer)
    worst=signal['price']*(1+sign*.001)
    required=sign*(1-stop/worst)
    result=max(baseline,required)
    out.update(anchor=anchor,buffer_pct=100*buffer,required_distance=required,distance=result)
    if result>CAP:
        out['label']='structural_stop_excess';return None,out
    return result,out
