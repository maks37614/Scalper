"""Standalone paper-only trading. No keys, authenticated calls or order endpoints."""
import asyncio, fcntl, json, math, os, re, signal, sqlite3, time
from pathlib import Path
from warm_quotes import WarmPool, connect, subscription
from strategy import MODES, stop_distance, next_exit, adaptive_target
from trade_flow import Flow, collect, should_exit
from depth_book import DepthBook
from liquidity import LiquidityAudit
from market_audit import Vacuum, ImpulseAudit
from entry_audit import assess
from shadow import Shadow, VARIANTS
from replay_capture import Capture
from signal_diagnostics import sanitize_source, timings, key as signal_key, valid_time
from quote_entry import acquire, close_socket
from recovery import init as init_recovery, state as recovery_state
from risk_shadow import RiskShadow
from polling import SnapshotCache, IdleGate
from position_audit import PositionAudit
from fast_impulse import live_candidate,DECISION_TTL
from risk_budget import INITIAL,RISK,minimum_budget,daily_budget
from reverse_trade import reverse_plan, reverse_net_exit
from paper_execution import RuleCache,setting,order_qty,ioc,apply_entry,net_pnl,entry_limit
from impulse_quality import entry_gate
from entry_score import selection_key
from adaptive_stop import structural_distance
from entry_book_context import capture_depth, hot_pair_usable
from entry_trade_match import read_tape
from market_universe import admitted as universe_admitted

NOW=lambda:int(time.time()*1000)
SIGNALS=Path(os.getenv('SIGNALS_FILE','/signals/signals.json'))
SIGNAL_CACHE=SnapshotCache()
DB=os.getenv('TRADER_DB','/data/trader.sqlite3')
FEE=.0006; SLIP=.0005; STOP=.003; TARGET=.009; MAX_HOLD=15000
STRATEGY=os.getenv('SCALPER_STRATEGY','fixed')
QUALITY=os.getenv('SCALPER_QUALITY','0')=='1'
BINANCE_ONLY=os.getenv('SCALPER_BINANCE_UNIVERSE','0')=='1'
REVERSE=not QUALITY and os.getenv('SCALPER_REVERSE','0')=='1'
EXECUTION=(REVERSE or QUALITY) and os.getenv('SCALPER_REALISTIC_EXECUTION','1')=='1'
ENTRY_DELAY=setting('SCALPER_ENTRY_DELAY_MS',100,0,1000)
EXIT_DELAY=setting('SCALPER_EXIT_DELAY_MS',100,0,1000)
IOC_TOLERANCE=setting('SCALPER_IOC_TOLERANCE_BPS',50,1,1000)/10000
FEES={e:setting('SCALPER_'+e.upper()+'_TAKER_FEE',FEE,0,.01) for e in (('binance',) if BINANCE_ONLY else ('binance','bybit'))}
RULES=RuleCache()
STRATEGY_LABEL=('quality_exec_structural_'+STRATEGY if EXECUTION else 'quality_structural_'+STRATEGY) if QUALITY else ('reverse_exec_net30_30_'+STRATEGY if EXECUTION else 'reverse_market_net30_30_'+STRATEGY if REVERSE else STRATEGY)
ADAPTIVE_TARGET=QUALITY and STRATEGY=='adaptive' and os.getenv('SCALPER_ADAPTIVE_TARGET','0')=='1'
if ADAPTIVE_TARGET:STRATEGY_LABEL+='_target_v1'
FLOW_EXIT=os.getenv('SCALPER_FLOW_EXIT','0')=='1'
DEPTH=os.getenv('SCALPER_DEPTH','0')=='1'
SHADOW=os.getenv('SCALPER_SHADOW','1')=='1'
REPLAY=os.getenv('SCALPER_REPLAY','1')=='1'
TIMEOUT_AUDIT=os.getenv('SCALPER_TIMEOUT_AUDIT','1')=='1'
TIMEOUT_AUDIT_END_MS=25500
RISK_SHADOW=os.getenv('SCALPER_RISK_SHADOW','0')=='1'

def pos(x):
    try: return type(x) in (int,float) and math.isfinite(x) and x>0
    except OverflowError: return False

def fresh(at,now,limit): return type(at) is int and 0<=now-at<=limit

def process_lock(path):
    fd=os.open(path+'.lock',os.O_CREAT|os.O_RDWR,0o600)
    try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BaseException:
        os.close(fd);raise
    return fd

def signal_shape(s):
    return isinstance(s,dict) and s.get('exchange') in ('binance','bybit') and s.get('direction') in ('up','down') and isinstance(s.get('symbol'),str) and bool(re.fullmatch(r'[A-Z0-9]{1,32}USDT',s['symbol'])) and pos(s.get('price')) and type(s.get('signal_at')) is int and type(s.get('decision_at')) is int and 0<s['signal_at']<=s['decision_at']<=9999999999999

def eligible(s,now):
    return signal_shape(s) and live_candidate(s,now) and (not BINANCE_ONLY or universe_admitted(s,now))

def ident(s): return f"{s['exchange']}:{s['symbol']}:{s['direction']}:{s['signal_at']}"

def parse_quote(exchange,symbol,m):
    try:
        if not isinstance(m,dict): return None
        if exchange=='binance':
            if m.get('e')!='bookTicker' or m.get('s')!=symbol: return None
            q=(int(m['E']),float(m['b']),float(m['a']),float(m['B']),float(m['A']),int(m['u']))
        else:
            if m.get('topic')!=f'orderbook.1.{symbol}' or m.get('type')!='snapshot': return None
            d=m['data']; b,a=d['b'][0],d['a'][0]
            if d.get('s')!=symbol: return None
            q=(int(m['ts']),float(b[0]),float(a[0]),float(b[1]),float(a[1]),int(d['u']))
        if not all(pos(x) for x in q) or q[1]>=q[2]: return None
        return q
    except (KeyError,ValueError,TypeError,IndexError,OverflowError,AttributeError): return None

def plan(s,q,equity,now,risk_budget=None,mode='fixed',book=None):
    return plan_checked(s,q,equity,now,risk_budget,mode,book)[0]

