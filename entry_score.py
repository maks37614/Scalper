"""Versioned heuristic evidence scores, not probabilities or admission gates."""
import math

VERSION=1

def obj(v):return v if isinstance(v,dict) else {}

def number(v):
    return v if type(v) in (float,int) and math.isfinite(v) else None

def ratio(a,b):
    a,b=number(a),number(b)
    return a/b if a is not None and b is not None and b>0 else None

def points(value,low,high,weight):
    v=number(value)
    return None if v is None else round(weight*max(0.,min(1.,(v-low)/(high-low))),3)

def pack(parts,weights):
    return dict(version=VERSION,score=round(sum(v for v in parts.values() if v is not None),3),
                observed_max=sum(weights[k] for k,v in parts.items() if v is not None),
                maximum=sum(weights.values()),parts=parts)

FLOW_WEIGHTS=dict(strength=20,delta=15,acceleration=15,efficiency=15)
ENTRY_WEIGHTS=dict(**FLOW_WEIGHTS,path=20,support=10,freshness=5)

def flow_score(quality):
    q=obj(quality);recent=obj(obj(q.get('windows')).get('500'))
    phase=obj(q.get('phase')).get('label')
    strength=points(ratio(q.get('progress_pct'),q.get('move_floor_pct')),0,2,20)
    # A large completed move is not sufficient evidence of remaining potential.
    if strength is not None and phase=='extended_continuing':strength=round(strength*.65,3)
    delta=points(q.get('delta_pct'),0,100,15)
    acceleration=points(q.get('pace_ratio'),0,6,15)
    efficiency=points(recent.get('efficiency_ratio'),0,1,15)
    return pack(dict(strength=strength,delta=delta,acceleration=acceleration,efficiency=efficiency),FLOW_WEIGHTS)

def selection_key(signal,now,hot=(),quality=True):
    """Prefer causal flow evidence and fresh activity, no additional network wait."""
    if not quality:
        rank=number(signal.get('scanner_rank'))
        return (max(0.,rank or 0.),signal['decision_at'])
    q=obj(signal.get('quality'))
    if q.get('accepted') is not True:return (-1.,signal['decision_at'])
    score=flow_score(q)['score']
    activity=number(signal.get('signal_at'))
    age=now-activity if activity is not None else 1500
    # Age penalty is bounded; HOT is only a tie breaker, not a quality bonus.
    adjusted=score-5*max(0.,min(1.,age/1000))
    return (round(adjusted,3),int(signal.get('symbol') in hot),signal['decision_at'])

def entry_score(quality,evidence,signal_at,quote_at,now):
    e=obj(evidence);path=obj(e.get('corridor'));cost=obj(e.get('cost'))
    bands=obj(obj(e.get('liquidity_path')).get('bands'))
    band=obj(bands.get('25'))
    parts=dict(flow_score(quality)['parts'])
    # Both visible sides must reach the same fixed band. Unknown is not zero resistance.
    path_points=support_points=None
    if band.get('opposing_coverage')=='full_band':
        pressure=number(band.get('opposing_to_flow_seconds'))
        hurdle=ratio(number(obj(quality).get('progress_pct')),number(cost.get('full_size_hurdle_bps')))
        if pressure is not None and pressure>=0 and hurdle is not None:
            path_points=round(12*max(0.,1-min(1.,pressure/2))+points(hurdle*100,1,2,8),3)
    if band.get('opposing_coverage')=='full_band' and band.get('support_coverage')=='full_band':
        imbalance=ratio(band.get('support_usd'),band.get('opposing_usd'))
        support_points=points(imbalance,0,2,10)
    if path.get('label')=='opposing_barrier':path_points=0.
    if obj(e.get('depth_dynamics')).get('label')=='support_withdrawal':support_points=0.
    if obj(e.get('trade_match')).get('label')=='absorption_candidate' or obj(e.get('iceberg')).get('label')=='repeated_refill_candidate':path_points=0.
    age_signal=now-signal_at;age_quote=now-quote_at
    freshness=round(2.5*max(0.,1-age_signal/1500)+2.5*max(0.,1-age_quote/250),3) if 0<=age_signal<=1500 and 0<=age_quote<=250 else 0.
    parts.update(path=path_points,support=support_points,freshness=freshness)
    out=pack(parts,ENTRY_WEIGHTS)
    out.update(accepted=e.get('accepted') is True,reason=e.get('reason','unknown'))
    return out
