"""Read-only charts of observed paper quote frames; no synthetic candles."""
import html
import math
import re
from urllib.parse import urlencode

ID=re.compile(r'(binance|bybit):[A-Z0-9]{1,32}USDT:(up|down):[0-9]{1,13}\Z')

def link(trade_id):
    return '/trade?'+urlencode({'id':trade_id})

def num(value):
    return type(value) in (int,float) and math.isfinite(value)

def samples(data):
    last=-1;out=[]
    for row in data['frames']:
        if not isinstance(row,list) or len(row)!=8:raise ValueError('invalid frame')
        t,_,bid,ask,_,_,_,fill=row
        if type(t) is not int or not last<=t<=60000 or t<0 or not all(num(v) and v>0 for v in (bid,ask)) or bid>=ask:raise ValueError('invalid quote')
        if fill is not None and (not num(fill) or fill<=0):raise ValueError('invalid fill')
        out.append((t,bid,ask,fill));last=t
    return out

def net_series(data,hold):
    if type(hold) is not int or hold<0:return []
    p=data['position'];entry,qty,sign=p['entry'],p['qty'],p['sign'];fee=data['fee']
    if not all(num(v) and v>0 for v in (entry,qty)) or sign not in (-1,1) or not num(fee) or not 0<=fee<=.01:raise ValueError('invalid position')
    return [(t,None if fill is None else (sign*(fill-entry)-fee*(fill+entry))*qty) for t,_,_,fill in samples(data) if t<=hold]

def exit_quality(best,net):
    if not num(best) or not num(net):return None,None
    gap=max(0.,best-net)
    return gap,100*net/best if best>0 and 0<=net<=best else None

def chart(series,levels=(),markers=(),hold=None,unit=''):
    values=[v for _,points,_ in series for _,v in points if v is not None]+[v for _,v,_ in levels]+[v for _,v,_,_ in markers]
    times=[t for _,points,_ in series for t,_ in points]+[t for t,_,_,_ in markers]
    if not values or not times:return '<p>Немає доступних точок графіка.</p>'
    end=max(1,max(times),hold or 0);lo=min(values);hi=max(values);pad=max((hi-lo)*.08,abs(hi)*1e-8,1e-12);lo-=pad;hi+=pad
    x=lambda t:52+700*t/end
    y=lambda v:18+190*(hi-v)/(hi-lo)
    out=['<svg viewBox="0 0 880 250" role="img" aria-label="Графік спостережень" style="width:100%;height:auto;max-width:1000px">']
    if hold is not None and 0<=hold<end:out.append(f'<rect x="{x(hold):.2f}" y="18" width="{x(end)-x(hold):.2f}" height="190" fill="#657184" opacity=".14"/>')
    for i in range(5):
        v=lo+(hi-lo)*i/4;yy=y(v);out.append(f'<path d="M52 {yy:.2f}H752" stroke="#303743"/><text x="48" y="{yy+4:.2f}" text-anchor="end" font-size="10" fill="#aab3c0">{v:.5g}</text>')
        t=end*i/4;out.append(f'<text x="{x(t):.2f}" y="228" text-anchor="middle" font-size="11" fill="#aab3c0">{t/1000:.2f}с</text>')
    for label,v,color in levels:
        yy=y(v);out.append(f'<path d="M52 {yy:.2f}H752" stroke="{color}" stroke-dasharray="5 4"/><text x="760" y="{yy+4:.2f}" font-size="11" fill="{color}">{html.escape(label)}</text>')
    for label,points,color in series:
        paths=[];last=None
        for t,v in points:
            if v is None:last=None;continue
            cmd='M' if last is None or t-last>1000 else 'L'
            paths.append(f'{cmd}{x(t):.2f} {y(v):.2f}');last=t
        out.append(f'<path d="{" ".join(paths)}" fill="none" stroke="{color}" stroke-width="1.4"><title>{html.escape(label)}</title></path>')
        for t,v in points[::max(1,len(points)//100)]:
            if v is not None:out.append(f'<circle cx="{x(t):.2f}" cy="{y(v):.2f}" r="1.8" fill="{color}"><title>{html.escape(label)} {t} мс: {v:.8g} {html.escape(unit)}</title></circle>')
    for t,v,label,color in markers:
        out.append(f'<circle cx="{x(t):.2f}" cy="{y(v):.2f}" r="5" fill="{color}"><title>{html.escape(label)} {t} мс: {v:.8g}</title></circle><text x="{x(t)+7:.2f}" y="{y(v)-8:.2f}" font-size="11" fill="{color}">{html.escape(label)}</text>')
    return ''.join(out)+'</svg>'