def plan_checked(s,q,equity,now,risk_budget=None,mode='fixed',book=None,reverse=False,fee=FEE):
    if reverse:
        original,reason=plan_checked(s,q,equity,now,risk_budget,mode,book,fee=fee)
        if original is None:return None,reason
        budget=equity*RISK if risk_budget is None else min(equity*RISK,risk_budget)
        return reverse_plan(original,s,q,equity,budget,fee,SLIP,book)
    if not eligible(s,now): return None,'signal_expired'
    if not fresh(q[0],now,1000) or q[0]<s['signal_at']-250: return None,'quote_stale'
    _,bid,ask,bqty,aqty,_=q
    if not all(pos(x) for x in (bid,ask,bqty,aqty,equity)) or ask<=bid: return None,'invalid_quote'
    spread=(ask-bid)/((ask+bid)/2)
    if spread>.0008: return None,'spread'
    sign=1 if s['direction']=='up' else -1
    entry=(ask if sign==1 else bid)*(1+sign*SLIP)
    if abs(entry/s['price']-1)>.001: return None,'price_deviation'
    distance,source=stop_distance(mode,s.get('volatility'),spread)
    if distance is None:return None,source
    stop_context=None
    if mode=='adaptive' and isinstance(s.get('quality'),dict) and s['quality'].get('accepted') is True and book is not None:
        distance,stop_context=structural_distance(s,q,book,sign,distance,spread)
        if distance is None:return None,'structural_stop_excess'
        if distance>stop_context['baseline']:source='structural_pivot'
    # Size against the maximum allowed entry price so walking the book cannot enlarge modeled risk.
    bound=s['price']*1.001 if book is not None else entry
    bound_stop=bound*(1-sign*distance)*(1-sign*SLIP)
    budget=equity*RISK if risk_budget is None else min(equity*RISK,risk_budget)
    if not pos(budget):return None,'risk_budget'
    if budget<minimum_budget(equity):return None,'risk_budget_below_minimum'
    qty=min(equity/bound,budget/(abs(bound-bound_stop)+fee*(bound+bound_stop)))
    if not pos(qty): return None,'risk_budget'
    fill=None
    if book is not None:
        fill=book.fill(sign==1,qty,SLIP)
        if fill is None:return None,'entry_depth'
        entry=fill['price']
        if abs(entry/s['price']-1)>.001:return None,'price_deviation_depth'
        if fill['impact_bps']>5:return None,'depth_impact'
    elif qty>(aqty if sign==1 else bqty):return None,'entry_depth'
    stop=entry*(1-sign*distance);target=entry*(1+sign*TARGET)
    return dict(entry=entry,stop=stop,target=target,qty=qty,sign=sign,opened_at=now,strategy=mode,stop_distance=distance,stop_source=source,stop_context=stop_context,fill_model='depth' if book else 'bbo',entry_fill=fill),None

def exit_reason(p,q,now):
    sign=p['sign'];quote=q[1] if sign==1 else q[2]
    return 'stop' if sign*(quote-p['stop'])<=0 else 'target' if sign*(quote-p['target'])>=0 else 'timeout' if now-p['opened_at']>=MAX_HOLD else None

def exit_plan(p,q,now,latched=None,book=None):
    _,bid,ask,bqty,aqty,_=q; sign=p['sign']; quote=bid if sign==1 else ask
    reason=latched or (reverse_net_exit(p,q,now-p['opened_at'],p.get('fee',FEE),SLIP,book)[0] if p.get('reverse_net_levels') else exit_reason(p,q,now))
    if not reason:return None
    if book is not None:
        fill=book.fill(sign==-1,p['qty'],SLIP)
        if fill is None:return ('unresolved_depth',None,None)
        price=fill['price']
    else:
        if p['qty']>(bqty if sign==1 else aqty):return ('unresolved_depth',None,None)
        price=quote*(1-sign*SLIP)
    net=sign*(price-p['entry'])*p['qty']-p.get('fee',FEE)*(price+p['entry'])*p['qty']
    return reason,price,net

