"""Read-only performance of resolved paper trades; not mark-to-market equity."""
from collections import deque
import json
import math


def performance(rows, initial=1000., chart_limit=200):
    balance=peak=initial
    max_dd_usd=max_dd_pct=0.
    wins=losses=flat=0
    gain=loss=0.
    curve=deque([(0,initial)],maxlen=chart_limit+1)
    reasons={}
    cost_losses=0; cost_loss_net=0.
    for row in rows:
        net=row['net']
        if net is None:continue
        if not math.isfinite(net):raise ValueError('invalid net')
        balance+=net;peak=max(peak,balance)
        dd=peak-balance
        max_dd_usd=max(max_dd_usd,dd)
        max_dd_pct=max(max_dd_pct,100*dd/peak if peak>0 else 0.)
        if net>0:wins+=1;gain+=net
        elif net<0:losses+=1;loss-=net
        else:flat+=1
        curve.append((wins+losses+flat,balance))
        if net<0:
            reason=row['reason'] or 'unknown'
            group=reasons.setdefault(reason,{'count':0,'net':0.})
            group['count']+=1;group['net']+=net
            try:
                p=json.loads(row['position'])
                gross=p['sign']*(row['exit']-p['entry'])*p['qty']
                if math.isfinite(gross) and gross>=0:
                    cost_losses+=1;cost_loss_net+=net
            except (ValueError,TypeError,KeyError,OverflowError):pass
    n=wins+losses+flat
    return dict(resolved=n,wins=wins,losses=losses,flat=flat,balance=balance,
                expectancy=(gain-loss)/n if n else None,
                avg_win=gain/wins if wins else None,avg_loss=loss/losses if losses else None,
                payoff=(gain/wins)/(loss/losses) if wins and losses else None,
                profit_factor=gain/loss if loss else None,
                max_dd_usd=max_dd_usd if n else None,max_dd_pct=max_dd_pct if n else None,
                curve=list(curve),loss_reasons=reasons,cost_losses=cost_losses,cost_loss_net=cost_loss_net)


def read_performance(conn):
    return performance(conn.execute('SELECT net,reason,position,exit FROM trades WHERE closed IS NOT NULL AND net IS NOT NULL ORDER BY closed,id'))


def chart_svg(points):
    if len(points)<2:return '<p>Ще немає завершених угод для графіка.</p>'
    low=min(y for _,y in points);high=max(y for _,y in points)
    pad=max((high-low)*.08,.01);low-=pad;high+=pad
    first,last=points[0][0],points[-1][0]
    path=' '.join(f'{40+720*(i-first)/max(1,last-first):.2f},{15+160*(high-y)/(high-low):.2f}' for i,y in points)
    return (f'<svg viewBox="0 0 800 210" role="img" aria-label="Графік реалізованого демобалансу" style="width:100%;max-width:900px;height:auto">'
            f'<path d="M40 15V175H760" stroke="#657184" fill="none"/>'
            f'<polyline points="{path}" stroke="#80d8c1" stroke-width="2" fill="none"/>'
            f'<text x="42" y="12" font-size="12" fill="#aab3c0">{high:.2f}</text>'
            f'<text x="42" y="190" font-size="12" fill="#aab3c0">{low:.2f}</text>'
            f'<text x="760" y="205" text-anchor="end" font-size="12" fill="#aab3c0">Угоди {first}–{last}</text></svg>')
