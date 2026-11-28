"""Bounded warm-to-cold fallback before paper entry; never reconnect an open position."""
import asyncio
import json
import time

async def close_socket(ws):
    if ws is not None:
        try:await asyncio.wait_for(ws.close(),.3)
        except Exception:pass

async def acquire(exchange,symbol,pool,deadline,connector,subscription,parse,accept,depth=False):
    warm=pool.take(exchange) if pool else None
    routes=('warm','cold') if warm is not None else ('cold',)
    for route in routes:
        ws=warm if route=='warm' else None
        handed=False
        try:
            remaining=deadline-time.monotonic()
            if remaining<=0:raise TimeoutError('entry deadline')
            # Keep time for a direct connection if an idle socket is broken.
            async with asyncio.timeout(min(.35,remaining) if route=='warm' else remaining):
                if ws is None:
                    stream=symbol.lower()+('@depth20@100ms' if depth else '@bookTicker')
                    url=f'wss://fstream.binance.com/public/ws/{stream}' if exchange=='binance' else 'wss://stream.bybit.com/v5/public/linear'
                    ws=await connector(url,remaining)
                if route=='warm' or exchange=='bybit':
                    await ws.send(json.dumps(subscription(exchange,symbol,depth)))
                while True:
                    msg=json.loads(await ws.recv())
                    if isinstance(msg,dict) and (msg.get('success') is False or 'code' in msg and 'msg' in msg):raise RuntimeError('subscription rejected')
                    q=parse(msg,route)
                    if q is not None and accept(q):
                        handed=True;return ws,q,route
        except Exception:
            if route=='cold':raise
        finally:
            if not handed:await close_socket(ws)
    raise TimeoutError('no entry quote')