class Ledger:
    def __init__(self,path):
        self.db=sqlite3.connect(path); self.db.execute('PRAGMA journal_mode=WAL');self.db.execute('PRAGMA synchronous=FULL')
        self.db.executescript('''CREATE TABLE IF NOT EXISTS trades(id TEXT PRIMARY KEY, signal TEXT NOT NULL, opened INTEGER NOT NULL, position TEXT NOT NULL, closed INTEGER, reason TEXT, exit REAL, net REAL); CREATE TABLE IF NOT EXISTS attempts(id TEXT PRIMARY KEY, at INTEGER NOT NULL);''')
        with self.db:
            init_recovery(self.db)
            self.db.execute('CREATE TABLE IF NOT EXISTS diagnostics(key TEXT PRIMARY KEY, value TEXT NOT NULL)')
            self.db.execute('CREATE TABLE IF NOT EXISTS outcomes(id TEXT PRIMARY KEY, at INTEGER NOT NULL, symbol TEXT NOT NULL, exchange TEXT NOT NULL, outcome TEXT NOT NULL)')
            self.db.execute('CREATE TABLE IF NOT EXISTS observations(id TEXT PRIMARY KEY, at INTEGER NOT NULL, age_ms INTEGER NOT NULL, reason TEXT NOT NULL)')
            self.db.execute('CREATE INDEX IF NOT EXISTS trades_closed_idx ON trades(closed)')
            self.db.execute('CREATE INDEX IF NOT EXISTS trades_opened_idx ON trades(opened)')
            self.db.execute("CREATE INDEX IF NOT EXISTS trades_unresolved_idx ON trades(reason) WHERE reason LIKE 'unresolved%'")
            for table in ('observations','outcomes','attempts'):
                self.db.execute(f'CREATE INDEX IF NOT EXISTS {table}_at_idx ON {table}(at)')
            self.db.execute('CREATE TABLE IF NOT EXISTS execution_metrics(id TEXT PRIMARY KEY, route TEXT NOT NULL, decision_age_ms INTEGER NOT NULL, quote_age_ms INTEGER NOT NULL, best_bps REAL, worst_bps REAL, hold_ms INTEGER)')
            self.db.execute('CREATE TABLE IF NOT EXISTS flow_metrics(id TEXT PRIMARY KEY, evidence TEXT NOT NULL)')
            self.db.execute('CREATE TABLE IF NOT EXISTS depth_metrics(id TEXT PRIMARY KEY, evidence TEXT NOT NULL)')
            self.db.execute('CREATE TABLE IF NOT EXISTS entry_metrics(id TEXT PRIMARY KEY, at INTEGER NOT NULL, evidence TEXT NOT NULL)')
            self.db.execute('CREATE INDEX IF NOT EXISTS entry_metrics_at_idx ON entry_metrics(at)')
            self.db.execute('CREATE TABLE IF NOT EXISTS signal_latency(id TEXT PRIMARY KEY, at INTEGER NOT NULL, activity_ms INTEGER, bridge_ms INTEGER, reader_ms INTEGER, total_ms INTEGER)')
            self.db.execute('CREATE INDEX IF NOT EXISTS signal_latency_at_idx ON signal_latency(at)')
            self.db.execute('CREATE TABLE IF NOT EXISTS shadow_results(id TEXT NOT NULL, variant TEXT NOT NULL, at INTEGER NOT NULL, reason TEXT, net REAL, exit REAL, hold_ms INTEGER, PRIMARY KEY(id,variant))')
            self.db.execute('CREATE INDEX IF NOT EXISTS shadow_at_idx ON shadow_results(at)')
            self.db.execute('CREATE TABLE IF NOT EXISTS risk_shadow_results(id TEXT NOT NULL, variant TEXT NOT NULL, at INTEGER NOT NULL, model TEXT NOT NULL, position TEXT, risk REAL, reason TEXT, net REAL, exit REAL, hold_ms INTEGER, PRIMARY KEY(id,variant))')
            self.db.execute('CREATE INDEX IF NOT EXISTS risk_shadow_at_idx ON risk_shadow_results(at)')
            self.db.execute("UPDATE risk_shadow_results SET reason='unresolved_restart' WHERE reason IS NULL")
            self.db.execute('CREATE TABLE IF NOT EXISTS replay_records(id TEXT PRIMARY KEY, at INTEGER NOT NULL, frames INTEGER NOT NULL, truncated INTEGER NOT NULL, payload BLOB NOT NULL)')
            self.db.execute('CREATE INDEX IF NOT EXISTS replay_at_idx ON replay_records(at)')
            self.db.execute('DELETE FROM replay_records WHERE at<?',(NOW()-7*86400000,))
            self.db.execute("UPDATE shadow_results SET reason='unresolved_restart' WHERE reason IS NULL")
            now=NOW()
            # Repair legacy interrupted transactions and keep the outcome consistent with the trade.
            for key,raw,reason,closed in self.db.execute("SELECT id,signal,reason,closed FROM trades WHERE (closed IS NULL OR closed>=?) AND (closed IS NULL OR NOT EXISTS (SELECT 1 FROM outcomes WHERE outcomes.id=trades.id) OR reason != (SELECT outcome FROM outcomes WHERE outcomes.id=trades.id))",(now-7*86400000,)).fetchall():
                # Only reconcile recent rows to avoid resurrecting the retention window.
                if closed is not None and closed < now-7*86400000: continue
                s=json.loads(raw)
                if closed is None:
                    reason='unresolved_restart'
                    self.db.execute('UPDATE trades SET closed=?,reason=? WHERE id=?',(now,reason,key))
                self._record(s,reason,closed or now)
            self.db.execute("UPDATE observations SET reason='interrupted_before_attempt' WHERE reason='available'")
            self.db.execute("UPDATE outcomes SET outcome='interrupted_attempt' WHERE outcome='attempt'")
    def observe(self,s,now,reason,seen=None):
        with self.db:
            inserted=self.db.execute('INSERT OR IGNORE INTO observations VALUES (?,?,?,?)',(ident(s),now,now-s['decision_at'],reason)).rowcount
            sample=timings(s,seen,now) if inserted else None
            if sample is not None:self.db.execute('INSERT OR IGNORE INTO signal_latency VALUES (?,?,?,?,?,?)',(ident(s),now,sample['activity_ms'],sample['bridge_ms'],sample['reader_ms'],sample['total_ms']))
            self.db.execute('DELETE FROM observations WHERE at<?',(now-7*86400000,))
            self.db.execute('DELETE FROM signal_latency WHERE at<?',(now-7*86400000,))
    def observed_outcome(self,s,reason):
        with self.db: self.db.execute('UPDATE observations SET reason=? WHERE id=?',(reason,ident(s)))
    def missed_if_available(self,s,reason):
        with self.db: self.db.execute("UPDATE observations SET reason=? WHERE id=? AND reason='available'",(reason,ident(s)))
    def block_reason(self,now):
        recovery=recovery_state(self.db,now)
        if recovery['pending']:return 'unresolved_halt'
        if recovery['blocked_until'] is not None:return 'recovery_day_halt'
        if self.db.execute('SELECT 1 FROM trades WHERE closed IS NULL LIMIT 1').fetchone():return 'position_open'
        risk=daily_budget(self.db,now)
        if risk['equity']<=0 or risk['remaining']<=0:return 'daily_risk_halt'
        if risk['blocked']:return 'daily_risk_floor'
        last=self.db.execute('SELECT coalesce(max(opened),0) FROM trades').fetchone()[0]
        if now-last<30000:return 'cooldown'
        return None
    def _record(self,s,outcome,at):
        self.db.execute('INSERT OR REPLACE INTO outcomes VALUES (?,?,?,?,?)',(ident(s),at,s['symbol'],s['exchange'],outcome))
    def _entry_metrics(self,s,evidence):
        if evidence is not None:
            self.db.execute('INSERT OR REPLACE INTO entry_metrics VALUES (?,?,?)',(ident(s),NOW(),json.dumps(evidence,allow_nan=False)))
    def record(self,s,outcome,evidence=None):
        with self.db:
            self._record(s,outcome,NOW())
            self._entry_metrics(s,evidence)
            cutoff=NOW()-7*86400000
            self.db.execute('DELETE FROM outcomes WHERE at<?',(cutoff,))
            self.db.execute('DELETE FROM entry_metrics WHERE at<? AND NOT EXISTS (SELECT 1 FROM trades WHERE trades.id=entry_metrics.id)',(cutoff,))
    def diagnostics(self,**data):
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO diagnostics VALUES (?,?)',('runtime',json.dumps(data,allow_nan=False)))
    def remaining_risk(self,now):
        return daily_budget(self.db,now)['remaining']
    def reserve(self,s,now):
        with self.db:
            self.db.execute('DELETE FROM attempts WHERE at<?',(now-86400000,))
            return self.db.execute('INSERT OR IGNORE INTO attempts VALUES (?,?)',(ident(s),now)).rowcount==1
    def equity(self): return INITIAL+self.db.execute('SELECT coalesce(sum(net),0) FROM trades').fetchone()[0]
    def can_trade(self,now): return self.block_reason(now) is None
    def open(self,s,p,route='unknown',quote_at=None,evidence=None,shadow=False):
        with self.db:
            self.db.execute('INSERT INTO trades(id,signal,opened,position) VALUES(?,?,?,?)',(ident(s),json.dumps(s,allow_nan=False),p['opened_at'],json.dumps(p,allow_nan=False)))
            self._record(s,'entry',p['opened_at'])
            self._entry_metrics(s,evidence)
            if shadow:
                self.db.executemany('INSERT INTO shadow_results(id,variant,at) VALUES (?,?,?)',[(ident(s),v[0],p['opened_at']) for v in VARIANTS])
            self.db.execute('INSERT INTO execution_metrics(id,route,decision_age_ms,quote_age_ms) VALUES(?,?,?,?)',(ident(s),route,p['opened_at']-s['decision_at'],p['opened_at']-quote_at if quote_at is not None else -1))
    def save_replay(self,s,capture,end_ms,end_reason):
        payload=capture.encode(end_ms,end_reason)
        if payload is None:return False
        now=NOW()
        with self.db:
            self.db.execute('INSERT OR IGNORE INTO replay_records VALUES (?,?,?,?,?)',(ident(s),now,len(capture.frames),int(capture.truncated),payload))
            self.db.execute('DELETE FROM replay_records WHERE at<?',(now-7*86400000,))
            self.db.execute('DELETE FROM replay_records WHERE id NOT IN (SELECT id FROM replay_records ORDER BY at DESC,id DESC LIMIT 200)')
        return True
    def risk_shadow_open(self,s,experiment,model,at):
        with self.db:
            self.db.executemany('INSERT INTO risk_shadow_results(id,variant,at,model,position,risk,reason,hold_ms) VALUES (?,?,?,?,?,?,?,?)',[(ident(s),name,at,model,json.dumps(state['p'],allow_nan=False) if state['p'] else None,state['p']['risk'] if state['p'] else None,state['result']['reason'] if state['result'] else None,0 if state['result'] else None) for name,state in experiment.states.items()])
    def risk_shadow_results(self,s,results):
        if not results:return
        with self.db:
            self.db.executemany('UPDATE risk_shadow_results SET reason=?,net=?,exit=?,hold_ms=? WHERE id=? AND variant=? AND reason IS NULL',[(r['reason'],r['net'],r['exit'],r['hold_ms'],ident(s),name) for name,r in results])
    def shadow_results(self,s,results):
        if not results:return
        with self.db:
            self.db.executemany('UPDATE shadow_results SET reason=?,net=?,exit=?,hold_ms=? WHERE id=? AND variant=? AND reason IS NULL',[(r['reason'],r['net'],r['exit'],r['hold_ms'],ident(s),name) for name,r in results])
    def close(self,s,reason,price=None,net=None,metrics=None,flow=None,depth=None):
        if reason.startswith('unresolved'):
            if price is not None or net is not None: raise ValueError('unresolved fill cannot have pnl')
        elif reason not in ('stop','target','timeout','trailing_stop','price_fade','flow_reversal') or not pos(price) or type(net) not in (float,int) or not math.isfinite(net):
            raise ValueError('invalid resolved fill')
        now=NOW()
        with self.db:
            changed=self.db.execute('UPDATE trades SET closed=?,reason=?,exit=?,net=? WHERE id=? AND closed IS NULL',(now,reason,price,net,ident(s))).rowcount
            if changed:
                self._record(s,reason,now)
                if metrics is not None:self.db.execute('UPDATE execution_metrics SET best_bps=?,worst_bps=?,hold_ms=? WHERE id=?',(*metrics,ident(s)))
                if flow is not None:self.db.execute('INSERT OR REPLACE INTO flow_metrics VALUES (?,?)',(ident(s),json.dumps(flow,allow_nan=False)))
                if depth is not None:self.db.execute('INSERT OR REPLACE INTO depth_metrics VALUES (?,?)',(ident(s),json.dumps(depth,allow_nan=False)))
        return bool(changed)
    def summary(self):
        n,w,l,unresolved,net,gain,loss=self.db.execute("SELECT count(*),coalesce(sum(net>0),0),coalesce(sum(net<0),0),coalesce(sum(reason LIKE 'unresolved%'),0),coalesce(sum(net),0),coalesce(sum(CASE WHEN net>0 THEN net END),0),coalesce(-sum(CASE WHEN net<0 THEN net END),0) FROM trades").fetchone()
        return dict(mode='paper',entries=n,wins=w,losses=l,unresolved=unresolved,net=round(net,6),equity=round(INITIAL+net,6),profit_factor=gain/loss if loss else None)

