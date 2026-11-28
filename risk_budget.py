"""Shared paper risk budget and display helpers. No reset or ledger mutation."""
import math

INITIAL=1000.
RISK=.0025
DAILY_RISK=.01
DAY_MS=86400000


def minimum_budget(equity):
    return max(.01,equity*RISK*.10)


def daily_budget(db,now):
    day=now//DAY_MS*DAY_MS
    total,pnl=db.execute('SELECT coalesce(sum(net),0),coalesce(sum(CASE WHEN closed>=? AND closed<? THEN net ELSE 0 END),0) FROM trades',(day,day+DAY_MS)).fetchone()
    equity=INITIAL+total
    limit=max(0.,DAILY_RISK*(equity-pnl))
    remaining=max(0.,limit+pnl)
    floor=minimum_budget(equity)
    return dict(equity=equity,day_pnl=pnl,limit=limit,remaining=remaining,minimum=floor,reset_at=day+DAY_MS,blocked=equity<=0 or remaining<floor)


def money(value):
    if value is None:return '—'
    if not math.isfinite(value):return '—'
    if value!=0 and abs(value)<.0000005:return f'{value:.3e}'
    return f'{value:.6f}'
