"""Experimental paper strategy. Percentages from Hunter are percentage points."""
import math

MODES=('fixed','adaptive')

def bounded(value,lo,hi):
    try:return type(value) in (int,float) and math.isfinite(value) and lo<=value<=hi
    except OverflowError:return False

def volatility(raw):
    if not isinstance(raw,dict):return None
    n=raw.get('baselineWindows');median=raw.get('medianRangePct');p90=raw.get('p90RangePct');recent=raw.get('recentRangePct')
    if type(n) is not int or not 7<=n<=9 or not all(bounded(v,0,100) for v in (median,p90,recent)) or median>p90:return None
    return dict(baselineWindows=n,medianRangePct=median,p90RangePct=p90,recentRangePct=recent)

def stop_distance(mode,evidence,spread):
    if mode not in MODES:raise ValueError('invalid strategy')
    if mode=='fixed':return .003,'fixed'
    v=volatility(evidence)
    if v is None:return None,'volatility_missing'
    # Use completed five-second ranges, never tighten below the friction floor.
    raw=max(.0015,1.5*v['p90RangePct']/100,.5*v['recentRangePct']/100,2*spread+.0005)
    if raw>.005:return None,'volatility_excess'
    return raw,'hunter_5s'

def adaptive_target(stop_fraction, quality, evidence):
    """Experimental gross price target for paper-only A/B cohorts.
    Missing evidence keeps the existing 0.9% baseline. No prediction of liquidity.
    """
    if not bounded(stop_fraction,.0015,.005) or not isinstance(quality,dict) or not isinstance(evidence,dict):
        return .009,'baseline'
    if quality.get('accepted') is not True or evidence.get('accepted') is not True:
        return .009,'baseline'
    delta=quality.get('delta_pct');pace=quality.get('pace_ratio');progress=quality.get('progress_pct')
    floor=quality.get('move_floor_pct')
    cost=evidence.get('cost') or {}
    hurdle=cost.get('full_size_hurdle_bps')
    if not (bounded(delta,0,100) and bounded(pace,0,1e9) and bounded(progress,0,100)
            and bounded(floor,.000001,100) and bounded(hurdle,0,1000)):
        return .009,'baseline'
    book=evidence.get('book') or {}
    phase=quality.get('phase') or {}
    dynamics=evidence.get('depth_dynamics') or {}
    # Do not infer a clear path beyond observed depth.
    strong=(delta>=60 and pace>=6 and progress>=1.5*floor
            and phase.get('label')=='fresh_or_mixed'
            and dynamics.get('label')=='opposing_reduced_with_progress'
            and book.get('label')!='opposing_wall')
    weak=book.get('label')=='opposing_wall' or delta<45 or pace<4
    tier=.012 if strong else .006 if weak else .009
    required=max(1.8*stop_fraction,2*hurdle/10000)
    if required>.012:return .009,'baseline_cost_limit'
    return min(.012,max(tier,required)), 'strong' if strong else 'cautious' if weak else 'normal'


def next_exit(p,quote,elapsed_ms,state,fee=.0006,slip=.0005):
    """Update only on fresh executable quotes. No market-flow claim."""
    sign=p['sign'];entry=p['entry'];original=p['stop'];target=p['target']
    stop=state.get('stop',original)
    peak=state.get('peak',quote)
    if sign*(quote-peak)>0:peak=quote
    state['peak']=peak
    # The previous stop is tested before any trailing adjustment.
    if sign*(quote-stop)<=0:return 'trailing_stop' if stop!=original else 'stop'
    if sign*(quote-target)>=0:return 'target'
    if elapsed_ms>=15000:return 'timeout'
    if p.get('base_strategy',p.get('strategy','fixed'))!='adaptive':return None
    best=sign*(peak/entry-1);move=sign*(quote/entry-1)
    if best>=.0045:
        breakeven=entry*(1+sign*fee)/(1-sign*fee)/(1-sign*slip)
        distance=max(.002,.6*p['stop_distance'])
        candidate=peak*(1-sign*distance)
        proposed=max(stop,breakeven,candidate) if sign==1 else min(stop,breakeven,candidate)
        state['stop']=proposed
        if sign*(quote-proposed)<=0:return 'trailing_stop'
    # Price-only loss of follow-through, not a trade-flow detector.
    if elapsed_ms>=5000 and best<.0015 and move<=-.0008 and best-move>=.0012:return 'price_fade'
    return None