def log(event,**kwargs): print(json.dumps(dict(event=event,at=NOW(),**kwargs),allow_nan=False),flush=True)

async def session(s,ledger,pool=None):
    p=None; opened=False; finalized=False; ws=None; best=worst=None; opened_monotonic=None; latched=None; depth_deadline=None; exit_state={}; flow=None; flow_task=None; flow_evidence=None
    started=time.monotonic(); trace={}; exchange=s['exchange']; symbol=s['symbol']
    fee=FEES[exchange] if EXECUTION else FEE;rule=RULES.get(exchange,symbol) if EXECUTION else None
    exit_arrival=None;exit_trigger_at=None;quality_evidence=None;limit=None;previous_depth=None;previous_transaction_at=None;depth_history=[]
    route='cold';book=DepthBook(exchange,symbol) if DEPTH else None;depth_evidence=None;liquidity=None;impulse=None;opposing=None;support=None;shadow=None;risk_shadow=None;capture=None;position_audit=None;capture_end='observation_end';timeout_audit_until=None
    def quote_from(msg):return book.update(msg) if book is not None else parse_quote(exchange,symbol,msg)
    def retain_depth(q):
        if QUALITY and book is not None and q is not None:
            snapshot=capture_depth(book,q)
            if snapshot is not None:
                depth_history.append((snapshot,book.transaction_at));del depth_history[:-3]
    def choose_exit(q,elapsed):
        if not p.get('reverse_net_levels'):
            return next_exit(p,q[1] if p['sign']==1 else q[2],elapsed,exit_state,fee,SLIP)
        fill=ioc(q,book,p['sign']==-1,p['qty'],rule,SLIP,IOC_TOLERANCE) if EXECUTION else None
        reason,value,source=reverse_net_exit(p,q,elapsed,fee,SLIP,book,fill,EXECUTION)
        if reason:
            depth_evidence['net_trigger']=dict(reason=reason,net_pct=value*100,source=source,elapsed_ms=elapsed)
        return reason
    def evidence(q,now,position=None):
        result=assess(s,q,now,SLIP,position,book=book,fee=fee,reverse=REVERSE) or {}
        result['acquisition']=dict(trace,session_ms=round((time.monotonic()-started)*1000,2))
        if QUALITY:
            result['quality']=dict(signal=s.get('quality'),entry=quality_evidence)
            if position is not None:result['stop_context']=position.get('stop_context')
        return result
    try:
        if QUALITY and not (isinstance(s.get('quality'),dict) and s['quality'].get('accepted') is True):
            ledger.record(s,'quality_bad_evidence',dict(scanner_route=s.get('scanner_route'),quality=s.get('quality')));return
        if EXECUTION and (not DEPTH or rule is None):
            ledger.record(s,'execution_rules_missing' if DEPTH else 'execution_depth_required');return
        remaining=(s['decision_at']+DECISION_TTL-NOW())/1000
        if remaining<=0:
            ledger.record(s,'signal_expired');return
        async with asyncio.timeout(min(1,remaining)) as admission_timeout:
            parse_route=None;last_quote=None
            def entry_parse(msg,attempt_route):
                nonlocal book,parse_route,last_quote,previous_depth,previous_transaction_at
                if attempt_route!=parse_route:
                    book=DepthBook(exchange,symbol) if DEPTH else None
                    parse_route=attempt_route;last_quote=None;previous_depth=None;previous_transaction_at=None;depth_history.clear()
                old=capture_depth(book,last_quote) if QUALITY and attempt_route=='hot' and book is not None and last_quote is not None else None
                old_tx=book.transaction_at if old is not None else None
                result=quote_from(msg)
                if result is not None:
                    previous_depth=old;previous_transaction_at=old_tx;last_quote=result
                    retain_depth(result)
                return result
            def accept(q):
                now=NOW()
                return fresh(q[0],now,250 if QUALITY else 1000) and q[0]>=s['signal_at']-250
            ws,q,route=await acquire(exchange,symbol,pool,time.monotonic()+min(1,remaining),connect,subscription,entry_parse,accept,DEPTH,trace=trace,seed_hot=QUALITY and DEPTH)
            if QUALITY and book is not None:
                reuse=route=='hot' and hot_pair_usable(previous_depth,capture_depth(book,q),s['signal_at'],NOW())
                trace['depth_sample_source']='hot_pair' if reuse else 'post_acquisition'
                if reuse:trace['depth_sample_wait_ms']=0.
                else:
                    previous_depth=capture_depth(book,q)
                    previous_transaction_at=book.transaction_at
                # Spend at most 120ms and reserve 40ms of the original admission deadline.
                left=min(.12,max(0.,admission_timeout.when()-time.monotonic()-.04))
                if not reuse and previous_depth is not None and left>=.05:
                    sample_started=time.monotonic()
                    try:
                        async with asyncio.timeout(left):
                            while True:
                                candidate=quote_from(json.loads(await ws.recv()))
                                if candidate is None:continue
                                q=candidate;retain_depth(q)
                                if fresh(q[0],NOW(),250) and q[0]-previous_depth[0]>=50:break
                    except TimeoutError:pass
                    trace['depth_sample_wait_ms']=round((time.monotonic()-sample_started)*1000,2)
                trace['depth_sample_interval_ms']=q[0]-previous_depth[0] if previous_depth else None
            current,status,_=read_signals(NOW())
            now=NOW()
            if status!='ok' or not any(signal_shape(x) and ident(x)==ident(s) and x==s for x in current):
                ledger.record(s,'signal_withdrawn',evidence(q,now));return
            if not ledger.can_trade(now):
                ledger.record(s,'risk_or_position_block',evidence(q,now));return
            p,rejection=plan_checked(s,q,ledger.equity(),now,ledger.remaining_risk(now),STRATEGY,book,reverse=REVERSE,fee=fee)
            if not p:
                ledger.record(s,rejection,evidence(q,now));log('rejected_quote',symbol=symbol,reason=rejection,route=route);return
            if QUALITY:
                if EXECUTION:
                    requested=order_qty(p['qty'],rule,(q[1]+q[2])/2)
                    if requested<=0:
                        ledger.record(s,'execution_order_minimum',evidence(q,NOW(),p));return
                    p['qty']=requested
                    limit=entry_limit(s,q,p['sign'],SLIP,IOC_TOLERANCE)
                    preview=ioc(q,book,p['sign']==1,requested,rule,SLIP,IOC_TOLERANCE,limit=limit)
                    if preview is None or preview['partial']:
                        ledger.record(s,'quality_entry_limit_depth',evidence(q,NOW(),p));return
                    old_entry=p['entry'];p.update(entry=preview['price'],entry_fill=preview,stop=p['stop']/old_entry*preview['price'],target=p['target']/old_entry*preview['price'])
                available_exit=ioc(q,book,p['sign']==-1,p['qty'],rule,SLIP,IOC_TOLERANCE) if EXECUTION else None
                tape_rows=read_tape(SIGNALS.with_name('entry_tape.json'),s,NOW()) if exchange=='binance' and previous_transaction_at is not None else None
                rejection,quality_evidence=entry_gate(s,q,NOW(),p,fee,SLIP,book,available_exit,EXECUTION,previous_depth=previous_depth,tape_rows=tape_rows,previous_transaction_at=previous_transaction_at,depth_history=depth_history)
                if rejection:
                    ledger.record(s,rejection,evidence(q,NOW(),p));log('quality_reject',symbol=symbol,reason=rejection);return
                if ADAPTIVE_TARGET:
                    target_fraction,target_source=adaptive_target(p['stop_distance'],s.get('quality'),quality_evidence)
                    p.update(target=p['entry']*(1+p['sign']*target_fraction),target_source=target_source,target_fraction=target_fraction)
                p.update(strategy=STRATEGY_LABEL,base_strategy=STRATEGY,quality_version=1,fee=fee,planned_risk=p['qty']*(abs(p['entry']-p['stop']*(1-p['sign']*SLIP))+fee*(p['entry']+p['stop']*(1-p['sign']*SLIP))))
            admission_now=NOW()
            if not eligible(s,admission_now):
                ledger.record(s,'signal_expired',evidence(q,admission_now,p));return
            if not fresh(q[0],admission_now,1000):
                ledger.record(s,'quote_stale',evidence(q,admission_now,p));return
            if QUALITY:
                latest,status,_=read_signals(NOW())
                if status!='ok' or not any(x==s for x in latest):
                    ledger.record(s,'signal_withdrawn',evidence(q,NOW(),p));return
                admission_now=NOW()
                if not eligible(s,admission_now) or not fresh(q[0],admission_now,250):
                    ledger.record(s,'signal_expired',evidence(q,admission_now,p));return
            if EXECUTION:
                requested=order_qty(p['qty'],rule,(q[1]+q[2])/2)
                if requested<=0:
                    ledger.record(s,'execution_order_minimum',evidence(q,admission_now,p));return
                budget=min(ledger.equity()*RISK,ledger.remaining_risk(admission_now));equity=ledger.equity()
                sent=time.monotonic();arrival=sent+ENTRY_DELAY/1000;sent_quote=q
                trace.update(phase='execution_entry',entry_requested_qty=requested,entry_delay_ms=ENTRY_DELAY,entry_limit=limit)
                admission_timeout.reschedule(sent+1.5+ENTRY_DELAY/1000)
                # Do not reuse the submission snapshot, or withdraw an already sent order.
                while True:
                    candidate=quote_from(json.loads(await ws.recv()))
                    if not candidate or not fresh(candidate[0],NOW(),1000):continue
                    if candidate[5]<=sent_quote[5] or candidate[0]<sent_quote[0]+ENTRY_DELAY or time.monotonic()<arrival:continue
                    q=candidate;break
                fill=ioc(q,book,p['sign']==1,requested,rule,SLIP,IOC_TOLERANCE,limit=limit)
                if fill is None:
                    ledger.record(s,'execution_ioc_no_fill',evidence(q,NOW(),p));return
                p=apply_entry(p,fill,fee,SLIP,budget,equity)
                p.update(execution_rules=rule,entry_delay_ms=round((time.monotonic()-sent)*1000,2),exit_delay_ms=EXIT_DELAY,execution_tolerance_bps=IOC_TOLERANCE*10000)
                trace.update(phase='execution_filled',entry_actual_delay_ms=p['entry_delay_ms'],entry_filled_qty=p['qty'],entry_partial=fill['partial'])
                admission_now=NOW()
            now=admission_now;p['opened_at']=now
            p['flow_exit_enabled']=FLOW_EXIT and STRATEGY=='adaptive' and not REVERSE
            ledger.open(s,p,route,q[0],evidence(q,now,p),SHADOW and not REVERSE and not EXECUTION);opened=True;opened_monotonic=time.monotonic()
            if SHADOW and not REVERSE and not EXECUTION:shadow=Shadow(p)
            if RISK_SHADOW and not REVERSE and not EXECUTION:
                risk_shadow=RiskShadow(s,q,book,FEE,SLIP)
                ledger.risk_shadow_open(s,risk_shadow,p['fill_model'],p['opened_at'])
            if REPLAY:capture=Capture(p,fee,SLIP)
            best=worst=p['sign']*((q[1] if p['sign']==1 else q[2])/p['entry']-1)*10000
            exit_state['peak']=q[1] if p['sign']==1 else q[2]
            impulse=ImpulseAudit(p);position_audit=PositionAudit(p,fee,SLIP)
            position_audit.observe(q,0,book)
            depth_evidence={'impulse':impulse.summary(),'position_audit':position_audit.summary()}
            impulse.update(q[1] if p['sign']==1 else q[2],time.monotonic(),0)
            if book is not None:
                depth_evidence.update(entry=book.evidence(p['sign']),entry_fill=p['entry_fill'])
                opposing=Vacuum(p['sign']==1);support=Vacuum(p['sign']==-1)
                opposing.update(book,time.monotonic());support.update(book,time.monotonic())
                depth_evidence['vacuum']={'opposing':opposing.summary(),'support':support.summary()}
                liquidity=LiquidityAudit(p['sign']);liquidity.update(book,time.monotonic())
                depth_evidence['liquidity']=liquidity.summary()
            if EXECUTION:
                latched=choose_exit(q,0)
                if latched:
                    exit_arrival=time.monotonic()+EXIT_DELAY/1000;exit_trigger_at=q[0]
            if STRATEGY=='adaptive':
                flow=Flow(p['opened_at']);flow_task=asyncio.create_task(collect(exchange,symbol,flow))
        log('entry',signal=s,position=p,decision_latency_ms=p['opened_at']-s['decision_at'],route=route,quote_age_ms=p['opened_at']-q[0])
        last=q; last_monotonic=time.monotonic()
        gap=4.5 if exchange=='bybit' else 3.
        while True:
            deadline=min(last_monotonic+gap,timeout_audit_until if timeout_audit_until is not None else opened_monotonic+MAX_HOLD/1000+gap)
            if not finalized and depth_deadline is not None:deadline=min(deadline,depth_deadline)
            remain=deadline-time.monotonic()
            if finalized and timeout_audit_until is not None and time.monotonic()>=timeout_audit_until:
                capture_end='timeout_followthrough_end';return
            if remain<=0:raise TimeoutError('quote gap or exit deadline')
            try:raw=await asyncio.wait_for(ws.recv(),timeout=remain)
            except TimeoutError:
                if finalized and timeout_audit_until is not None and time.monotonic()>=timeout_audit_until and deadline==timeout_audit_until:
                    capture_end='timeout_followthrough_end';return
                raise
            if time.monotonic()>=deadline:raise TimeoutError('late quote')
            q=quote_from(json.loads(raw))
            if time.monotonic()>=deadline:raise TimeoutError('late decoded quote')
            now=NOW()
            if not q or not fresh(q[0],now,1000):continue
            if q[5]<last[5] or q[0]<last[0]:raise RuntimeError('book reset')
            if q[5]==last[5]:
                if q[1:5]!=last[1:5]:raise RuntimeError('inconsistent sequence')
                if exchange!='bybit' or q[0]<=last[0]:continue
            last=q;last_monotonic=time.monotonic()
            # Wall-clock corrections must not extend the holding period.
            elapsed=int((time.monotonic()-opened_monotonic)*1000)
            if capture is not None:capture.add(q,elapsed,book)
            if shadow is not None and shadow.pending():ledger.shadow_results(s,shadow.update(q,elapsed,book,FEE,SLIP))
            if risk_shadow is not None and risk_shadow.pending():ledger.risk_shadow_results(s,risk_shadow.update(q,elapsed,book))
            if finalized:
                if timeout_audit_until is not None:
                    if elapsed>=25000 or capture.truncated:
                        capture_end='timeout_followthrough_end';return
                    continue
                if not ((shadow and shadow.pending()) or (risk_shadow and risk_shadow.pending())):return
                continue
            position_audit.observe(q,elapsed,book)
            depth_evidence['position_audit']=position_audit.summary()
            mark=p['sign']*((q[1] if p['sign']==1 else q[2])/p['entry']-1)*10000
            best=max(best,mark);worst=min(worst,mark)
            quote=q[1] if p['sign']==1 else q[2]
            latched=latched or choose_exit(q,elapsed)
            if flow is not None:
                flow_evidence=flow.snapshot(time.monotonic(),p['sign'])
                if not latched and p['flow_exit_enabled'] and should_exit(flow_evidence,p,quote,exit_state['peak'],elapsed):latched='flow_reversal'
            audit_now=time.monotonic()
            impulse.update(quote,audit_now,elapsed,flow_evidence)
            depth_evidence['impulse']=impulse.summary()
            if liquidity is not None:
                liquidity.update(book,audit_now,flow_evidence)
                opposing.update(book,audit_now);support.update(book,audit_now)
                depth_evidence['liquidity']=liquidity.summary()
                depth_evidence['vacuum']={'opposing':opposing.summary(),'support':support.summary()}
            if EXECUTION:
                if not latched:continue
                if exit_arrival is None:
                    exit_arrival=time.monotonic()+EXIT_DELAY/1000;exit_trigger_at=q[0]
                    continue
                if time.monotonic()<exit_arrival or q[0]<exit_trigger_at+EXIT_DELAY or q[0]<=exit_trigger_at:continue
                fill=ioc(q,book,p['sign']==-1,p['qty'],rule,SLIP,IOC_TOLERANCE)
                depth_evidence['exit_execution']=dict(trigger=latched,configured_delay_ms=EXIT_DELAY,observed_delay_ms=round((time.monotonic()-exit_arrival)*1000+EXIT_DELAY,2),fill=fill,remaining_qty=p['qty'] if fill is None else fill['remaining_qty'],known_partial_net=net_pnl(p,fill,fee) if fill else None)
                if fill is None or fill['partial']:
                    ledger.close(s,'unresolved_exit_ioc',metrics=(best,worst,elapsed),flow=flow_evidence,depth=depth_evidence);finalized=True
                    log('unresolved',symbol=symbol,reason='unresolved_exit_ioc',execution=depth_evidence['exit_execution']);return
                result=(latched,fill['price'],net_pnl(p,fill,fee))
            else:
                if p.get('reverse_net_levels') and not latched:continue
                result=exit_plan(p,q,p['opened_at']+elapsed,latched,book)
            if result:
                reason,price,net=result
                if reason=='unresolved_depth':
                    if depth_deadline is None:
                        depth_deadline=time.monotonic()+.75
                        log('exit_depth_wait',symbol=symbol,trigger=latched)
                    if time.monotonic()<depth_deadline:continue
                if book is not None:
                    depth_evidence['exit']=book.evidence(p['sign'])
                    depth_evidence['exit_fill']=fill if EXECUTION else book.fill(p['sign']==-1,p['qty'],SLIP) if price is not None else None
                ledger.close(s,reason,price,net,(best,worst,elapsed),flow_evidence,depth_evidence);finalized=True
                log('exit',symbol=symbol,reason=reason,price=price,net=net,summary=ledger.summary())
                # Observe only after the actual paper close; no alternative order or ledger update.
                if reason=='timeout' and QUALITY and EXECUTION and TIMEOUT_AUDIT and capture is not None and not capture.truncated and elapsed<25000:
                    timeout_audit_until=opened_monotonic+TIMEOUT_AUDIT_END_MS/1000
                    continue
                if reason.startswith('unresolved') or not ((shadow and shadow.pending()) or (risk_shadow and risk_shadow.pending())):return
    except asyncio.CancelledError:
        capture_end='shutdown'
        if opened and not finalized:
            ledger.close(s,'unresolved_shutdown',metrics=(best,worst,int((time.monotonic()-opened_monotonic)*1000)),flow=flow.snapshot(time.monotonic(),p['sign']) if flow else None,depth=depth_evidence)
        elif not opened and not finalized:ledger.record(s,'cancelled_before_entry')
        raise
    except sqlite3.Error:
        capture_end='ledger_error'
        # A failed durable ledger write is fatal. Restart marks open trades unresolved.
        raise
    except Exception as exc:
        capture_end='stream_or_session_error'
        if opened and not finalized:
            reason='unresolved_depth' if depth_deadline is not None else 'unresolved_stream'
            ledger.close(s,reason,metrics=(best,worst,int((time.monotonic()-opened_monotonic)*1000)),flow=flow.snapshot(time.monotonic(),p['sign']) if flow else None,depth=depth_evidence)
            log('unresolved',symbol=symbol,reason=reason,error=type(exc).__name__)
        elif finalized:
            log('shadow_interrupted',symbol=symbol,error=type(exc).__name__)
        else:
            ledger.record(s,'no_fill_'+type(exc).__name__,dict(scanner_route=s.get('scanner_route','legacy'),acquisition=dict(trace,session_ms=round((time.monotonic()-started)*1000,2))))
            log('no_fill',symbol=symbol,error=type(exc).__name__,route=trace.get('route',route),phase=trace.get('phase','unknown'),elapsed_ms=int((time.monotonic()-started)*1000))
    finally:
        end_ms=int((time.monotonic()-opened_monotonic)*1000) if opened_monotonic is not None else 0
        try:
            try:
                try:
                    if shadow is not None and shadow.pending():ledger.shadow_results(s,shadow.abort('unresolved_observation_end',end_ms))
                finally:
                    if risk_shadow is not None and risk_shadow.pending():ledger.risk_shadow_results(s,risk_shadow.abort(end_ms))
            finally:
                if capture is not None:
                    try:
                        if not ledger.save_replay(s,capture,end_ms,capture_end):log('replay_not_saved',symbol=symbol,reason='size_limit')
                    except (sqlite3.Error,ValueError,OverflowError) as exc:log('replay_not_saved',symbol=symbol,reason=type(exc).__name__)
        finally:
            try:
                if flow_task is not None:
                    flow_task.cancel();await asyncio.gather(flow_task,return_exceptions=True)
            finally:
                await close_socket(ws)

