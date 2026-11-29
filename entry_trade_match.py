"""Bounded public tape / depth alignment. Observations, not order attribution."""
import json
import math
import os
import tempfile
from collections import deque
from signal_diagnostics import key
from entry_path import wall_passage

MAX_ROWS=128
MAX_BYTES=256*1024

class CandidateTape:
    def __init__(self,signal):
        self.identity=key(signal);self.rows=deque(maxlen=MAX_ROWS)
    def push(self,at,event,price,usd,sign):
        if self.rows and (at<self.rows[-1][0] or event<=self.rows[-1][1]):return
        self.rows.append((at,event,price,usd,sign))

def publish_tape(path,signals,tapes,now):
    entries={}
    for s in signals:
        tape=tapes.get((s['exchange'],s['symbol']))
        if tape is not None and tape.identity==key(s):
            entries[tape.identity]=list(tape.rows)
    raw=json.dumps(dict(at=now,entries=entries),allow_nan=False,separators=(',',':')).encode()
    if len(raw)>MAX_BYTES:
        raw=json.dumps(dict(at=now,entries={}),separators=(',',':')).encode()
    fd,name=tempfile.mkstemp(dir=path.parent,prefix='.tape-')
    try:
        with os.fdopen(fd,'wb') as fh:fh.write(raw)
        os.chmod(name,0o644);os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)

def read_tape(path,signal,now):
    try:
        with path.open('rb') as fh:raw=fh.read(MAX_BYTES+1)
        if len(raw)>MAX_BYTES:return None
        d=json.loads(raw)
        if type(d['at']) is not int or not 0<=now-d['at']<=250:return None
        rows=d['entries'].get(key(signal))
        if not isinstance(rows,list) or not 2<=len(rows)<=MAX_ROWS:return None
        return rows
    except (OSError,ValueError,KeyError,TypeError,AttributeError):return None

def match(previous,current,sign,rows,start,end):
    out=dict(label='unavailable',coverage='unknown',wall_passage=dict(label='unavailable',coverage='unknown'))
    if previous is None or current is None or not rows:return out
    if type(start) is not int or type(end) is not int or not 50<=end-start<=300:return out
    if current[1]<=previous[1]:return out
    if not isinstance(rows,(list,tuple)) or not 2<=len(rows)<=MAX_ROWS:return out
    last_at=last_id=None;traded={}
    for row in rows:
        if not isinstance(row,(list,tuple)) or len(row)!=5:return out
        at,event,price,usd,side=row
        if type(at) is not int or type(event) is not int or type(side) is not int or side not in (-1,1):return out
        if not all(type(x) in (float,int) and math.isfinite(x) and x>0 for x in (price,usd)):return out
        if last_at is not None and (at<last_at or event<=last_id):return out
        # A gap overlapping the interval makes coverage uncertain. Filtered
        # exchange events can cause gaps too; never interpret them as zero volume.
        if last_id is not None and event!=last_id+1 and last_at<=end and at>=start:return out
        last_at,last_id=at,event
        if start<at<end and side==sign:traded[price]=traded.get(price,0.)+usd
    if rows[0][0]>=start or rows[-1][0]<=end:return out
    # Boundary timestamps have ambiguous ordering across feeds.
    if any(row[0] in (start,end) for row in rows):return out
    out['wall_passage']=wall_passage(previous,current,sign,traded)
    before=previous[3 if sign==1 else 4];after=current[3 if sign==1 else 4]
    if not before or not after:return out
    old=dict(before);new=dict(after)
    lo=max(min(old),min(new));hi=min(max(old),max(new))
    mid=current[2]
    move=sign*(mid/previous[2]-1)*10000
    levels=[]
    for p in sorted(old.keys()|new.keys()):
        if not (lo<p<hi or (lo<=p<=hi and p in old and p in new)):continue
        if not 0<=sign*(p/mid-1)*10000<=10+1e-9:continue
        a=p*old.get(p,0.);b=p*new.get(p,0.);t=traded.get(p,0.)
        removed=max(0.,a-b)
        levels.append(dict(price=p,before_usd=a,after_usd=b,trade_usd=t,
                           trade_consistent_reduction_usd=min(t,removed),
                           unexplained_reduction_usd=max(0.,removed-t),
                           refill_proxy_usd=max(0.,t+b-a) if t>0 and a>0 else 0.))
    if not levels:return out
    totals={k:math.fsum(r[k] for r in levels) for k in ('trade_usd','trade_consistent_reduction_usd','unexplained_reduction_usd','refill_proxy_usd')}
    candidates=[r for r in levels if r['before_usd']>=10000 and r['trade_usd']>=max(20000,1.5*r['before_usd'])
                and r['after_usd']>=.7*r['before_usd'] and sign*(r['price']/mid-1)*10000<=5+1e-9]
    label='observed_mixed'
    if candidates and abs(move)<2:label='absorption_candidate'
    elif totals['trade_consistent_reduction_usd']>=10000:label='trade_consistent_reduction'
    elif totals['unexplained_reduction_usd']>=10000:label='unexplained_reduction'
    out.update(label=label,coverage='observed_aligned',interval_ms=end-start,mid_move_bps=move,
               comparable_levels=len(levels),**totals)
    if candidates:out['candidate']=max(candidates,key=lambda r:r['trade_usd'])
    return out
