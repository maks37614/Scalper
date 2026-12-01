"""Public-market IOC approximation; no order endpoints or credentials."""
import asyncio
import math
import os
import time
import json
from decimal import Decimal, ROUND_DOWN
from urllib.request import Request, urlopen
from urllib.parse import urlencode
from depth_book import walk
from reverse_trade import reverse_levels


def setting(name,default,lo,hi):
    value=float(os.getenv(name,str(default)))
    if not math.isfinite(value) or not lo<=value<=hi:raise ValueError(name+' out of range')
    return value


def decimal(value):
    d=Decimal(str(value))
    if not d.is_finite() or d<0:raise ValueError('invalid instrument value')
    return d


def rules(exchange,row):
    if exchange=='binance':
        if row.get('status')!='TRADING' or row.get('contractType')!='PERPETUAL' or row.get('quoteAsset')!='USDT':return None
        filters={r['filterType']:r for r in row['filters']}
        lot=filters['LOT_SIZE'];market=filters.get('MARKET_LOT_SIZE',lot)
        step=decimal(market['stepSize']) or decimal(lot['stepSize'])
        minimum=max(decimal(lot['minQty']),decimal(market['minQty']))
        maximum=min(decimal(lot['maxQty']),decimal(market['maxQty']))
        notional=decimal(filters['MIN_NOTIONAL']['notional'])
    else:
        if row.get('status')!='Trading' or row.get('contractType')!='LinearPerpetual' or row.get('settleCoin')!='USDT':return None
        lot=row['lotSizeFilter'];step=decimal(lot['qtyStep']);minimum=decimal(lot['minOrderQty'])
        maximum=decimal(lot['maxMktOrderQty']);notional=decimal(lot['minNotionalValue'])
    if step<=0 or maximum<=0 or minimum>maximum:raise ValueError('invalid instrument bounds')
    result=dict(step=str(step),minimum=str(minimum),maximum=str(maximum),notional=str(notional))
    # Optional display metadata only: a missing price filter must not affect order admission.
    try:
        raw=filters.get('PRICE_FILTER',{}).get('tickSize') if exchange=='binance' else row.get('priceFilter',{}).get('tickSize')
        tick=decimal(raw)
        if tick>0:result['price_tick']=str(tick)
    except (ValueError,TypeError,ArithmeticError,AttributeError):pass
    return result


def round_qty(qty,rule):
    step=decimal(rule['step'])
    return float((decimal(qty)/step).to_integral_value(rounding=ROUND_DOWN)*step)


def order_qty(qty,rule,reference):
    quantity=round_qty(min(decimal(qty),decimal(rule['maximum'])),rule)
    if decimal(quantity)<decimal(rule['minimum']) or decimal(quantity)*decimal(reference)<decimal(rule['notional']):return 0.
    return quantity


def get_json(url):
    with urlopen(Request(url,headers={'User-Agent':'h00k-paper-execution/1'}),timeout=8) as response:
        raw=response.read(4*1024*1024+1)
    if len(raw)>4*1024*1024:raise ValueError('instrument data too large')
    return json.loads(raw)


def fetch_rules(exchange):
    if exchange=='binance':
        rows=get_json('https://fapi.binance.com/fapi/v1/exchangeInfo')['symbols']
    else:
        rows=[];cursor='';seen=set()
        for _ in range(12):
            doc=get_json('https://api.bybit.com/v5/market/instruments-info?'+urlencode(dict(category='linear',limit=500,cursor=cursor)))
            if doc['retCode']!=0:raise ValueError('bybit instruments error')
            rows.extend(doc['result']['list']);cursor=doc['result'].get('nextPageCursor') or ''
            if not cursor:break
            if cursor in seen:raise ValueError('repeated cursor')
            seen.add(cursor)
        else:raise ValueError('instrument pagination limit')
    result={}
    for row in rows:
        try:r=rules(exchange,row)
        except (ValueError,KeyError,TypeError,ArithmeticError):continue
        if r is not None and isinstance(row.get('symbol'),str):result[row['symbol']]=r
    if not 1<=len(result)<=2048:raise ValueError('instrument count')
    return result


