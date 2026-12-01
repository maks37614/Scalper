"""Counterfactual exit rules on recorded paper quotes at the original size."""
import math

# Activation and giveback in net PnL basis points of entry notional.
VARIANTS=(('fixed_control_v1',None,None),('net_trail_20_15_v1',20,15),('net_trail_35_20_v1',35,20),('net_trail_50_25_v1',50,25))

def finite(x):
    try:return type(x) in (int,float) and math.isfinite(x)
    except OverflowError:return False

def evaluate(data,position):
    p=data['position'];entry,qty,sign=p['entry'],p['qty'],p['sign'];fee=data['fee']
    stop,target=position['stop'],position['target']
    if any(p[k]!=position[k] for k in ('entry','qty','sign')):raise ValueError('position mismatch')
    if not all(finite(v) and v>0 for v in (entry,qty,stop,target)) or type(sign) is not int or sign not in (-1,1) or not finite(fee) or not 0<=fee<=.01:raise ValueError('invalid position')
    if sign*(entry-stop)<=0 or sign*(target-entry)<=0:raise ValueError('invalid levels')
    notional=entry*qty
    if not finite(notional) or notional<=0:raise ValueError('invalid notional')
    states={name:dict(peak=None,trigger=None,deadline=None,result=None,missing=0) for name,_,_ in VARIANTS}
    last=-1
    for frame in data['frames']:
        if not isinstance(frame,list) or len(frame)!=8:raise ValueError('invalid frame')
        t,_,bid,ask,_,_,_,fill=frame
        if type(t) is not int or not 0<=t<=60000 or t<last or not all(finite(v) and v>0 for v in (bid,ask)) or bid>=ask:raise ValueError('invalid quote')
        if fill is not None and (not finite(fill) or fill<=0):raise ValueError('invalid fill')
        last=t
        quote=bid if sign==1 else ask
        net=None if fill is None else (sign*(fill-entry)-fee*(fill+entry))*qty
        if net is not None and not finite(net):raise ValueError('invalid pnl')
        for name,activation,giveback in VARIANTS:
            s=states[name]
            if s['result'] is not None:continue
            if s['deadline'] is not None and t>=s['deadline']:
                s['result']=dict(reason='unresolved_depth',net=None,exit=None,hold_ms=t);continue
            if net is None:s['missing']+=1
            else:s['peak']=net if s['peak'] is None else max(s['peak'],net)
            trigger=s['trigger']
            if trigger is None:
                if sign*(quote-stop)<=0:trigger='stop'
                elif sign*(quote-target)>=0:trigger='target'
                elif t>=15000:trigger='timeout'
                elif activation is not None and net is not None and s['peak']>=notional*activation/10000 and net<=max(0.,s['peak']-notional*giveback/10000):trigger='net_trailing_stop'
                s['trigger']=trigger
            if trigger is None:continue
            if net is None:
                if s['deadline'] is None:s['deadline']=t+750
                continue
            s['result']=dict(reason=trigger,net=net,exit=fill,hold_ms=t)
    result={}
    for name,s in states.items():
        r=s['result'] or dict(reason='unresolved_recording_truncated' if data.get('truncated') else 'unresolved_observation_end',net=None,exit=None,hold_ms=None)
        result[name]=dict(r,peak_net=s['peak'],missing=s['missing'])
    return result


def summarize(experiments):
    names=[v[0] for v in VARIANTS]
    coverage={name:0 for name in names}; totals={name:0. for name in names}; wins={name:0 for name in names}
    n=paired=0
    for results in experiments:
        n+=1
        for name in names:
            coverage[name]+=int(finite(results[name]['net']))
        if not all(finite(results[name]['net']) for name in names):continue
        paired+=1
        for name in names:
            net=results[name]['net'];totals[name]+=net;wins[name]+=int(net>0)
    return dict(recordings=n,paired=paired,variants={name:dict(resolved=coverage[name],net=totals[name] if paired else None,mean=totals[name]/paired if paired else None,win_rate=100*wins[name]/paired if paired else None,delta_vs_control=totals[name]-totals[names[0]] if paired else None) for name in names})


TIMEOUT_HORIZONS=(20000,25000)

def timeout_followthrough(data,position,closed_ms,realized_net):
    """First observed post-close snapshot in each horizon, not a replayed exit."""
    p=data['position'];entry,qty,sign=p['entry'],p['qty'],p['sign'];fee=data['fee']
    if any(p[k]!=position[k] for k in ('entry','qty','sign')):raise ValueError('position mismatch')
    if not all(finite(v) and v>0 for v in (entry,qty)) or type(sign) is not int or sign not in (-1,1):
        raise ValueError('invalid position')
    if not finite(fee) or not 0<=fee<=.01 or not finite(realized_net) or type(closed_ms) is not int or not 0<=closed_ms<=60000:
        raise ValueError('invalid exit metadata')
    out={str(h):None for h in TIMEOUT_HORIZONS}
    last=-1
    for frame in data['frames']:
        if not isinstance(frame,list) or len(frame)!=8:raise ValueError('invalid frame')
        t,_,bid,ask,_,_,_,fill=frame
        if type(t) is not int or not 0<=t<=60000 or t<last or not all(finite(v) and v>0 for v in (bid,ask)) or bid>=ask:
            raise ValueError('invalid quote')
        if fill is not None and (not finite(fill) or fill<=0):raise ValueError('invalid fill')
        last=t
        for h in TIMEOUT_HORIZONS:
            key=str(h)
            if out[key] is not None or not closed_ms<t or not h<=t<=h+500 or closed_ms>=h:continue
            quote=bid if sign==1 else ask
            mark=sign*(quote/entry-1)*10000
            net=None if fill is None else (sign*(fill-entry)-fee*(fill+entry))*qty
            delta=None if net is None else net-realized_net
            if not finite(mark) or net is not None and (not finite(net) or not finite(delta)):raise ValueError('invalid observation')
            out[key]=dict(sample_ms=t,mark_bps=mark,instantaneous_net=net,delta_vs_closed_net=delta)
    return out


def summarize_timeout(observations):
    """Include missing recordings in denominators, compare only observed full-size samples."""
    result={}
    for h in TIMEOUT_HORIZONS:
        rows=[o.get(str(h)) for o in observations]
        quotes=[r for r in rows if r is not None]
        matched=[r for r in quotes if r['delta_vs_closed_net'] is not None]
        deltas=[r['delta_vs_closed_net'] for r in matched]
        result[str(h)]=dict(total=len(rows),observed_quotes=len(quotes),full_size_samples=len(matched),
                            missing_quotes=len(rows)-len(quotes),missing_depth=len(quotes)-len(matched),
                            improved_samples=sum(d>0 for d in deltas),
                            mean_mark_bps=sum(r['mark_bps'] for r in quotes)/len(quotes) if quotes else None,
                            mean_delta_vs_closed_net=sum(deltas)/len(deltas) if deltas else None)
    return result
