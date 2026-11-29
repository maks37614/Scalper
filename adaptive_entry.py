"""Conservative per-symbol early movement threshold; completed history only."""
import math


def movement_threshold(rows,end,duration,volatility,delta,pace):
    legacy=max(.25,min(.60,2*volatility['medianRangePct']*math.sqrt(duration/5000)))
    out=dict(version=1,legacy_pct=legacy,applied_pct=legacy,mode='legacy',baseline_seconds=0)
    if duration not in (100,250,500):return out
    # Baseline ends 15s before the current second, excluding the active impulse.
    history=[r for r in rows if end-60<=r[0]<end-15]
    if len({r[0] for r in history})!=len(history) or len(history)<40:return out
    ranges=sorted(100*(r[4]/r[3]-1) for r in history)
    p90=ranges[math.ceil(.9*len(ranges))-1]
    # Scaling a 1s range to a subsecond window is a heuristic, not a measured quantile.
    noise=max(2*volatility['medianRangePct']*math.sqrt(duration/5000),1.25*p90*math.sqrt(duration/1000))
    proposed=max(.20,legacy-.05,min(.60,noise))
    out.update(baseline_seconds=len(history),p90_1s_pct=p90,noise_proxy_pct=noise,proposed_pct=proposed)
    if delta>=60 and pace>=4 and proposed<legacy-1e-9:
        out.update(mode='strong_flow_early',applied_pct=proposed)
    return out
