"""Causal route-specific continuation evidence, not a probability or entry gate."""
import math


def finite(x):
    return type(x) in (float,int) and math.isfinite(x)


def evaluate(signal,cost,context,book):
    if not isinstance(cost,dict) or not finite(cost.get('hurdle_bps')):return None
    route=signal.get('scanner_route');direction=signal.get('direction')
    if direction not in ('up','down'):return None
    sign=1 if direction=='up' else -1
    if route=='flow_5s':
        raw=signal.get('flow_windows');w=raw.get('5') if isinstance(raw,dict) else None;duration=5000
        pace=signal.get('relative_acceleration')
    elif route=='shock_1s':
        w=signal.get('shock_window');duration=1000;pace=None
    elif route in ('micro_100ms','micro_250ms','micro_500ms'):
        duration=int(route[6:-2]);w=signal.get('micro_window')
        if not isinstance(w,dict) or w.get('window_ms')!=duration:return None
        pace=w.get('pace_ratio')
    else:return None
    if not isinstance(w,dict) or not all(finite(w.get(k)) for k in ('movePct','deltaPct','usd')):return None
    if w['usd']<=0 or abs(w['deltaPct'])>100:return None
    progress=sign*w['movePct']*100;delta=sign*w['deltaPct']
    full=cost.get('full_size_hurdle_bps')
    hurdle=full if finite(full) else cost['hurdle_bps']
    hurdle_source=cost.get('hurdle_source','top_of_book')
    if hurdle<0:return None
    # This is a past-move/cost comparison, not projected future return.
    multiple=progress/hurdle if hurdle>0 else None
    flags=[]
    ctx=context if isinstance(context,dict) else {}
    bk=book if isinstance(book,dict) else {}
    if ctx.get('label') in ('weakening','retracing','stall_candidate'):flags.append(ctx['label'])
    if bk.get('label') in ('quote_reversal','stall_with_wall','opposing_wall'):flags.append(bk['label'])
    if delta<25 or progress<=0:flags.append('weak_direction')
    if cost.get('current_fill_status')=='unavailable':flags.append('exit_depth_unknown')
    if ctx.get('label') in (None,'missing'):flags.append('context_missing')
    if bk.get('book_status')!='sampled':flags.append('book_missing')
    adverse=any(x in flags for x in ('weakening','retracing','stall_candidate','quote_reversal','stall_with_wall','weak_direction'))
    if adverse:label='adverse_evidence'
    elif progress<hurdle:label='below_cost'
    elif 'opposing_wall' in flags:label='wall_risk'
    elif ctx.get('label')=='continuing' and delta>=35 and finite(pace) and pace>=3:label='aligned_evidence'
    else:label='cost_covered_history'
    return dict(version=2,label=label,route=route,window_ms=duration,progress_bps=progress,
                hurdle_source=hurdle_source,
                hurdle_bps=hurdle,progress_multiple=multiple,directional_delta_pct=delta,
                pace_ratio=pace if finite(pace) and pace>=0 else None,flags=flags)