def read_snapshot(now):
    try:
        data=SIGNAL_CACHE.read(SIGNALS)
        if not isinstance(data,dict) or not isinstance(data.get('signals'),list):raise ValueError('invalid signals')
        now=NOW()
        at=data.get('bridge_at');status=data.get('bridge_status','unknown')
        if not fresh(at,now,3000):return [],'bridge_stale',at if valid_time(at) else None,{},{}
        meta=sanitize_source(data.get('source'))
        if meta.get('kind')!='independent_market_v1':return [],'source_error',at,{},{}
        if status!='ok':return [],status if status in ('starting','account_selection_required','account_disabled_or_missing','source_error') else 'bridge_unknown',at,meta,{}
        if BINANCE_ONLY and meta.get('binance_universe')!=1:return [],'source_error',at,meta,{}
        signals=[s for s in data['signals'][:25] if signal_shape(s) and (not BINANCE_ONLY or universe_admitted(s,now))]
        raw_seen=data.get('first_seen')
        seen={signal_key(s):raw_seen[signal_key(s)] for s in signals if isinstance(raw_seen,dict) and valid_time(raw_seen.get(signal_key(s)))}
        return signals,status,at,meta,seen
    except (OSError,ValueError,AttributeError,TypeError):return [],'bridge_unavailable',None,{},{}

