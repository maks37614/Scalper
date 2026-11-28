"""Equal planned stop-risk experiments; independent of the main paper ledger."""
import math
from shadow import VARIANTS
from strategy import stop_distance, next_exit

RISK_VARIANTS=tuple(('risk_'+n,sl,tp,hold) for n,sl,tp,hold in VARIANTS)+(('risk_adaptive_v1',None,.009,15000),)
BUDGET=2.5
CAPITAL=1000.


def unit_risk(entry,sign,distance,fee,slip):
    stopfill=entry*(1-sign*distance)*(1-sign*slip)
    return abs(entry-stopfill)+fee*(entry+stopfill)


def make_position(signal,q,distance,target,book=None,fee=.0006,slip=.0005):
    sign=1 if signal['direction']=='up' else -1
    ref=signal['price'];quote=q[2] if sign==1 else q[1]
    upper=ref*1.001
    if book is None:
        entry=quote*(1+sign*slip)
        qty=BUDGET/unit_risk(entry,sign,distance,fee,slip)
        if qty>(q[4] if sign==1 else q[3]):return None,'reject_depth'
    else:
        cap=min(CAPITAL/upper,sum(size for _,size in book.side(sign==1)))
        if not math.isfinite(cap) or cap<=0:return None,'reject_depth'
        fill=book.fill(sign==1,cap,slip)
        if fill is None or cap*unit_risk(fill['price'],sign,distance,fee,slip)<BUDGET:return None,'reject_risk_capacity'
        lo,hi=0.,cap
        for _ in range(24):
            mid=(lo+hi)/2
            fill=book.fill(sign==1,mid,slip)
            if fill is None or mid*unit_risk(fill['price'],sign,distance,fee,slip)>BUDGET:hi=mid
            else:lo=mid
        qty=lo;fill=book.fill(sign==1,qty,slip)
        if fill is None:return None,'reject_depth'
        if fill['impact_bps']>5:return None,'reject_impact'
        entry=fill['price']
    if abs(entry/ref-1)>.001:return None,'reject_deviation'
    risk=qty*unit_risk(entry,sign,distance,fee,slip)
    if qty*entry>CAPITAL or not .99999*BUDGET<=risk<=BUDGET*(1+1e-12):return None,'reject_risk_capacity'
    return dict(entry=entry,qty=qty,sign=sign,stop=entry*(1-sign*distance),target=entry*(1+sign*target),stop_distance=distance,risk=risk),None


class RiskShadow:
    def __init__(self,signal,q,book=None,fee=.0006,slip=.0005):
        self.fee=fee;self.slip=slip;self.states={}
        spread=(q[2]-q[1])/((q[2]+q[1])/2)
        for name,sl,tp,hold in RISK_VARIANTS:
            adaptive=sl is None
            if adaptive:sl,reason=stop_distance('adaptive',signal.get('volatility'),spread)
            p,reject=make_position(signal,q,sl,tp,book,fee,slip) if sl is not None else (None,'reject_'+reason)
            if p:p['strategy']='adaptive' if adaptive else 'fixed'
            self.states[name]=dict(p=p,hold=hold,trigger=None,deadline=None,trail={'peak':q[1] if signal['direction']=='up' else q[2]},result=dict(reason=reject,net=None,exit=None,hold_ms=0) if reject else None)
    def pending(self):return any(s['result'] is None for s in self.states.values())
    def update(self,q,elapsed,book=None):
        results=[]
        for name,s in self.states.items():
            if s['result'] is not None:continue
            p=s['p'];sign=p['sign'];quote=q[1] if sign==1 else q[2]
            if s['deadline'] is not None and elapsed>=s['deadline']:
                result=dict(reason='unresolved_depth',net=None,exit=None,hold_ms=elapsed)
            else:
                trigger=s['trigger']
                if trigger is None:
                    if p['strategy']=='adaptive':trigger=next_exit(p,quote,elapsed,s['trail'],self.fee,self.slip)
                    else:trigger='stop' if sign*(quote-p['stop'])<=0 else 'target' if sign*(quote-p['target'])>=0 else 'timeout' if elapsed>=s['hold'] else None
                    s['trigger']=trigger
                if trigger is None:continue
                if book is not None:
                    fill=book.fill(sign==-1,p['qty'],self.slip);price=fill['price'] if fill else None
                else:price=quote*(1-sign*self.slip) if p['qty']<=(q[3] if sign==1 else q[4]) else None
                if price is None:
                    if s['deadline'] is None:s['deadline']=elapsed+750
                    continue
                net=(sign*(price-p['entry'])-self.fee*(price+p['entry']))*p['qty']
                result=dict(reason=trigger,net=net,exit=price,hold_ms=elapsed)
            s['result']=result;results.append((name,result))
        return results
    def abort(self,elapsed):
        results=[]
        for name,s in self.states.items():
            if s['result'] is not None:continue
            result=dict(reason='unresolved_observation_end',net=None,exit=None,hold_ms=elapsed)
            s['result']=result;results.append((name,result))
        return results
