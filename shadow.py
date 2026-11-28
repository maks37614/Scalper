"""Matched exit experiments on one admitted paper entry, not independent portfolios."""
VARIANTS = (
    ('fixed_20_60_10_v1',.002,.006,10000),
    ('fixed_30_90_15_v1',.003,.009,15000),
    ('fixed_50_90_15_v1',.005,.009,15000),
    ('fixed_30_50_5_v1',.003,.005,5000),
)

class Shadow:
    def __init__(self,p):
        self.position=dict(p)
        self.states={name:dict(stop=p['entry']*(1-p['sign']*sl),target=p['entry']*(1+p['sign']*tp),hold=hold,trigger=None,deadline=None,result=None) for name,sl,tp,hold in VARIANTS}
    def pending(self):
        return any(s['result'] is None for s in self.states.values())
    def update(self,q,elapsed,book=None,fee=.0006,slip=.0005):
        results=[]
        p=self.position;sign=p['sign'];quote=q[1] if sign==1 else q[2]
        for name,state in self.states.items():
            if state['result'] is not None:continue
            if state['deadline'] is not None and elapsed>=state['deadline']:
                result=dict(reason='unresolved_depth',net=None,exit=None,hold_ms=elapsed)
            else:
                trigger=state['trigger']
                if trigger is None:
                    trigger='stop' if sign*(quote-state['stop'])<=0 else 'target' if sign*(quote-state['target'])>=0 else 'timeout' if elapsed>=state['hold'] else None
                    state['trigger']=trigger
                if trigger is None:continue
                if book is not None:
                    fill=book.fill(sign==-1,p['qty'],slip)
                    price=fill['price'] if fill else None
                else:
                    price=quote*(1-sign*slip) if p['qty']<=(q[3] if sign==1 else q[4]) else None
                if price is None:
                    if state['deadline'] is None:state['deadline']=elapsed+750
                    continue
                net=(sign*(price-p['entry'])-fee*(price+p['entry']))*p['qty']
                result=dict(reason=trigger,net=net,exit=price,hold_ms=elapsed)
            state['result']=result;results.append((name,result))
        return results
    def abort(self,reason,elapsed):
        results=[]
        for name,state in self.states.items():
            if state['result'] is not None:continue
            result=dict(reason=reason,net=None,exit=None,hold_ms=elapsed)
            state['result']=result;results.append((name,result))
        return results
