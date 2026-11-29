"""Causal impulse-continuation admission. Heuristic, not a forecast."""
import math
from statistics import median
from entry_potential import evaluate as potential
from entry_book_context import evaluate as book_context, corridor, depth_dynamics, capture_depth
from entry_trade_match import match as match_trades, repeated_refill
from adaptive_entry import movement_threshold
from entry_score import flow_score,entry_score

VERSION=1
REASONS=('history','weak_move','weak_delta','weak_pace','micro_missing','micro_stall','opposite_flow','retracing','weakening','inefficient','late_chase','live_flow','extended_impulse','quote_reversal','book_missing','opposing_wall','exit_depth','below_cost','bad_evidence')


def volatility(rows,end):
    ranges=[]
    for start in range(end-60,end-15,5):
        part=[r for r in rows if start<=r[0]<start+5]
        if len(part)==5:ranges.append(100*(max(r[4] for r in part)/min(r[3] for r in part)-1))
    recent=[r for r in rows if end-5<=r[0]<end]
    if len(ranges)<7 or len(recent)!=5:return None
    ranges.sort()
    return dict(baselineWindows=len(ranges),medianRangePct=median(ranges),
                p90RangePct=ranges[math.ceil(len(ranges)*.9)-1],
                recentRangePct=100*(max(r[4] for r in recent)/min(r[3] for r in recent)-1))


