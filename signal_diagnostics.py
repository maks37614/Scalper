"""Public bridge metadata; no account identity, settings, or credentials."""
import re
REASONS=('invalid_row','not_impulse','not_observed','not_futures','unsupported_market','invalid_symbol','invalid_time_or_price')

def key(s):
    return f"{s['exchange']}:{s['symbol']}:{s['direction']}:{s['signal_at']}"

def valid_time(value):
    return type(value) is int and 0<value<=9999999999999

def first_seen(signals,previous,now):
    return {key(s):previous.get(key(s),now) for s in signals}

def sanitize_source(raw):
    if not isinstance(raw,dict):return {}
    out={}
    for k in ('mtime_ms','read_at','latest_event_at'):
        if valid_time(raw.get(k)):out[k]=raw[k]
    for k in ('history_total','exported'):
        v=raw.get(k)
        if type(v) is int and 0<=v<=100000:out[k]=v
    if raw.get('kind')=='independent_market_v1':
        out['kind']='independent_market_v1'
        hints=raw.get('binance_hot_hints')
        if isinstance(hints,list):
            out['binance_hot_hints']=list(dict.fromkeys(s for s in hints[:4] if isinstance(s,str) and re.fullmatch(r'[A-Z0-9]{1,32}USDT',s)))
        hint=raw.get('binance_hot_hint')
        if isinstance(hint,str) and re.fullmatch(r'[A-Z0-9]{1,32}USDT',hint):out['binance_hot_hint']=hint
        for k in ('audit_started','audit_finished','audit_skipped','audit_active','binance_universe','universe_daily','universe_eligible','quality_enabled','quality_rejected','detected','overflow','reconnects','catalog_errors','stale_events','micro_enabled','micro_100','micro_250','micro_500','binance_catalog','binance_subscribed','binance_fresh','bybit_catalog','bybit_subscribed','bybit_fresh'):
            v=raw.get(k)
            if type(v) is int and 0<=v<=10**12:out[k]=v
        if valid_time(raw.get('universe_ticker_at')):out['universe_ticker_at']=raw['universe_ticker_at']
        reasons=raw.get('quality_reasons')
        if isinstance(reasons,dict):
            from impulse_quality import REASONS as quality_reasons
            out['quality_reasons']={k:v for k,v in reasons.items() if k in quality_reasons and type(v) is int and 0<=v<=10**12}
    exclusions=raw.get('excluded')
    if isinstance(exclusions,dict):
        out['excluded']={k:v for k,v in exclusions.items() if k in REASONS and type(v) is int and 0<=v<=25}
    return out

def timings(s,seen,now):
    activity=s['signal_at'];decision=s['decision_at']
    if not all(valid_time(v) for v in (activity,decision,now)) or not activity<=decision<=now:return None
    bridge=seen.get(key(s)) if isinstance(seen,dict) else None
    bridge=bridge if valid_time(bridge) and decision<=bridge<=now else None
    return dict(activity_ms=decision-activity,bridge_ms=bridge-decision if bridge is not None else None,
                reader_ms=now-bridge if bridge is not None else None,total_ms=now-decision)