def read_signals(now):
    return read_snapshot(now)[:3]

async def main():
    if STRATEGY not in MODES:raise ValueError('SCALPER_STRATEGY must be fixed or adaptive')
    lock=process_lock(DB)
    try:ledger=Ledger(DB)
    except BaseException:
        os.close(lock);raise
    if (EXECUTION or QUALITY) and not DEPTH:
        ledger.db.close();os.close(lock);raise ValueError('Quality or realistic execution requires SCALPER_DEPTH=1')
    pool=WarmPool(DEPTH,('binance',) if BINANCE_ONLY else None);pool.start();task=None
    rule_tasks=[asyncio.create_task(RULES.refresh(e,log)) for e in FEES] if EXECUTION else []
    stop=asyncio.Event()
    loop=asyncio.get_running_loop()
    for sig in (signal.SIGTERM,signal.SIGINT):loop.add_signal_handler(sig,stop.set)
    log('startup',strategy=STRATEGY_LABEL,reverse=REVERSE,quality=QUALITY,depth=DEPTH,shadow=SHADOW and not REVERSE and not EXECUTION,risk_shadow=RISK_SHADOW and not REVERSE and not EXECUTION,replay=REPLAY,flow_exit=FLOW_EXIT and STRATEGY=='adaptive' and not REVERSE,summary=ledger.summary());last_attempt=0.;last_status=0.;last_diag=0.;last_bridge=None
    seen=set(); pending={}; initialized=False; idle_gate=IdleGate()
    try:
        while not stop.is_set():
            if task is not None and task.done():
                task.result();task=None
            signals,bridge_status,bridge_at,source_meta,bridge_seen=read_snapshot(NOW());now=NOW()
            pool.update_hot(source_meta.get('binance_hot_hints',source_meta.get('binance_hot_hint')) if bridge_status=='ok' else None)
            hot=pool.hot_ready() if QUALITY else ()
            valid=sorted((s for s in signals if eligible(s,now)),key=lambda s:selection_key(s,now,hot,QUALITY),reverse=True)
            newest=max(signals,key=lambda s:s['decision_at'],default=None)
            block=idle_gate.get(ledger,now,time.monotonic(),bool(valid),task is not None)
            rules_ready=RULES.status() if EXECUTION else {}
            if EXECUTION and not block and not any(rules_ready.values()):block='execution_rules_missing'
            if not block and time.monotonic()-last_attempt<3:block='attempt_cooldown'
            if bridge_status=='ok':
                keys={ident(s) for s in signals}
                if not initialized:
                    # Initial history isn't a newly received signal unless still fresh.
                    seen=keys-{ident(s) for s in valid};initialized=True
                for s in signals:
                    if ident(s) not in seen:
                        reason='expired_before_entry' if not eligible(s,now) else block or 'available'
                        ledger.observe(s,now,reason,bridge_seen)
                seen=keys
                for s in valid:
                    if ident(s) not in pending: pending[ident(s)]=s
            for key,s in list(pending.items()):
                if not eligible(s,now) or bridge_status!='ok' or key not in seen:
                    ledger.missed_if_available(s,'expired_without_attempt' if bridge_status=='ok' else 'bridge_unavailable')
                    pending.pop(key,None)
            if time.monotonic()-last_diag>=2 or bridge_status!=last_bridge:
                ledger.diagnostics(at=now,strategy=STRATEGY_LABEL,reverse=REVERSE,depth=DEPTH,shadow=SHADOW and not REVERSE and not EXECUTION,risk_shadow=RISK_SHADOW and not REVERSE and not EXECUTION,replay=REPLAY,flow_exit=FLOW_EXIT and STRATEGY=='adaptive' and not REVERSE,bridge_status=bridge_status,bridge_at=bridge_at,source=source_meta,history_count=len(signals),fresh_count=len(valid),newest=newest,can_trade=not block and bridge_status=='ok',block_reason=block,quote_ready=pool.ready(),hot_ready=pool.hot_ready(),execution_rules=rules_ready,execution_enabled=EXECUTION,execution_fees=FEES if EXECUTION else {},execution_entry_delay_ms=ENTRY_DELAY if EXECUTION else None,execution_exit_delay_ms=EXIT_DELAY if EXECUTION else None)
                last_diag=time.monotonic()
                if bridge_status!=last_bridge:log('bridge',status=bridge_status);last_bridge=bridge_status
            if time.monotonic()-last_status>=60:
                log('status',summary=ledger.summary(),can_trade=not block and bridge_status=='ok',bridge=bridge_status,history_count=len(signals),newest_age_ms=now-newest['decision_at'] if newest else None,quote_ready=pool.ready())
                last_status=time.monotonic()
            if not block and bridge_status=='ok':
                for s in valid:
                    now=NOW()
                    if not eligible(s,now):continue
                    if stop.is_set():break
                    if ledger.reserve(s,now):
                        last_attempt=time.monotonic()
                        ledger.observed_outcome(s,'attempted')
                        ledger.record(s,'attempt')
                        log('signal',symbol=s['symbol'],exchange=s['exchange'],direction=s['direction'],decision_age_ms=now-s['decision_at'])
                        pending.pop(ident(s),None)
                        for other in valid:
                            if ident(other)!=ident(s):ledger.missed_if_available(other,'session_busy')
                        task=asyncio.create_task(session(s,ledger,pool));break
            await asyncio.sleep(.025 if not block else .1)
    finally:
        try:
            if task is not None:
                if not task.done():task.cancel()
                results=await asyncio.gather(task,return_exceptions=True)
                if isinstance(results[0],sqlite3.Error):raise results[0]
        finally:
            for rule_task in rule_tasks:rule_task.cancel()
            await asyncio.gather(*rule_tasks,return_exceptions=True)
            await pool.stop()
            ledger.db.close();os.close(lock)
if __name__=='__main__':asyncio.run(main())