def window(rows,end,n,sign,micro=False,offset=0):
    end-=offset
    part=[r for r in rows if end-n<=r[0]<end]
    if len(part)<max(1,(n+1)//2) or part[-1][0]<end-(2 if micro else 1):return None
    b,s,c=(3,4,5) if micro else (5,6,7)
    usd=sum(r[b]+r[s] for r in part)
    if usd<=0:return None
    anchor=next((r[2] for r in rows if r[0]==end-n-1),part[0][1])
    progress=sign*100*(part[-1][2]/anchor-1)
    delta=sign*100*sum(r[b]-r[s] for r in part)/usd
    aggressive=usd*(1+delta/100)/2
    return dict(move=progress,delta=delta,usd=usd,events=sum(r[c] for r in part),
                efficiency=progress/(aggressive/10000) if aggressive>0 else None)


def phase_context(rows,end,duration,sign,progress,floor,recent,previous):
    """Compare non-overlapping pre-signal history; never infer an exact onset."""
    boundary=end-max(1,math.ceil(duration/1000))
    part=[r for r in rows if boundary-10<=r[0]<boundary]
    out=dict(label='unknown',coverage=len(part))
    if len(part)<8 or part[-1][0]!=boundary-1 or part[0][0]>boundary-9:return out
    prior=sign*100*(part[-1][2]/part[0][1]-1)
    usd=sum(r[5]+r[6] for r in part)
    delta=sign*100*sum(r[5]-r[6] for r in part)/usd if usd>0 else 0.
    out.update(prior_move_pct=prior,prior_delta_pct=delta,label='fresh_or_mixed')
    if prior<max(.5,2*floor,2*progress) or delta<20:return out
    out['label']='extended_continuing'
    if previous and previous['move']>=.02 and previous['usd']>0:
        pace=recent['usd']/previous['usd'];ratio=recent['move']/previous['move']
        out.update(pace_ratio=pace,progress_ratio=ratio)
        if ratio<=.65 and pace<=1.0:out['label']='extended_weakening'
    return out


def assess(signal,rows,micro_rows,at,price):
    sign=1 if signal['direction']=='up' else -1
    end=at//1000;bucket=at//50
    v=volatility(rows,end)
    out=dict(version=VERSION,at=at,accepted=False,reason='history',windows={})
    if v is None:return out,None
    route=signal['scanner_route']
    raw=(signal.get('flow_windows') or {}).get('5') if route=='flow_5s' else signal.get('shock_window') if route=='shock_1s' else signal.get('micro_window')
    if not raw:return out,v
    duration=5000 if route=='flow_5s' else 1000 if route=='shock_1s' else raw['window_ms']
    progress=sign*raw['movePct']
    baseline=max(5000.,sum(r[5]+r[6] for r in rows if end-60<=r[0]<end-15)*60/45)
    acceleration=raw['usd']*60000/duration/baseline
    threshold=movement_threshold(rows,end,duration,v,sign*raw['deltaPct'],acceleration)
    floor=threshold['applied_pct']
    out.update(progress_pct=progress,move_floor_pct=floor,delta_pct=sign*raw['deltaPct'],pace_ratio=acceleration,
               adaptive_threshold=threshold,early_relaxation_used=progress< threshold['legacy_pct'] and progress>=floor)
    def reject(reason):
        out['reason']=reason
        return out,v
    # The signal's completed window can end before the triggering trade.
    # Reject a material jump or retreat rather than chasing a stale anchor.
    drift=sign*100*(price/signal['price']-1)
    out['confirmation_drift_pct']=drift
    if drift<-.04:return reject('retracing')
    if drift>.08:return reject('late_chase')
    if progress<floor:return reject('weak_move')
    if sign*raw['deltaPct']<35:return reject('weak_delta')
    if acceleration<3:return reject('weak_pace')
    windows=out['windows']
    def compare(data,bound,n,unit,micro=False):
        w=window(data,bound,n,sign,micro);previous=window(data,bound,n,sign,micro,n)
        if w is not None and previous is not None:
            w.update(pace_ratio=w['usd']/previous['usd'],delta_change=w['delta']-previous['delta'],
                     previous_move=previous['move'],previous_usd=previous['usd'],
                     efficiency_ratio=w['efficiency']/previous['efficiency'] if w['efficiency'] is not None and previous['efficiency'] is not None and previous['efficiency']>0 else None)
        windows[str(n*unit)]=w
        return previous
    for n in (1,3,5):compare(rows,end,n,1000)
    for n in (2,5,10):old=compare(micro_rows,bucket,n,50,True)
    recent=windows['500']
    out['previous_500']=old
    latest=next((r for r in reversed(micro_rows) if r[0]<bucket),None)
    if recent is None or latest is None or not 0<=at-latest[6]<=100:return reject('micro_missing')
    if sign*100*(price/latest[2]-1)<-.04:return reject('retracing')
    for k,w in windows.items():
        if w and w['events']>=2 and w['delta']<=-25 and w['move']<=-.02:return reject('opposite_flow')
    if recent['events']<3 or recent['move']<.02 or recent['delta']<25:return reject('micro_stall')
    if old and old['move']>=.02 and old['usd']>=500:
        out['pace_500']=recent['usd']/old['usd']
        if recent['usd']>=old['usd']*.8 and old['efficiency'] and recent['efficiency'] is not None and recent['efficiency']<old['efficiency']*.35:return reject('inefficient')
        if recent['usd']<old['usd']*.5 and recent['move']<old['move']*.5:return reject('weakening')
    phase=phase_context(rows,end,duration,sign,progress,floor,recent,old)
    out['phase']=phase
    if phase['label']=='extended_weakening':return reject('extended_impulse')
    ctx=signal.get('impulse_context') or {}
    if ctx.get('label')=='retracing':return reject('retracing')
    if route=='flow_5s' and ctx.get('label') in ('weakening','stall_candidate'):return reject('weakening')
    out.update(accepted=True,reason='accepted',confirmation_price=price,
               rank=round(min(5,progress/floor)*30+sign*raw['deltaPct']*.25+min(10,recent['move']/.02)*3+recent['delta']*.15,4))
    out['flow_score']=flow_score(out)
    return out,v


def still_valid(signal,tape,at,price):
    """Withdraw only before order submission; never erase an already sent IOC."""
    sign=1 if signal['direction']=='up' else -1
    quality=signal.get('quality') or {}
    anchor=quality.get('confirmation_price',signal['price'])
    drift=sign*100*(price/anchor-1)
    if drift<-.04:return 'retracing'
    if drift>.08:return 'late_chase'
    if tape.micro is None:return 'live_flow'
    # The current bucket is incomplete, but an observed opposing burst is
    # already evidence. Do not use its volume as a completed-window signal.
    if tape.micro.rows:
        last=tape.micro.rows[-1]
        total=last[3]+last[4]
        if last[0]==at//50 and last[5]>=2 and total>0:
            delta=sign*100*(last[3]-last[4])/total
            move=sign*100*(last[2]/last[1]-1)
            if delta<=-50 and move<=-.02:return 'live_flow'
    w=window(tape.micro.rows,at//50,5,sign,True)
    if w and w['events']>=2 and w['delta']<=-25 and w['move']<=-.02:return 'live_flow'
    return None


def entry_gate(signal,q,now,position,fee,slip,book,ioc_exit=None,require_ioc=False,previous_depth=None,tape_rows=None,previous_transaction_at=None,depth_history=None):
    quality=signal.get('quality')
    evidence=dict(version=VERSION,accepted=False)
    def reject(reason):
        evidence['reason']=reason
        evidence['score']=entry_score(quality,evidence,signal['signal_at'],q[0],now)
        return reason,evidence
    if not isinstance(quality,dict) or quality.get('version')!=VERSION or quality.get('accepted') is not True:return reject('quality_bad_evidence')
    progress=quality.get('progress_pct')
    if type(progress) not in (int,float) or not math.isfinite(progress) or progress<=0:return reject('quality_bad_evidence')
    if type(quality.get('at')) is not int or not 0<=now-quality['at']<=1500:return reject('quality_bad_evidence')
    if not 0<=now-q[0]<=250:return reject('quality_quote_stale')
    if q[0]<quality['at']-100:return reject('quality_quote_reversal')
    sign=position['sign'];mid=(q[1]+q[2])/2
    drift=sign*10000*(mid/signal['price']-1)
    evidence['drift_bps']=drift
    if drift < -3:return reject('quality_quote_reversal')
    if drift > 8:return reject('quality_late_chase')
    ctx=book_context(signal,q,now,book,signal.get('impulse_context'))
    evidence['book']=ctx
    if ctx.get('book_status')!='sampled':return reject('quality_book_missing')
    if ctx.get('label')=='quote_reversal':return reject('quality_quote_reversal')
    windows=quality.get('windows');recent=windows.get('500') if isinstance(windows,dict) else None
    if not isinstance(recent,dict) or not all(type(recent.get(k)) in (int,float) and math.isfinite(recent[k]) for k in ('usd','delta')) or recent['usd']<=0 or not -100<=recent['delta']<=100:return reject('quality_bad_evidence')
    aggressive=recent['usd']*(1+recent['delta']/100)/2
    if ctx.get('label')=='stall_with_wall' or (ctx.get('label')=='opposing_wall' and ctx.get('wall_usd',0)>=2*aggressive):
        return reject('quality_opposing_wall')
    if require_ioc and (ioc_exit is None or ioc_exit.get('partial') or ioc_exit.get('filled_qty')!=position['qty']):return reject('quality_exit_depth')
    cost=potential(sign,position['entry'],q,fee,slip,position=position,book=book)
    evidence['cost']=cost
    if not cost or cost.get('current_fill_status')!='modeled':return reject('quality_exit_depth')
    hurdle=cost['full_size_hurdle_bps']
    evidence['past_progress_bps']=progress*100
    if progress*100<1.05*hurdle:return reject('quality_below_cost')
    path=corridor(book,q,sign,windows,hurdle)
    evidence['corridor']=path
    dynamics=depth_dynamics(previous_depth,capture_depth(book,q),sign,path['aggressive_usd_per_second'])
    evidence['depth_dynamics']=dynamics
    matched=match_trades(previous_depth,capture_depth(book,q),sign,tape_rows,previous_transaction_at,getattr(book,'transaction_at',None))
    evidence['trade_match']=matched
    history=depth_history if depth_history and depth_history[-1][0]==capture_depth(book,q) else None
    evidence['iceberg']=repeated_refill(history,sign,tape_rows)
    evidence['liquidity_path']=dict(bands=path['visible_path'],wall_passage=matched['wall_passage'])
    if path['label']=='opposing_barrier':return reject('quality_opposing_barrier')
    if dynamics['label'] in ('opposing_build','support_withdrawal'):return reject('quality_'+dynamics['label'])
    if matched['label']=='absorption_candidate':return reject('quality_absorption_candidate')
    if evidence['iceberg']['label']=='repeated_refill_candidate':return reject('quality_repeated_refill_candidate')
    evidence.update(accepted=True,reason='accepted')
    evidence['score']=entry_score(quality,evidence,signal['signal_at'],q[0],now)
    return None,evidence
