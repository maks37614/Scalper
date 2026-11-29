"""Bounded forward trade-price observation, never simulated fills or PnL."""
import json
import math

HORIZONS=(1000,3000,5000,10000,15000,30000)
MAX_TRACKS=128
PER_SYMBOL=2
MAX_SAMPLE_LAG=750

class RejectionAudit:
    def __init__(self,emit=None):
        self.tracks={};self.count=0;self.started=0;self.finished=0;self.skipped=0
        self.emit=emit if emit is not None else lambda row:print(json.dumps(row,allow_nan=False),flush=True)

    def start(self,key,reason,sign,at,price,now,event,details=None,signal_id=None):
        if sign not in (-1,1) or not 0<=now-at<=1500 or not math.isfinite(price) or price<=0:return False
        rows=self.tracks.get(key,[])
        if self.count>=MAX_TRACKS or len(rows)>=PER_SYMBOL or any(now-r['decision_at']<5000 for r in rows):
            self.skipped+=1;return False
        row=dict(exchange=key[0],symbol=key[1],direction='up' if sign==1 else 'down',
                 reason=reason,trade_at=at,decision_at=now,reference_price=price,sign=sign,
                 last_at=at,last_id=event,points={},mfe_bps=0.,mae_bps=0.,samples=0)
        if details:row['quality']=details
        if signal_id is not None:row['signal_id']=signal_id
        self.tracks.setdefault(key,[]).append(row);self.count+=1;self.started+=1
        return True

    def finish(self,key,row,status,now):
        self.tracks[key].remove(row);self.count-=1;self.finished+=1
        if not self.tracks[key]:self.tracks.pop(key)
        data={k:v for k,v in row.items() if k not in ('sign','last_id')}
        data.update(event='candidate_move_audit' if 'signal_id' in row else 'rejected_move_audit',status=status,finished_at=now,
                    missing_ms=[h for h in HORIZONS if str(h) not in row['points']],
                    price_basis='observed_public_trade_not_executable')
        self.emit(data)

    def invalidate(self,key,reason,now):
        for row in list(self.tracks.get(key,())):self.finish(key,row,reason,now)

    def update(self,key,at,price,event,now):
        rows=self.tracks.get(key)
        if not rows:return
        if not 0<=now-at<=1500:
            self.invalidate(key,'stale_trade',now);return
        for row in list(rows):
            if at<row['last_at'] or event==row['last_id']:continue
            if key[0]=='binance' and type(event) is int and type(row['last_id']) is int and event<=row['last_id']:continue
            if 'signal_id' in row and key[0]=='binance' and type(event) is int and type(row['last_id']) is int and event!=row['last_id']+1:
                self.finish(key,row,'aggregate_id_gap',now);continue
            if at-row['last_at']>2000:
                self.finish(key,row,'trade_gap',now);continue
            elapsed=at-row['trade_at']
            row['last_at']=at;row['last_id']=event
            move=row['sign']*10000*(price/row['reference_price']-1)
            if elapsed<=HORIZONS[-1]:
                row['mfe_bps']=max(row['mfe_bps'],move);row['mae_bps']=min(row['mae_bps'],move)
                row['samples']+=1
            for h in HORIZONS:
                if h<=elapsed<=h+MAX_SAMPLE_LAG and str(h) not in row['points']:
                    row['points'][str(h)]=dict(move_bps=move,observed_ms=elapsed)
            if elapsed>=HORIZONS[-1]:self.finish(key,row,'complete' if len(row['points'])==len(HORIZONS) else 'partial',now)

    def expire(self,now):
        for key,rows in list(self.tracks.items()):
            for row in list(rows):
                if now-row['decision_at']>HORIZONS[-1]+2000:self.finish(key,row,'timeout',now)
