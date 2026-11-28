"""Observational pre-entry features from completed Hunter trade windows."""
import math


def finite(v,lo,hi):
    try:return type(v) in (int,float) and math.isfinite(v) and lo<=v<=hi
    except OverflowError:return False


def extract_flow(activity):
    if not isinstance(activity,dict) or not isinstance(activity.get('windows'),list):return None
    rows=activity['windows']
    if len(rows)>6:return None
    found={}
    for w in rows:
        if not isinstance(w,dict):return None
        seconds=w.get('seconds')
        if type(seconds) is not int or seconds not in (1,3,5,15,30,60) or seconds in found:return None
        if not finite(w.get('usd'),.01,1e13) or type(w.get('events')) is not int or not 1<=w['events']<=10000000 or not finite(w.get('deltaPct'),-100,100) or not finite(w.get('movePct'),-100,100):return None
        found[seconds]={k:w[k] for k in ('usd','events','deltaPct','movePct')}
    if not all(n in found for n in (5,15,60)):return None
    for a,b in zip(sorted(found),sorted(found)[1:]):
        x,y=found[a],found[b]
        if x['events']>y['events'] or x['usd']>y['usd']*(1+1e-9):return None
        if abs(y['usd']*y['deltaPct']/100-x['usd']*x['deltaPct']/100)>max(0,y['usd']-x['usd'])+y['usd']*1e-9:return None
    return {str(n):found[n] for n in (5,15,60)}


def assess_flow(signal,mid_move_bps):
    raw=signal.get('flow_windows')
    if not isinstance(raw,dict) or not finite(mid_move_bps,-1e6,1e6):return None
    if signal.get('direction') not in ('up','down'):return None
    windows=extract_flow({'windows':[dict(raw[k],seconds=int(k)) for k in ('5','15','60') if isinstance(raw.get(k),dict)]})
    if windows is None:return None
    a,b,c=(windows[k] for k in ('5','15','60'))
    prev=b['usd']-a['usd'];prior=c['usd']-b['usd']
    events=b['events']-a['events']
    if prev<=0 or prior<=0 or events<=0:return None
    sign=1 if signal['direction']=='up' else -1
    delta5=sign*a['deltaPct'];delta10=sign*(b['usd']*b['deltaPct']-a['usd']*a['deltaPct'])/prev
    pace=a['usd']*2/prev;event_pace=a['events']*2/events
    baseline=a['usd']*9/prior
    move5=sign*a['movePct'];move15=sign*b['movePct']
    flags=[]
    if pace>=1.5 and event_pace>=1.2 and delta5>=30 and delta5>=delta10-10 and move5>=.04:flags.append('accelerating')
    if (pace<.8 and delta5<delta10-15) or (delta5>=30 and move5<=0):flags.append('weakening')
    if move15>=.6 and (pace<1 or move5<.04):flags.append('extended')
    if mid_move_bps<-3:flags.append('retracing_after_signal')
    if mid_move_bps>3:flags.append('continued_after_signal')
    label='weakening' if 'weakening' in flags else 'extended' if 'extended' in flags else 'accelerating' if 'accelerating' in flags else 'mixed'
    return dict(version=1,label=label,flags=flags,pace_ratio=pace,event_pace_ratio=event_pace,baseline_ratio=baseline,delta5=delta5,delta_prev10=max(-100,min(100,delta10)),move5_pct=move5,move15_pct=move15,usd5=a['usd'],events5=a['events'])
