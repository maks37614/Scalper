"""One pre-subscribed Binance public socket; exclusive handoff to paper session."""
import asyncio
import json
import time
from websockets.protocol import State
from quote_entry import close_socket


def select_hint(tapes,now):
    best=None
    for (exchange,symbol),tape in tapes.items():
        if exchange!='binance' or not 0<=now-tape.last_at<=1000:continue
        rows=[r for r in list(tape.rows)[-3:] if now//1000-2<=r[0]<=now//1000]
        if not rows:continue
        usd=sum(r[5]+r[6] for r in rows)
        count=sum(r[7] for r in rows)
        if usd<2000 or count<3:continue
        move=abs(rows[-1][2]/rows[0][1]-1)*100
        if move<.04 and usd<10000:continue
        score=min(100.,usd/1000)+min(100.,move*100)
        item=(score,tape.last_at,symbol)
        if best is None or item>best:best=item
    return best[2] if best else None


class HotQuote:
    def __init__(self,connector,depth=False):
        self.connector=connector
        self.depth=depth
        self.task=None
        self.slot=None
        self.changed_at=0.
        self.symbol=None

    def update(self,symbol):
        now=time.monotonic()
        if self.task is not None and not self.task.done():
            if symbol==self.symbol or now-self.changed_at<10:return
            self.task.cancel()
            return
        if symbol is None or now-self.changed_at<2:return
        self.changed_at=now;self.symbol=symbol
        self.task=asyncio.create_task(self._run(symbol))

    async def _run(self,symbol):
        ws=None
        slot=None
        stream='depth20@100ms' if self.depth else 'bookTicker'
        try:
            ws=await self.connector(f'wss://fstream.binance.com/public/ws/{symbol.lower()}@{stream}',3)
            slot=dict(ws=ws,symbol=symbol,leased=False,received=None)
            self.slot=slot
            expected='depthUpdate' if self.depth else 'bookTicker'
            while True:
                msg=json.loads(await asyncio.wait_for(ws.recv(),timeout=5))
                if isinstance(msg,dict) and msg.get('e')==expected and msg.get('s')==symbol:
                    slot['received']=time.monotonic()
                await asyncio.sleep(0)
        except asyncio.CancelledError:raise
        except Exception:
            # Regular warm/cold route remains available.
            pass
        finally:
            if self.slot is slot:self.slot=None
            if ws is not None and (slot is None or not slot['leased']):
                await close_socket(ws)

    def ready(self):
        slot=self.slot
        return bool(slot and slot['ws'].state is State.OPEN and slot['received'] is not None and 0<=time.monotonic()-slot['received']<=1)

    async def take(self,symbol):
        slot=self.slot
        if not self.ready() or slot['symbol']!=symbol:return None
        # recv cancellation is safe in websockets. Wait for the sole reader to
        # exit before passing ownership; no cached quote is used for entry.
        slot['leased']=True;self.slot=None
        self.task.cancel()
        ws=slot['ws']
        try:
            await asyncio.gather(self.task,return_exceptions=True)
        except BaseException:
            await close_socket(ws)
            raise
        return ws

    async def stop(self):
        if self.task is not None:
            self.task.cancel()
            await asyncio.gather(self.task,return_exceptions=True)
