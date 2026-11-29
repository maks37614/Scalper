"""Bounded warm-to-cold fallback before paper entry; never reconnect an open position."""
import asyncio
import json
import time

async def close_socket(ws,timeout=.3):
    if ws is not None:
        try:await asyncio.wait_for(ws.close(),timeout)
        except (Exception,asyncio.CancelledError):
            transport=getattr(ws,'transport',None)
            if transport is not None:transport.abort()
            if asyncio.current_task().cancelling():raise asyncio.CancelledError

async def acquire(exchange,symbol,pool,deadline,connector,subscription,parse,accept,depth=False,trace=None,seed_hot=False):
    trace={} if trace is None else trace
    started=time.monotonic()
    # Lease each route lazily, so an unused warm socket stays in its pool.
    routes=('hot','warm','cold') if pool is not None and hasattr(pool,'take_hot') else ('warm','cold') if pool is not None else ('cold',)
    for route in routes:
        seed=None
        if route=='hot' and seed_hot and hasattr(pool,'take_hot_seeded'):
            lease=await pool.take_hot_seeded(exchange,symbol)
            ws,seed=lease if lease is not None else (None,None)
        else:
            ws=await pool.take_hot(exchange,symbol) if route=='hot' else pool.take(exchange) if route=='warm' else None
        if route=='hot':trace['hot_available']=ws is not None
        if route=='warm':trace['warm_available']=ws is not None
        if route!='cold' and ws is None:continue
        handed=False
        trace['route']=route
        route_started=time.monotonic()
        try:
            remaining=deadline-time.monotonic()
            trace['phase']='deadline'
            if remaining<=0:raise TimeoutError('entry deadline')
            # A failed warm route must leave time for a direct connection.
            budget=min(.18,remaining) if route=='hot' else min(.45 if exchange=='binance' else .25,remaining) if route=='warm' else remaining
            route_deadline=min(deadline,route_started+budget)
            async with asyncio.timeout_at(route_deadline):
                if ws is None:
                    trace['phase']='connect'
                    stream=symbol.lower()+('@depth20@100ms' if depth else '@bookTicker')
                    url=f'wss://fstream.binance.com/public/ws/{stream}' if exchange=='binance' else 'wss://stream.bybit.com/v5/public/linear'
                    ws=await connector(url,max(0.,route_deadline-time.monotonic()))
                    trace['connect_ms']=round((time.monotonic()-route_started)*1000,2)
                if route=='warm' or route=='cold' and exchange=='bybit':
                    trace['phase']='subscribe'
                    await ws.send(json.dumps(subscription(exchange,symbol,depth)))
                trace['phase']='quote'
                if seed is not None:
                    # Only initialize historical book context. Never accept the seed as an entry quote.
                    seeds=seed[-2:] if isinstance(seed,list) else [seed]
                    for frame in seeds:parse(frame,route)
                    trace['hot_seed']=True;trace['hot_seed_frames']=len(seeds)
                while True:
                    msg=json.loads(await ws.recv())
                    if isinstance(msg,dict) and (msg.get('success') is False or 'code' in msg and 'msg' in msg):raise RuntimeError('subscription rejected')
                    q=parse(msg,route)
                    if time.monotonic()>=route_deadline:raise TimeoutError('quote after deadline')
                    if q is not None and accept(q):
                        if time.monotonic()>=route_deadline:raise TimeoutError('quote after deadline')
                        trace.update(phase='accepted',quote_ms=round((time.monotonic()-started)*1000,2))
                        handed=True;return ws,q,route
        except Exception as exc:
            trace['error']=type(exc).__name__
            if route=='cold':raise
            trace[route+'_failure_phase']=trace['phase']
            trace[route+'_failure_ms']=round((time.monotonic()-route_started)*1000,2)
        finally:
            if not handed:await close_socket(ws,min(.05,max(.001,deadline-time.monotonic())))
    raise TimeoutError('no entry quote')
