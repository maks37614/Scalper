"""Causal pre-entry context; observational only, not a trading gate."""
import math

LABELS=('retracing','weakening','stall_candidate','continuing','mixed','missing')


def context(rows,at,price,direction):
    sign=1 if direction=='up' else -1
    end=at//1000
    completed=[r for r in rows if end-6<=r[0]<end]
    result=dict(version=1,label='missing',at=at,coverage=len(completed))
    if [r[0] for r in completed]!=list(range(end-6,end)):return result
    old,recent=completed[:3],completed[3:]
    def metrics(part):
        buy=sum(r[5] for r in part);sell=sum(r[6] for r in part);usd=buy+sell
        return usd,sign*100*(buy-sell)/usd,sign*100*(part[-1][2]/part[0][1]-1)
    old_usd,old_delta,old_move=metrics(old)
    usd,delta,move=metrics(recent)
    pace=usd/old_usd
    anchor=completed[0][1]
    active=completed+[r for r in rows if r[0]==end]
    extreme=max(r[4] for r in active) if sign==1 else min(r[3] for r in active)
    excursion=max(0.,sign*100*(extreme/anchor-1))
    retreat=max(0.,sign*100*(extreme-price)/anchor)
    fraction=retreat/excursion if excursion>0 else None
    label='mixed'
    if excursion>=.15 and retreat>=.08 and fraction>=.35:label='retracing'
    elif old_move>=.08 and move<=old_move*.5 and delta<=old_delta-15 and pace<.8:label='weakening'
    elif old_move>=.08 and abs(move)<=.02 and delta>=40 and pace>=1:label='stall_candidate'
    elif move>=.08 and delta>=25 and pace>=1:label='continuing'
    return dict(result,label=label,pace_ratio=pace,recent_usd=usd,delta_recent=delta,delta_prior=old_delta,
                move_recent_pct=move,move_prior_pct=old_move,excursion_pct=excursion,
                retreat_pct=retreat,retreat_fraction=fraction)


def at_entry(signal,now,mid_move_bps):
    raw=signal.get('impulse_context')
    if not isinstance(raw,dict) or raw.get('version')!=1 or raw.get('label') not in LABELS:return None
    at=raw.get('at')
    if type(at) is not int or not signal['signal_at']<=at<=signal['decision_at']<=now or now-at>2500:return None
    out=dict(version=1,label=raw['label'],at=at,coverage=raw.get('coverage'),quote_drift_bps=mid_move_bps)
    for key in ('pace_ratio','recent_usd','delta_recent','delta_prior','move_recent_pct','move_prior_pct','excursion_pct','retreat_pct','retreat_fraction'):
        v=raw.get(key)
        if type(v) in (int,float) and math.isfinite(v):out[key]=v
    return out
