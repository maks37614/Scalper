"""Bounded per-instrument thresholds from completed, non-overlapping history."""
import math
from statistics import median


def profile(prior, end):
    # Only the 45 seconds preceding the most recent 15 seconds qualify.
    rows=[r for r in prior if end-60<=r[0]<end-15]
    if len(rows)<12 or len({r[0] for r in rows})!=len(rows):return None
    baseline=max(5000.,sum(r[5]+r[6] for r in rows)*60/45)
    ranges=[]
    for start in range(end-60,end-15,5):
        part=[r for r in rows if start<=r[0]<start+5]
        if len(part)==5:
            ranges.append(100*(max(r[4] for r in part)/min(r[3] for r in part)-1))
    typical=median(ranges) if len(ranges)>=7 else None
    pace=max(15000.,min(50000.,3*baseline)) if typical is not None else 50000.
    move=max(.06,min(.12,2*typical)) if typical is not None else .12
    return dict(baseline=baseline,pace_floor=pace,move_floor=move,baseline_windows=len(ranges),median_range_pct=typical)


def qualifies(five,fifteen,p):
    if p is None:return False
    pace=five['usd']*12
    return (abs(five['movePct'])>=p['move_floor'] and abs(five['deltaPct'])>=25 and
            abs(fifteen['deltaPct'])>=15 and five['movePct']*five['deltaPct']>0 and
            five['deltaPct']*fifteen['deltaPct']>0 and pace>=p['pace_floor'] and
            pace>=3*p['baseline'] and five['events']>=5)
