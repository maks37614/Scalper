"""Bounded recording of accepted quote frames, not a complete exchange tape."""
import json
import math
import zlib

MAX_FRAMES=4096
MAX_BLOB=256*1024
MAX_RAW=2*1024*1024
VERSION=1

class Capture:
    def __init__(self,position,fee=.0006,slip=.0005,limit=MAX_FRAMES):
        self.position={k:position[k] for k in ('entry','qty','sign')}
        self.model=position.get('fill_model','bbo')
        self.fee=fee;self.slip=slip;self.limit=limit
        self.execution_model=position.get('entry_model')
        self.net_exit=bool(position.get('reverse_net_levels'))
        self.frames=[];self.truncated=False
    def add(self,q,elapsed,book=None):
        if self.truncated:return
        if len(self.frames)>=self.limit:
            self.truncated=True;return
        sign=self.position['sign']
        if book is not None:
            fill=book.fill(sign==-1,self.position['qty'],self.slip)
            price=fill['price'] if fill else None
        else:
            price=(q[1] if sign==1 else q[2])*(1-sign*self.slip) if self.position['qty']<=(q[3] if sign==1 else q[4]) else None
        self.frames.append([elapsed,*q,price])
    def encode(self,end_ms,end_reason):
        data=dict(version=VERSION,position=self.position,model=self.model,execution_model=self.execution_model,net_exit=self.net_exit,fee=self.fee,slip=self.slip,frames=self.frames,truncated=self.truncated,end_ms=end_ms,end_reason=end_reason)
        raw=json.dumps(data,allow_nan=False,separators=(',',':')).encode()
        if len(raw)>MAX_RAW:return None
        blob=zlib.compress(raw,1)
        return blob if len(blob)<=MAX_BLOB else None

def decode(blob):
    if len(blob)>MAX_BLOB:raise ValueError('recording too large')
    obj=zlib.decompressobj();raw=obj.decompress(blob,MAX_RAW+1)
    if len(raw)>MAX_RAW or not obj.eof or obj.unused_data or obj.unconsumed_tail:raise ValueError('invalid recording')
    data=json.loads(raw)
    if data.get('version')!=VERSION or len(data['frames'])>MAX_FRAMES:raise ValueError('unsupported recording')
    return data

class RecordedFill:
    def __init__(self,price):self.price=price
    def fill(self,buy,quantity,slip):return None if self.price is None else {'price':self.price}

def replay(data,shadow_factory):
    model=shadow_factory(data['position']);results={};last=-1
    for frame in data['frames']:
        elapsed,*values=frame
        if len(values)!=7 or type(elapsed) is not int or elapsed<last:raise ValueError('invalid frame')
        q=tuple(values[:6]);price=values[6]
        if price is not None and (not math.isfinite(price) or price<=0):raise ValueError('invalid fill')
        last=elapsed
        results.update(model.update(q,elapsed,RecordedFill(price),data['fee'],data['slip']))
    end=max(last,data['end_ms'])
    results.update(model.abort('unresolved_recording_truncated' if data['truncated'] else 'unresolved_observation_end',end))
    return results