class RuleCache:
    def __init__(self):self.data={}
    def get(self,exchange,symbol):
        at,rows=self.data.get(exchange,(0,{}))
        return rows.get(symbol) if 0<=time.monotonic()-at<=900 else None
    def status(self):
        now=time.monotonic()
        return {e:len(rows) if 0<=now-at<=900 else 0 for e,(at,rows) in self.data.items()}
    async def refresh(self,exchange,log):
        while True:
            try:
                rows=await asyncio.to_thread(fetch_rules,exchange)
                self.data[exchange]=(time.monotonic(),rows)
                log('execution_rules_ready',exchange=exchange,symbols=len(rows))
            except (OSError,ValueError,KeyError,TypeError,ArithmeticError) as exc:
                log('execution_rules_error',exchange=exchange,error=type(exc).__name__)
            await asyncio.sleep(300 if exchange in self.data else 15)


def entry_limit(signal,quote,sign,slip,tolerance):
    """Raw price protection fixed at submission; reserve residual slip in signal cap."""
    best=quote[2] if sign==1 else quote[1]
    signal_limit=signal['price']*(1+sign*.001)/(1+sign*slip)
    submission_limit=best*(1+sign*tolerance)
    return min(signal_limit,submission_limit) if sign==1 else max(signal_limit,submission_limit)


def ioc(q,book,buy,requested,rule,slip,tolerance,limit=None):
    """One observed arrival snapshot, never recycle its visible liquidity."""
    side=book.side(buy) if book is not None else ((q[2],q[4]),) if buy else ((q[1],q[3]),)
    if not side or requested<=0:return None
    best=side[0][0];sign=1 if buy else -1
    if limit is not None and (not math.isfinite(limit) or limit<=0):return None
    allowed=tuple((p,size) for p,size in side if sign*(p/best-1)<=tolerance and (limit is None or sign*(p-limit)<=0))
    if not allowed:return None
    filled=round_qty(min(decimal(requested),sum((decimal(size) for _,size in allowed),Decimal(0))),rule)
    if filled<=0:return None
    fill=walk(allowed,filled,buy,slip)
    if fill is None:return None
    remaining=max(Decimal(0),decimal(requested)-decimal(filled))
    return dict(fill,requested_qty=requested,filled_qty=filled,remaining_qty=float(remaining),partial=remaining>0,submission_limit=limit)


def apply_entry(plan,fill,fee,slip,budget,equity):
    """A submitted IOC may fill worse; never silently discard a filled trade."""
    entry=fill['price'];qty=fill['filled_qty'];sign=plan['sign']
    if plan.get('reverse_net_levels'):
        stop,target=reverse_levels(entry,sign,fee,slip)
    elif plan.get('reverse_fixed_levels'):
        stop=entry*(1-sign*.003);target=entry*(1+sign*.003)
    elif plan.get('quality_version'):
        stop=entry*(plan['stop']/plan['entry']);target=entry*(plan['target']/plan['entry'])
    else:stop,target=plan['stop'],plan['target']
    stopfill=stop*(1-sign*slip)
    risk=qty*(sign*(entry-stopfill)+fee*(entry+stopfill))
    return dict(plan,entry=entry,stop=stop,target=target,qty=qty,entry_fill=fill,fee=fee,
                strategy=plan['strategy'].replace('reverse_market_','reverse_exec_',1),
                entry_model='delayed_ioc_depth',planned_risk=plan['planned_risk'],
                arrival_stop_risk=risk,risk_overrun=risk>budget or entry*qty>equity,
                stop_distance=abs(stop/entry-1),
                entry_delta_bps=sign*(entry/(plan.get('original_plan') or plan)['entry']-1)*10000)


def net_pnl(position,fill,fee):
    qty=fill['filled_qty'];entry=position['entry'];price=fill['price']
    return (position['sign']*(price-entry)-fee*(price+entry))*qty
