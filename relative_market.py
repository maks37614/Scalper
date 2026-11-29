"""Causal synchronized public-trade comparison; no correlation or causal attribution."""
import math

BENCHMARKS=('BTCUSDT','ETHUSDT')
LABELS=('unknown','benchmark_self','market_aligned','relative_strength','local_move','counter_market','mixed')

def completed_move(tape,at,duration):
    if tape is None:return None
    micro=duration==500
    unit=50 if micro else 1000
    n=duration//unit;end=at//unit
    source=getattr(tape,'micro',None) if micro else tape
    if source is None:return None
    rows=[r for r in source.rows if end-n<=r[0]<end]
    if len(rows)<(5 if micro else n):return None
    if rows[0][0]>(end-n+1 if micro else end-n) or rows[-1][0]!=(end-1):return None
    if any(b[0]<=a[0] for a,b in zip(rows,rows[1:])):return None
    last=rows[-1][6 if micro else 8]
    if not 0<=at-last<=(150 if micro else 1500):return None
    if any(not r[0]*unit<=r[6 if micro else 8]<(r[0]+1)*unit for r in rows):return None
    a,b=rows[0][1],rows[-1][2]
    if not all(math.isfinite(v) and v>0 for v in (a,b)):return None
    return round(10000*(b/a-1),6)

def context(tapes,exchange,symbol,at,sign):
    out=dict(version=1,at=at,label='unknown',windows={})
    if symbol in BENCHMARKS:
        out['label']='benchmark_self';return out
    if sign not in (-1,1):return out
    for duration in (500,1000,5000):
        values=[completed_move(tapes.get((exchange,s)),at,duration) for s in (symbol,*BENCHMARKS)]
        if any(v is None for v in values):
            out['windows'][str(duration)]=dict(label='unknown');continue
        own,btc,eth=(sign*v for v in values)
        benchmark=(btc+eth)/2
        threshold={500:2,1000:3,5000:5}[duration]
        label='mixed'
        if own>=2*threshold:
            if btc<=-threshold and eth<=-threshold:label='counter_market'
            elif abs(btc)<threshold and abs(eth)<threshold:label='local_move'
            elif btc>=threshold and eth>=threshold:
                label='relative_strength' if own>=2*max(btc,eth) and own-benchmark>=2*threshold else 'market_aligned'
        out['windows'][str(duration)]=dict(label=label,coin_bps=own,btc_bps=btc,eth_bps=eth,
                                           relative_bps=round(own-benchmark,6),end_ms=at//(50 if duration==500 else 1000)*(50 if duration==500 else 1000))
    # Five seconds gives the primary label; the micro windows remain separate evidence.
    out['label']=out['windows']['5000']['label']
    return out
