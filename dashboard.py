"""Local-only read-only paper-trading statistics. TLS/auth belong to the host proxy."""
import html
import math
from decimal import Decimal, InvalidOperation
import json
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from performance import read_performance, chart_svg
from recovery import state as recovery_state
from urllib.parse import urlsplit, parse_qs
from replay_capture import decode
from trade_view import ID, link, samples, net_series, exit_quality, chart, num
from exit_quality import compare, aggregate
from trail_replay import evaluate as evaluate_trailing
import zlib

DB = 'file:/data/trader.sqlite3?mode=ro'

def esc(value):
    return html.escape(str(value), quote=True)

from risk_budget import daily_budget,money

def number(value, digits=2):
    return '—' if value is None else f'{value:.{digits}f}'

def trade_price(value, position):
    """Approximate display only; never quantize the stored paper execution."""
    if type(value) not in (int,float) or not math.isfinite(value) or value<=0:
        return '—'
    tick=(position.get('execution_rules') or {}).get('price_tick')
    try:
        d=Decimal(str(tick))
        if not d.is_finite() or d<=0:raise ValueError('invalid tick')
        digits=max(0,min(16,-d.normalize().as_tuple().exponent))
    except (InvalidOperation,ValueError,TypeError):
        # Historic trades have no price filter; preserve about six significant digits.
        digits=max(0,min(16,5-math.floor(math.log10(value))))
    result=f'{value:.{digits}f}'
    if float(result)==0:return f'{value:.6g}'
    return result

def exact_model_price(value):
    return str(value) if type(value) in (int,float) and math.isfinite(value) and value>0 else '—'

def trade_levels(position):
    entry=position.get('entry');stop=position.get('stop');target=position.get('target')
    sign=position.get('sign')
    if not all(type(v) in (int,float) and math.isfinite(v) and v>0 for v in (entry,stop,target)) or sign not in (-1,1):
        return None,None,None
    risk=sign*(entry-stop)/entry*100;reward=sign*(target-entry)/entry*100
    return risk,reward,reward/risk if risk>0 and reward>0 else None

def level_display(value,position,pct):
    label=trade_price(value,position)
    return label if pct is None else f'{label} ({pct:.3f}%)'

def timestamp(value):
    return '—' if value is None else datetime.fromtimestamp(value / 1000, timezone.utc).strftime('%Y-%m-%d %H:%M:%S')

def read_stats():
    with closing(sqlite3.connect(DB, uri=True, timeout=1)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA query_only=ON')
        conn.execute('BEGIN')
        stats = dict(conn.execute("""
            SELECT count(*) AS entries, coalesce(sum(net > 0),0) AS wins,
            coalesce(sum(net < 0),0) AS losses,
            coalesce(sum(net IS NOT NULL),0) AS resolved,
            coalesce(sum(closed IS NULL),0) AS active,
            coalesce(sum(reason LIKE 'unresolved%'),0) AS unresolved,
            coalesce(sum(net),0) AS net,
            coalesce(sum(CASE WHEN net>0 THEN net END),0) AS gain,
            coalesce(-sum(CASE WHEN net<0 THEN net END),0) AS loss
            FROM trades
        """).fetchone())
        stats['performance']=read_performance(conn)
        stats['daily_budget']=daily_budget(conn,int(time.time()*1000))
        stats['tiny_trades']=conn.execute('SELECT count(*) FROM trades WHERE net!=0 AND abs(net)<0.005').fetchone()[0]
        stats['recovery']=recovery_state(conn,int(time.time()*1000))
        stats['strategies']=[dict(r) for r in conn.execute("SELECT coalesce(json_extract(position,'$.strategy'),'fixed') AS mode,count(*) AS n,coalesce(sum(net),0) AS net,coalesce(sum(net IS NOT NULL),0) AS resolved FROM trades GROUP BY mode")]
        rows = [dict(r) for r in conn.execute("""
            SELECT id, signal, position, opened, closed, reason, exit, net
            FROM trades ORDER BY opened DESC LIMIT 50
        """)]
        try:
            metrics={r['id']:dict(r) for r in conn.execute('SELECT * FROM execution_metrics WHERE id IN (SELECT id FROM trades ORDER BY opened DESC LIMIT 50)')}
            for row in rows:row['execution']=metrics.get(row['id'],{})
        except sqlite3.OperationalError:pass
        try:
            flows={r['id']:json.loads(r['evidence']) for r in conn.execute('SELECT * FROM flow_metrics WHERE id IN (SELECT id FROM trades ORDER BY opened DESC LIMIT 50)')}
            for row in rows:row['flow']=flows.get(row['id'],{})
        except sqlite3.OperationalError:pass
        try:
            depths={r['id']:json.loads(r['evidence']) for r in conn.execute('SELECT * FROM depth_metrics WHERE id IN (SELECT id FROM trades ORDER BY opened DESC LIMIT 50)')}
            for row in rows:row['depth']=depths.get(row['id'],{})
        except sqlite3.OperationalError:pass
        stats['exit_quality_groups']=[]
        try:
            stats['exit_quality_groups']=aggregate(conn.execute("""
                SELECT coalesce(json_extract(t.position,'$.strategy'),'fixed') AS strategy,
                       coalesce(json_extract(t.position,'$.fill_model'),'bbo') AS model,
                       coalesce(t.reason,'unknown') AS reason,t.net,
                       CASE WHEN json_extract(d.evidence,'$.position_audit.version')=1
                            THEN json_extract(d.evidence,'$.position_audit.best_net') END AS best,
                       json_extract(d.evidence,'$.position_audit.missing') AS missing_samples
                FROM trades t LEFT JOIN depth_metrics d ON d.id=t.id
                WHERE t.closed>=?
            """,(int(time.time()*1000)-7*86400000,)))
        except sqlite3.OperationalError:pass
        stats['position_audit_groups']=[]
        try:
            stats['position_audit_groups']=[dict(r) for r in conn.execute("""
                SELECT coalesce(json_extract(t.position,'$.fill_model'),'bbo') AS model,
                       coalesce(json_extract(t.position,'$.strategy'),'fixed') AS strategy,
                       count(*) AS n,
                       count(json_extract(d.evidence,'$.position_audit.drawdown_usd')) AS measured,
                       avg(json_extract(d.evidence,'$.position_audit.drawdown_usd')) AS mean_dd,
                       max(json_extract(d.evidence,'$.position_audit.drawdown_usd')) AS max_dd,
                       sum(json_extract(d.evidence,'$.position_audit.missing')) AS missing
                FROM depth_metrics d JOIN trades t ON t.id=d.id
                WHERE t.closed>=? AND json_extract(d.evidence,'$.position_audit.version')=1
                GROUP BY model,strategy
            """,(int(time.time()*1000)-7*86400000,))]
        except sqlite3.OperationalError:pass
        stats['latency']=[]
        try:
            for column,label in (('activity_ms','Активність → рішення'),('bridge_ms','Рішення → публікація джерела'),('reader_ms','Джерело → Scalper'),('total_ms','Рішення → Scalper')):
                row=conn.execute(f'SELECT count({column}),avg({column}),max({column}) FROM signal_latency WHERE at>=?',(int(time.time()*1000)-7*86400000,)).fetchone()
                stats['latency'].append((label,*row))
        except sqlite3.OperationalError:pass
        stats['replay']=None
        try:stats['replay']=dict(conn.execute('SELECT count(*) AS n,coalesce(sum(frames),0) AS frames,coalesce(sum(truncated),0) AS truncated,coalesce(sum(length(payload)),0) AS bytes FROM replay_records WHERE at>=?',(int(time.time()*1000)-7*86400000,)).fetchone())
        except sqlite3.OperationalError:pass
        stats['risk_coverage']=[];stats['risk_pairs']=[]
        try:
            cutoff=int(time.time()*1000)-7*86400000
            stats['risk_coverage']=[dict(r) for r in conn.execute("""
                SELECT model,variant,count(*) AS n,count(net) AS resolved,
                sum(CASE WHEN reason LIKE 'reject_%' THEN 1 ELSE 0 END) AS rejected,
                sum(CASE WHEN reason LIKE 'unresolved%' THEN 1 ELSE 0 END) AS unknown
                FROM risk_shadow_results WHERE at>=? GROUP BY model,variant
            """,(cutoff,))]
            for cohort,where,num in (('fixed',"variant LIKE 'risk_fixed_%'",4),('adaptive_vs_standard',"variant IN ('risk_fixed_30_90_15_v1','risk_adaptive_v1')",2)):
                stats['risk_pairs'].extend(dict(r,cohort=cohort) for r in conn.execute(f"""
                    WITH paired AS (SELECT id FROM risk_shadow_results WHERE at>=? AND {where} GROUP BY id HAVING count(*)=? AND count(net)=?)
                    SELECT model,variant,count(*) AS n,sum(net) AS net,avg(net/risk) AS mean_r,
                    avg(net) AS mean_net,sum(net>0) AS wins
                    FROM risk_shadow_results JOIN paired USING(id) WHERE {where}
                    GROUP BY model,variant ORDER BY model,variant
                """,(cutoff,num,num)))
        except sqlite3.OperationalError:pass
        stats['shadow']=[];stats['shadow_coverage']=[]
        try:
            stats['shadow_coverage']=[dict(r) for r in conn.execute('SELECT variant,count(*) AS n,sum(net IS NOT NULL) AS resolved,sum(reason IS NULL) AS pending FROM shadow_results WHERE at>=? GROUP BY variant',(int(time.time()*1000)-7*86400000,))]
            stats['shadow']=[dict(r) for r in conn.execute("""
                WITH paired AS (SELECT id FROM shadow_results WHERE at>=? GROUP BY id HAVING count(*)=4 AND count(net)=4)
                SELECT s.variant,count(*) AS n,avg(s.net) AS mean_net,sum(s.net) AS net,sum(s.net>0) AS wins
                FROM shadow_results s JOIN paired p ON s.id=p.id GROUP BY s.variant ORDER BY s.variant
            """,(int(time.time()*1000)-7*86400000,))]
        except sqlite3.OperationalError:pass
        stats['entry_groups']=[];stats['entry_rejections']=[];stats['impulse_groups']=[];stats['context_groups']=[];stats['context_rejections']=[];stats['book_groups']=[];stats['book_rejections']=[];stats['potential_groups']=[];stats['continuation_groups']=[];stats['acquisition_groups']=[];stats['cost_calibration']=[]
        try:
            entries={r['id']:json.loads(r['evidence']) for r in conn.execute('SELECT * FROM entry_metrics WHERE id IN (SELECT id FROM trades ORDER BY opened DESC LIMIT 50)')}
            for row in rows:row['entry_audit']=entries.get(row['id'],{})
            stats['entry_groups']=[dict(r) for r in conn.execute("""
                SELECT json_extract(e.evidence,'$.age_band') AS age_band,
                       coalesce(json_extract(t.position,'$.strategy'),'fixed') AS strategy,
                       coalesce(json_extract(t.position,'$.fill_model'),'bbo') AS fill_model,
                       coalesce(json_extract(t.position,'$.flow_exit_enabled'),'legacy') AS flow_exit,
                       count(*) AS n, sum(t.net IS NOT NULL) AS resolved,
                       avg(t.net) AS mean_net, sum(t.net>0) AS wins,
                       avg(json_extract(e.evidence,'$.signed_entry_bps')) AS drift
                FROM entry_metrics e JOIN trades t ON t.id=e.id
                WHERE e.at>=? GROUP BY strategy,fill_model,flow_exit,age_band
                ORDER BY strategy,fill_model,flow_exit,age_band
            """,(int(time.time()*1000)-7*86400000,))]
            stats['impulse_groups']=[dict(r) for r in conn.execute("""
                SELECT coalesce(json_extract(e.evidence,'$.impulse.label'),'missing') AS label,
                coalesce(json_extract(t.position,'$.strategy'),'fixed') AS strategy,
                coalesce(json_extract(t.position,'$.fill_model'),'bbo') AS model,
                count(*) AS n,count(t.net) AS resolved,avg(t.net) AS mean_net,
                coalesce(sum(t.net>0),0) AS wins,avg(json_extract(e.evidence,'$.impulse.pace_ratio')) AS pace
                FROM entry_metrics e JOIN trades t ON e.id=t.id
                WHERE e.at>=? GROUP BY label,strategy,model ORDER BY strategy,model,label
            """,(int(time.time()*1000)-7*86400000,))]
            stats['context_groups']=[dict(r) for r in conn.execute("""
                SELECT coalesce(json_extract(e.evidence,'$.impulse_context.label'),'missing') AS label,
                coalesce(json_extract(e.evidence,'$.scanner_route'),'legacy') AS route,
                coalesce(json_extract(t.position,'$.strategy'),'fixed') AS strategy,
                coalesce(json_extract(t.position,'$.fill_model'),'bbo') AS model,
                count(*) AS n,count(t.net) AS resolved,avg(t.net) AS mean_net,
                sum(t.net) AS net,coalesce(sum(t.net>0),0) AS wins,
                avg(json_extract(e.evidence,'$.impulse_context.retreat_pct')) AS retreat
                FROM entry_metrics e JOIN trades t ON e.id=t.id
                WHERE e.at>=? GROUP BY label,route,strategy,model ORDER BY route,strategy,model,label
            """,(int(time.time()*1000)-7*86400000,))]
            stats['context_rejections']=[dict(r) for r in conn.execute("""
                SELECT coalesce(json_extract(e.evidence,'$.impulse_context.label'),'missing') AS label,
                coalesce(json_extract(e.evidence,'$.scanner_route'),'legacy') AS route,o.outcome,count(*) AS n
                FROM entry_metrics e JOIN outcomes o ON e.id=o.id
                WHERE e.at>=? AND NOT EXISTS (SELECT 1 FROM trades t WHERE t.id=e.id)
                GROUP BY label,route,o.outcome ORDER BY n DESC
            """,(int(time.time()*1000)-7*86400000,))]
            stats['book_groups']=[dict(r) for r in conn.execute("""
                SELECT coalesce(json_extract(e.evidence,'$.book_context.label'),'missing') AS label,
                coalesce(json_extract(e.evidence,'$.scanner_route'),'legacy') AS route,
                coalesce(json_extract(t.position,'$.strategy'),'fixed') AS strategy,
                coalesce(json_extract(t.position,'$.fill_model'),'bbo') AS model,
                count(*) AS n,count(t.net) AS resolved,sum(t.net) AS net,avg(t.net) AS mean_net,
                coalesce(sum(t.net>0),0) AS wins,avg(json_extract(e.evidence,'$.book_context.wall_usd')) AS wall
                FROM entry_metrics e JOIN trades t ON e.id=t.id
                WHERE e.at>=? GROUP BY label,route,strategy,model ORDER BY route,strategy,model,label
            """,(int(time.time()*1000)-7*86400000,))]
            stats['book_rejections']=[dict(r) for r in conn.execute("""
                SELECT coalesce(json_extract(e.evidence,'$.book_context.label'),'missing') AS label,
                coalesce(json_extract(e.evidence,'$.scanner_route'),'legacy') AS route,o.outcome,count(*) AS n
                FROM entry_metrics e JOIN outcomes o ON e.id=o.id
                WHERE e.at>=? AND NOT EXISTS (SELECT 1 FROM trades t WHERE t.id=e.id)
                GROUP BY label,route,o.outcome ORDER BY n DESC
            """,(int(time.time()*1000)-7*86400000,))]
            stats['potential_groups']=[dict(r) for r in conn.execute("""
                SELECT coalesce(json_extract(e.evidence,'$.potential.label'),'missing') AS label,
                coalesce(json_extract(e.evidence,'$.scanner_route'),'legacy') AS route,
                coalesce(json_extract(t.position,'$.strategy'),'fixed') AS strategy,
                coalesce(json_extract(t.position,'$.fill_model'),'bbo') AS model,
                coalesce(json_extract(t.position,'$.flow_exit_enabled'),'legacy') AS flow_exit,
                count(*) AS n,count(t.net) AS resolved,sum(t.net) AS net,avg(t.net) AS mean_net,
                count(CASE WHEN t.net>0 THEN 1 END) AS wins,
                avg(json_extract(e.evidence,'$.potential.hurdle_bps')) AS hurdle,
                avg(json_extract(e.evidence,'$.potential.recent_progress_bps')) AS progress,
                count(CASE WHEN t.net IS NOT NULL AND json_type(d.evidence,'$.position_audit.best_net') IN ('real','integer') THEN 1 END) AS sampled,
                count(CASE WHEN t.net IS NOT NULL AND json_type(d.evidence,'$.position_audit.best_net') IN ('real','integer') AND json_extract(d.evidence,'$.position_audit.best_net')>0 THEN 1 END) AS positive_peak
                FROM entry_metrics e JOIN trades t ON e.id=t.id LEFT JOIN depth_metrics d ON d.id=t.id
                WHERE e.at>=? GROUP BY label,route,strategy,model,flow_exit ORDER BY route,strategy,model,flow_exit,label
            """,(int(time.time()*1000)-7*86400000,))]
            stats['continuation_groups']=[dict(r) for r in conn.execute("""
                SELECT coalesce(json_extract(e.evidence,'$.continuation.label'),'missing') AS label,
                coalesce(json_extract(e.evidence,'$.scanner_route'),'legacy') AS route,
                coalesce(json_extract(t.position,'$.strategy'),'fixed') AS strategy,
                coalesce(json_extract(t.position,'$.fill_model'),'bbo') AS model,
                coalesce(json_extract(t.position,'$.flow_exit_enabled'),'legacy') AS flow_exit,
                count(*) AS n,count(t.net) AS resolved,sum(t.net) AS net,avg(t.net) AS mean_net,
                count(CASE WHEN t.net>0 THEN 1 END) AS wins,
                avg(json_extract(e.evidence,'$.continuation.progress_multiple')) AS multiple,
                count(CASE WHEN t.net IS NOT NULL AND json_type(d.evidence,'$.position_audit.best_net') IN ('real','integer') THEN 1 END) AS sampled,
                count(CASE WHEN t.net IS NOT NULL AND json_type(d.evidence,'$.position_audit.best_net') IN ('real','integer') AND json_extract(d.evidence,'$.position_audit.best_net')>0 THEN 1 END) AS positive_peak
                FROM entry_metrics e JOIN trades t ON e.id=t.id LEFT JOIN depth_metrics d ON d.id=t.id
                WHERE e.at>=? GROUP BY label,route,strategy,model,flow_exit ORDER BY route,strategy,model,flow_exit,label
            """,(int(time.time()*1000)-7*86400000,))]
            stats['acquisition_groups']=[dict(r) for r in conn.execute("""
                SELECT o.exchange,o.outcome,
                coalesce(json_extract(e.evidence,'$.acquisition.route'),'none') AS route,
                coalesce(json_extract(e.evidence,'$.acquisition.phase'),'unknown') AS phase,
                count(*) AS n,avg(json_extract(e.evidence,'$.acquisition.session_ms')) AS session_ms,
                avg(json_extract(e.evidence,'$.acquisition.quote_ms')) AS quote_ms,
                avg(json_extract(e.evidence,'$.acquisition.connect_ms')) AS connect_ms,
                count(json_extract(e.evidence,'$.acquisition.warm_failure_phase')) AS fallback
                FROM entry_metrics e JOIN outcomes o ON e.id=o.id
                WHERE e.at>=? AND json_type(e.evidence,'$.acquisition')='object'
                GROUP BY o.exchange,o.outcome,route,phase ORDER BY n DESC
            """,(int(time.time()*1000)-7*86400000,))]
            stats['cost_calibration']=[dict(r) for r in conn.execute("""
                SELECT coalesce(json_extract(e.evidence,'$.scanner_route'),'legacy') AS route,
                coalesce(json_extract(t.position,'$.strategy'),'fixed') AS strategy,
                coalesce(json_extract(t.position,'$.fill_model'),'bbo') AS model,
                coalesce(json_extract(t.position,'$.flow_exit_enabled'),'legacy') AS flow_exit,
                coalesce(json_extract(e.evidence,'$.continuation.label'),'missing') AS label,
                count(*) AS n,count(t.net) AS resolved,
                avg(json_extract(e.evidence,'$.potential.full_size_hurdle_bps')) AS hurdle,
                count(CASE WHEN json_type(d.evidence,'$.position_audit.peak_net_bps') IN ('integer','real') THEN 1 END) AS sampled,
                count(CASE WHEN json_extract(d.evidence,'$.position_audit.peak_net_bps')>=0 THEN 1 END) AS hit0,
                count(CASE WHEN json_extract(d.evidence,'$.position_audit.peak_net_bps')>=10 THEN 1 END) AS hit10,
                count(CASE WHEN json_extract(d.evidence,'$.position_audit.peak_net_bps')>=25 THEN 1 END) AS hit25,
                count(CASE WHEN json_extract(d.evidence,'$.position_audit.peak_net_bps')>=50 THEN 1 END) AS hit50,
                count(CASE WHEN json_extract(d.evidence,'$.position_audit.peak_net_bps')>=100 THEN 1 END) AS hit100,
                avg(json_extract(d.evidence,'$.position_audit.first_target_ms."0"')) AS first_zero_ms,
                avg(t.net) AS mean_net
                FROM entry_metrics e JOIN trades t ON e.id=t.id LEFT JOIN depth_metrics d ON d.id=t.id
                WHERE e.at>=? AND t.closed IS NOT NULL AND json_extract(e.evidence,'$.continuation.version')=2
                GROUP BY route,strategy,model,flow_exit,label ORDER BY route,strategy,model,flow_exit,label
            """,(int(time.time()*1000)-7*86400000,))]
            stats['entry_rejections']=[dict(r) for r in conn.execute("""
                SELECT o.outcome,count(*) AS n,
                       avg(json_extract(e.evidence,'$.decision_age_ms')) AS age,
                       avg(json_extract(e.evidence,'$.mid_move_bps')) AS drift
                FROM entry_metrics e JOIN outcomes o ON o.id=e.id
                WHERE e.at>=? AND json_type(e.evidence,'$.quote_age_ms') IN ('integer','real') AND NOT EXISTS (SELECT 1 FROM trades t WHERE t.id=e.id)
                GROUP BY o.outcome ORDER BY n DESC
            """,(int(time.time()*1000)-7*86400000,))]
        except sqlite3.OperationalError:pass
        try:
            runtime=conn.execute("SELECT value FROM diagnostics WHERE key='runtime'").fetchone()
            stats['runtime']=json.loads(runtime[0]) if runtime else {}
            stats['outcomes']=[dict(r) for r in conn.execute('SELECT outcome,count(*) AS n FROM outcomes WHERE at>=? GROUP BY outcome',(int(time.time()*1000)-7*86400000,))]
            stats['observations']=[dict(r) for r in conn.execute('SELECT reason,count(*) AS n FROM observations WHERE at>=? GROUP BY reason',(int(time.time()*1000)-7*86400000,))]
        except sqlite3.OperationalError:
            stats['runtime']={};stats['outcomes']=[];stats['observations']=[]
    return stats, rows

def render():
    try:
        s, trades = read_stats()
        metrics = [
            ('Демо-баланс', money(s['daily_budget']['equity'])+' USDT'),
            ('Чистий PnL', money(s['net'])+' USDT'),
            ('Угоди / активні', f"{s['entries']} / {s['active']}"),
            ('Win Rate', number(100*s['wins']/s['resolved'])+'%' if s['resolved'] else '—'),
            ('Прибуткові / завершені з PnL',f"{s['wins']} / {s['resolved']}"),
            ('Історичні малі PnL (0 < |PnL| < 0.005)',s['tiny_trades']),
            ('Profit Factor', number(s['gain']/s['loss']) if s['loss'] else '—'),
            ('Невизначені виходи', s['unresolved']),
        ]
        risk=s['daily_budget']
        metrics.extend([('PnL сьогодні UTC',money(risk['day_pnl'])),('Денний ліміт збитків USDT',money(risk['limit'])),('Залишок ризику USDT',money(risk['remaining'])),('Мінімальний ризик нового входу USDT',money(risk['minimum'])),('Оновлення денного ліміту UTC',timestamp(risk['reset_at']))])
        perf=s['performance']
        metrics.extend([('Max Drawdown USDT',number(perf['max_dd_usd'])),('Max Drawdown %',number(perf['max_dd_pct'])),('Expectancy USDT / угода',number(perf['expectancy'],4)),('Середній виграш USDT',number(perf['avg_win'])),('Середній збиток USDT',number(perf['avg_loss'])),('Payoff Ratio',number(perf['payoff'])),('Нульові результати',perf['flat']),('Збитки після витрат',perf['cost_losses'])])
        runtime=s['runtime']; now=int(time.time()*1000); heartbeat=runtime.get('at',0); newest=runtime.get('newest') or {}
        metrics.extend([('Стан бота','Активний' if 0<=now-heartbeat<=6000 else 'Немає свіжих даних'),('Незалежний сканер',runtime.get('bridge_status','—')),('Сигналів в історії',runtime.get('history_count','—')),('Свіжі на момент перевірки',runtime.get('fresh_count','—')),('Останній сигнал',newest.get('symbol','—')),('Час рішення UTC',timestamp(newest.get('decision_at'))),('Спроби за 7 днів',sum(x['n'] for x in s['outcomes']))])
        source=runtime.get('source',{})
        metrics.extend([('Binance: підписано / каталог',str(source.get('binance_subscribed','—'))+' / '+str(source.get('binance_catalog','—'))),('Bybit: підписано / каталог',str(source.get('bybit_subscribed','—'))+' / '+str(source.get('bybit_catalog','—'))),('Binance: угоди за 60с',source.get('binance_fresh','—')),('Bybit: угоди за 60с',source.get('bybit_fresh','—')),('Виявлено з запуску',source.get('detected','—')),('Мікроімпульси','Увімкнено' if source.get('micro_enabled')==1 else 'Вимкнено' if source.get('micro_enabled')==0 else '—'),('Мікро 100 / 250 / 500 мс',' / '.join(str(source.get(k,'—')) for k in ('micro_100','micro_250','micro_500'))),('Маршрут останнього сигналу',newest.get('scanner_route','—')),('Поза чергою кандидатів зараз',source.get('overflow','—')),('Перепідключення сканера',source.get('reconnects','—')),('Помилки каталогу',source.get('catalog_errors','—')),('Прострочені угоди потоку',source.get('stale_events','—'))])
        if source.get('binance_universe')==1:
            metrics=[(k,v) for k,v in metrics if not k.startswith('Bybit:')]
            metrics.extend([('Ринок','Binance USDT Futures'),('Volume 24h мінімум','100M USDT'),('AV 1m мінімум','100K USDT'),('Монет за Volume 24h',source.get('universe_daily','—')),('Монет за обома фільтрами',source.get('universe_eligible','—'))])
        metrics.append(('Режим стратегії',runtime.get('strategy','—')))
        if runtime.get('quality'):
            metrics.append(('Reverse','Вимкнено'))
            metrics.append(('Фільтр якості: відсіяно сканером',source.get('quality_rejected','—')))
            for reason,n in sorted((source.get('quality_reasons') or {}).items()):
                if n:metrics.append(('Фільтр: '+reason,n))
        if str(runtime.get('strategy','')).startswith('reverse_same_'):
            metrics.append(('Модель входу','Синтетична: ціна звичайної позиції, не виконання протилежного ордера'))
        elif str(runtime.get('strategy','')).startswith('reverse_exec_'):
            metrics.append(('Модель входу','IOC за стаканом після модельної затримки; часткове виконання'))
        elif str(runtime.get('strategy','')).startswith('reverse_market_'):
            metrics.append(('Модель входу','Ринкова демосимуляція за доступними котируваннями; не реальне виконання'))
        metrics.append(('Вихід за потоком','Увімкнено' if runtime.get('flow_exit') else 'Вимкнено'))
        metrics.append(('Модель виконання','Depth' if runtime.get('depth') else 'BBO'))
        ready=runtime.get('quote_ready',{}) if 0<=now-heartbeat<=6000 else {}
        metrics.extend([('Binance WS','Готовий' if ready.get('binance') else 'Немає резерву'),('Bybit WS','Готовий' if ready.get('bybit') else 'Немає резерву'),('Нові сигнали (7 днів)',sum(x['n'] for x in s['observations'])),('Блокування',runtime.get('block_reason') or '—')])
        if s['replay'] is not None:
            r=s['replay'];metrics.extend([('Записи Replay',r['n']),('Котирування Replay',r['frames']),('Обрізані записи',r['truncated']),('Дані Replay MiB',number(r['bytes']/1048576))])
        recovery=s['recovery']
        metrics.extend([('Непідтверджені невідомі виходи',recovery['pending']),('Переглянуті невідомі виходи',recovery['acknowledged']),('Пауза відновлення до UTC',timestamp(recovery['blocked_until']))])
        notice = 'Нові входи заблоковано: є непереглянутий невизначений вихід.' if recovery['pending'] else 'Пауза відновлення до наступної доби UTC.' if recovery['blocked_until'] is not None else 'Стан процесу перевіряється через Docker.'
        if risk['blocked']:notice+=' Денний бюджет ризику недостатній для нового входу. Історія та баланс збережені; ліміт переобчислюється наступної доби UTC.'
        if s['unresolved']:notice+=' Баланс і показники PnL неповні: невідомі результати не враховано.'
        cards = ''.join(f'<div class="metric"><small>{esc(k)}</small><strong>{esc(v)}</strong></div>' for k,v in metrics)
        rows = []
        for trade in trades:
            signal = json.loads(trade['signal'])
            p = json.loads(trade['position'])
            execution=trade.get('execution',{});flow=trade.get('flow',{});depth=trade.get('depth',{});entry_fill=p.get('entry_fill') or {};exit_fill=depth.get('exit_fill') or {};liquidity=depth.get('liquidity',{});counts=liquidity.get('counts',{});vacuum=depth.get('vacuum',{});impulse=depth.get('impulse',{});candidate=impulse.get('candidate') or {};entry_audit=trade.get('entry_audit',{});entry_impulse=entry_audit.get('impulse') or {};position_audit=depth.get('position_audit') or {}
            quality=compare(position_audit.get('best_net'),trade['net'])
            risk_pct,reward_pct,rr=trade_levels(p)
            values = [timestamp(trade['opened']),signal.get('exchange',''),
                      'LONG' if p['sign']==1 else 'SHORT',
                      trade_price(p.get('entry'),p),level_display(p.get('stop'),p,risk_pct),level_display(p.get('target'),p,reward_pct),number(rr),
                      trade_price(trade['exit'],p),p.get('strategy','fixed'),trade['reason'] or 'open',money(trade['net']),money(p['entry']*p['qty']),execution.get('route','—'),execution.get('decision_age_ms','—'),number(execution.get('best_bps')),number(execution.get('worst_bps')),execution.get('hold_ms') if execution.get('hold_ms') is not None else '—',flow.get('status','—'),number(flow.get('recent_delta_pct')),number(flow.get('recent_usd')),number(flow.get('pace_ratio')),p.get('fill_model','bbo'),number(entry_fill.get('impact_bps')),number(exit_fill.get('impact_bps')),entry_fill.get('levels','—'),exit_fill.get('levels','—'),number(liquidity.get('largest_usd')),counts.get('depletion','—'),counts.get('refill','—'),counts.get('absorption_candidate','—'),vacuum.get('opposing',{}).get('events','—'),vacuum.get('support',{}).get('events','—'),candidate.get('kind','Немає ознаки' if impulse else '—'),('Так' if candidate['opposing_flow'] else 'Ні') if candidate else '—',number(entry_audit.get('signed_entry_bps')),number(entry_audit.get('mid_move_bps')),number(entry_audit.get('execution_cost_bps')),entry_audit.get('hunter_delay_ms','—'),entry_impulse.get('label','—'),number(entry_impulse.get('pace_ratio')),number(entry_impulse.get('delta5')),number(entry_impulse.get('delta_prev10')),number(entry_impulse.get('move15_pct')),number(position_audit.get('best_net')),number(position_audit.get('worst_net')),number(position_audit.get('drawdown_usd')),position_audit.get('samples','—'),position_audit.get('missing','—'),position_audit.get('max_gap_ms') if position_audit.get('max_gap_ms') is not None else '—',number(quality['gap']),number(quality['ratio'])]
            rows.append('<tr><td>'+esc(signal.get('symbol',''))+' <a href="'+esc(link(trade['id']))+'">Графік</a></td>'+''.join(f'<td>{esc(v)}</td>' for v in values)+'</tr>')
        table = '<div class="scroll recent-trades"><table><thead><tr>' + ''.join(f'<th>{h}</th>' for h in ('Монета / графік','Час UTC','Біржа','Сторона','Вхід','SL','TP','R:R (брутто)','Вихід','Стратегія','Причина','PnL USDT','Номінал USDT','WS','Вхід мс','MFE bps','MAE bps','Утримання мс','Потік','Delta 2с %','Обсяг 2с USDT','Темп 2с/2с','Модель','Вхід impact bps','Вихід impact bps','Рівнів вхід','Рівнів вихід','Макс. щільність USDT','Зменшення','Відновлення','Можл. поглинання','Вакуум проти руху','Вакуум підтримки','Ознака невдалого імпульсу','Протилежна Delta','Відхилення входу bps','Рух mid bps','Витрати входу bps','Детектор мс','Стан імпульсу на вході','Темп 5с/попер. 10с','Delta 5с за напрямом %','Delta попер. 10с %','Рух 15с за напрямом %','Макс. модельний PnL USDT','Мін. модельний PnL USDT','Просадка позиції USDT','Доступні оцінки','Немає ліквідності','Макс. інтервал оцінок мс','Різниця до піку USDT','Реалізація піку %')) + '</tr></thead><tbody>' + (''.join(rows) or '<tr><td colspan="52">Угод ще немає.</td></tr>') + '</tbody></table></div>'
        table += '<h2>Результати спроб (7 днів)</h2><p>'+esc(' · '.join(str(x['outcome'])+': '+str(x['n']) for x in s['outcomes']) or 'Спроб ще немає.')+'</p>'
        table += '<h2>Спостережені сигнали (7 днів)</h2><p>'+esc(' · '.join(str(x['reason'])+': '+str(x['n']) for x in s['observations']) or 'Нових сигналів ще немає.')+'</p>'
        table += '<h2>Результати окремо за режимами</h2><p>'+esc(' · '.join(str(x['mode'])+': '+str(x['resolved'])+'/'+str(x['n'])+' угод з відомим PnL, '+number(x['net'])+' USDT' for x in s['strategies']) or 'Угод ще немає.')+'</p>'
        def audit_table(headers, data):
            return '<div class="scroll"><table><thead><tr>'+''.join('<th>'+esc(h)+'</th>' for h in headers)+'</tr></thead><tbody>'+(''.join('<tr>'+''.join('<td>'+esc(v)+'</td>' for v in row)+'</tr>' for row in data) or '<tr><td colspan="'+str(len(headers))+'">Даних ще немає.</td></tr>')+'</tbody></table></div>'
        table += '<h2>Збиткові угоди за причиною виходу</h2><p>Групування за фактичним тригером виходу, не доведена причина руху ринку. Збитки після витрат: не від’ємний PnL за модельними цінами входу/виходу до відрахувань, але від’ємний чистий PnL.</p>'
        table += audit_table(('Тригер','Збиткові угоди','Сумарний PnL USDT'),[(k,v['count'],number(v['net'])) for k,v in sorted(perf['loss_reasons'].items())])
        table += '<p>Сумарний PnL угод, що стали збитковими після витрат: '+esc(number(perf['cost_loss_net']))+' USDT.</p>'
        table += '<h2>Діагностика незалежного сканера (7 днів)</h2><p>Сканер підписується на активні USDT perpetual Binance/Bybit. Покриття підписок та інструменти з недавніми угодами показано окремо. До торгового циклу передаються до 25 найсильніших свіжих кандидатів за знімок, не Telegram-історія. Старі записи статистики можуть походити з попереднього Bridge; час публікації — перший запис кандидата у знімку поточного джерела.</p>'
        table += audit_table(('Етап','Вимірів','Сер. мс','Макс. мс'),[(label,n,number(mean,1),maximum if maximum is not None else '—') for label,n,mean,maximum in s['latency']])
        table += '<p>Відсіяно з доступної історії: '+esc(' · '.join(str(k)+': '+str(v) for k,v in source.get('excluded',{}).items()) or '—')+'</p>'
        table += '<h2>Внутрішньопозиційна просадка (7 днів)</h2><p>Оцінка за доступними котируваннями: модельний вихід для повного обсягу з комісіями та прослизанням. Просадка від найбільшого відомого PnL або нуля до нижчого відомого PnL. Не відновлює пропущені тики; якщо ліквідності немає, оцінка відсутня. Результат не є гарантованою максимальною втратою.</p>'
        table += audit_table(('Модель','Стратегія','Угоди з аудитом','Виміряні','Сер. просадка USDT','Макс. просадка USDT','Пропущені оцінки'),[(r['model'],r['strategy'],r['n'],r['measured'],number(r['mean_dd']),number(r['max_dd']),r['missing']) for r in s['position_audit_groups']])
        table += '<h2>Потенційний прибуток і реалізований PnL (7 днів)</h2><p>Порівняння лише в межах основної відкритої демопозиції, за чистими модельними цінами виконання з комісіями. Сумарний пік, реалізований PnL, відданий прибуток та частка піку обчислюються на одній підмножині угод з додатним спостереженим максимумом. Частка може бути від’ємною. Невідомі, суперечливі й відсутні дані не підміняються нулем. Це ретроспективна оцінка, не гарантовано досяжний прибуток.</p>'
        table += audit_table(('Стратегія','Модель','Причина виходу','Угоди','Порівнювані','Додатний пік','Пік → збиток','Без додатного піку','Немає піку','Невідомий вихід','Суперечність','Пропуски оцінок'),[(r['strategy'],r['model'],r['reason'],r['n'],r['comparable'],r['positive'],r['profit_to_loss'],r['no_positive'],r['missing'],r['unknown'],r['inconsistent'],r['partial']) for r in s['exit_quality_groups']])
        table += audit_table(('Стратегія','Модель','Причина виходу','Угоди з додатним піком','Сума піків USDT','Реалізовано USDT','Віддано USDT','Сер. віддано USDT','Реалізація %'),[(r['strategy'],r['model'],r['reason'],r['positive'],number(r['peak_sum']) if r['positive'] else '—',number(r['net_sum']) if r['positive'] else '—',number(r['giveback_sum']) if r['positive'] else '—',number(r['mean_giveback']),number(r['capture_pct'])) for r in s['exit_quality_groups']])
        table += '<h2>Якість входу за 7 днів</h2><p>Лише спостережені демоугоди; групи не є контрольованим A/B тестом. Невизначені виходи не враховуються в середньому PnL.</p>'
        table += audit_table(('Стратегія','Модель','Вихід за потоком','Вік рішення мс','Угоди','Відомий PnL','Сер. PnL USDT','Win rate %','Сер. відхилення bps'),[(r['strategy'],r['fill_model'],r['flow_exit'],r['age_band'],r['n'],r['resolved'],number(r['mean_net']),number(100*r['wins']/r['resolved']) if r['resolved'] else '—',number(r['drift'])) for r in s['entry_groups']])
        table += '<h2>Рух відносно торгових витрат (7 днів)</h2><p>Беззбитковий рівень враховує модельну ціну входу, обидві комісії та вихідне прослизання. Порівняння з попереднім рухом за 3с не прогнозує майбутній рух. Для стакана поріг за найкращим котируванням є орієнтиром, додатковий impact виходу не гарантовано. Додатний пік — лише відомий спостережений модельний PnL до основного виходу; пропущені кадри можуть приховувати пік. Показано окремі групи, не доказ ефективності нового фільтра.</p>'
        table += audit_table(('Маршрут','Стратегія','Модель','Flow exit','Стан','Угоди','Відомий PnL','Сер. поріг bps','Сер. рух bps','Додатний пік / виміряно','PnL USDT','Сер. PnL','Win rate %'),[(r['route'],r['strategy'],r['model'],r['flow_exit'],r['label'],r['n'],r['resolved'],number(r['hurdle']),number(r['progress']),str(r['positive_peak'])+' / '+str(r['sampled']),number(r['net']),number(r['mean_net']),number(100*r['wins']/r['resolved']) if r['resolved'] else '—') for r in s['potential_groups']])
        table += '<h2>Стакан і хибний імпульс перед входом (7 днів)</h2><p>quote_reversal: обидві сторони котирування змістилися проти сигналу від 8 bps; opposing_wall: аномальна видима щільність; stall_with_wall: щільність разом із попередньою зупинкою руху та спрямованим потоком. Один знімок не доводить поглинання, no_wall не виключає приховану ліквідність. Без глибини доступна лише оцінка котирування. Не торговий фільтр.</p>'
        table += audit_table(('Маршрут','Стратегія','Модель','Ознака','Угоди','Відомий PnL','PnL USDT','Сер. PnL','Win rate %','Сер. щільність USDT'),[(r['route'],r['strategy'],r['model'],r['label'],r['n'],r['resolved'],number(r['net']),number(r['mean_net']),number(100*r['wins']/r['resolved']) if r['resolved'] else '—',number(r['wall'])) for r in s['book_groups']])
        table += audit_table(('Маршрут','Ознака','Причина відхилення','Кількість'),[(r['route'],r['label'],r['outcome'],r['n']) for r in s['book_rejections']])
        table += '<h2>Калібрування чистого руху після входу (7 днів, v2)</h2><p>Цілі 0 / 10 / 25 / 50 / 100 bps чистого PnL від номіналу позиції. Показано кількість завершених демопозицій, у яких спостережувана модельна ліквідація досягла кожної цілі до основного виходу; це не реалізований прибуток і не незалежний тест альтернативної стратегії. Невідомі виходи можуть мати часткове покриття, пропуски даних занижують піки. Середній час до нуля лише серед тих, хто його досяг. Поріг повного обсягу — умовний пропорційний рух поточного стакана, не прогноз.</p>'
        table += audit_table(('Маршрут','Стратегія','Модель','Flow exit','Ознаки','Завершено','Відомий PnL','Виміряно пік','Сер. поріг bps','0 bps','10 bps','25 bps','50 bps','100 bps','До нуля мс','Сер. PnL'),[(r['route'],r['strategy'],r['model'],r['flow_exit'],r['label'],r['n'],r['resolved'],r['sampled'],number(r['hurdle']),r['hit0'],r['hit10'],r['hit25'],r['hit50'],r['hit100'],number(r['first_zero_ms']),number(r['mean_net'])) for r in s['cost_calibration']])
        table += '<h2>Потенціал продовження: ознаки на вході (7 днів)</h2><p>Рух у власному вікні сигналу відносно поточного порогу беззбитковості, Delta, прискорення, виснаження та видима щільність. Минуле просування не прогноз майбутнього. adverse_evidence має пріоритет; aligned_evidence не є ймовірністю прибутку. Дані лише прийнятих угод, не контрфактичні результати відхилених. Додатний спостережений пік не гарантує його реалізації; пропуски котирувань можуть приховати пік.</p>'
        table += audit_table(('Маршрут','Стратегія','Модель','Flow exit','Ознаки','Угоди','Відомий PnL','Сер. рух / витрати','Додатний пік / виміряно','PnL USDT','Сер. PnL','Win rate %'),[(r['route'],r['strategy'],r['model'],r['flow_exit'],r['label'],r['n'],r['resolved'],number(r['multiple']),str(r['positive_peak'])+' / '+str(r['sampled']),number(r['net']),number(r['mean_net']),number(100*r['wins']/r['resolved']) if r['resolved'] else '—') for r in s['continuation_groups']])
        table += '<h2>Ознаки виснаження перед входом (7 днів)</h2><p>Два неперекривні завершені вікна по 3 секунди та спостережений відкат. Це діагностика, не фільтр і не прогноз. stall_candidate не доводить поглинання без стакана. PnL лише відомих демовиходів, окремо за маршрутом, стратегією та моделлю виконання. Відхилені входи з оцінкою котирування не мають PnL.</p>'
        table += audit_table(('Маршрут','Стратегія','Модель','Стан','Угоди','Відомий PnL','PnL USDT','Сер. PnL','Win rate %','Сер. відкат %'),[(r['route'],r['strategy'],r['model'],r['label'],r['n'],r['resolved'],number(r['net']),number(r['mean_net']),number(100*r['wins']/r['resolved']) if r['resolved'] else '—',number(r['retreat'],3)) for r in s['context_groups']])
        table += audit_table(('Маршрут','Стан','Причина відхилення','Кількість'),[(r['route'],r['label'],r['outcome'],r['n']) for r in s['context_rejections']])
        table += '<h2>Стан імпульсу на вході (7 днів)</h2><p>Експериментальні ознаки за завершеними вікнами публічних угод, не прогноз і не фільтр. Прискорення порівнює останні 5 секунд з попередніми 10; missing — недостатні дані. Результати лише для прийнятих угод; невідомий PnL виключений.</p>'
        table += audit_table(('Стратегія','Модель','Стан','Угоди','Відомий PnL','Сер. PnL','Win rate %','Сер. темп'),[(r['strategy'],r['model'],r['label'],r['n'],r['resolved'],number(r['mean_net']),number(100*r['wins']/r['resolved']) if r['resolved'] else '—',number(r['pace'])) for r in s['impulse_groups']])
        table += '<h2>Швидкість отримання котирування (7 днів)</h2><p>Warm — готове з’єднання; cold — нове. Фаза connect/subscribe/quote показує, де зупинилася спроба. Час котирування — лише успішне отримання; час сесії — до фіксації рішення/помилки, без гарантії реального виконання. Fallback — невдала warm-спроба.</p>'
        table += audit_table(('Біржа','Результат','WS','Фаза','Кількість','Сер. сесія мс','Сер. котирування мс','Сер. connect мс','Fallback'),[(r['exchange'],r['outcome'],r['route'],r['phase'],r['n'],number(r['session_ms']),number(r['quote_ms']),number(r['connect_ms']),r['fallback']) for r in s['acquisition_groups']])
        table += '<h2>Відхилені входи з отриманою ціною (7 днів)</h2>'
        table += audit_table(('Причина','Кількість','Сер. вік мс','Сер. рух mid bps'),[(r['outcome'],r['n'],number(r['age']),number(r['drift'])) for r in s['entry_rejections']])
        table += '<h2>Паралельні сценарії виходу (7 днів)</h2><p>Однаковий прийнятий вхід і розмір позиції. Не окремі рахунки; ризик варіантів різний. Порівняння PnL лише на спільних сигналах, де всі 4 виходи відомі.</p>'
        table += audit_table(('Варіант','Сигнали','Відомі виходи','Очікують'),[(r['variant'],r['n'],r['resolved'],r['pending']) for r in s['shadow_coverage']])
        table += audit_table(('Варіант','Спільні угоди','PnL USDT','Сер. PnL USDT','Win rate %'),[(r['variant'],r['n'],number(r['net']),number(r['mean_net']),number(100*r['wins']/r['n'])) for r in s['shadow']])
        table += '<h2>Сценарії однакового модельного ризику (7 днів)</h2><p>Ризик 2,50 USDT на умовні 1000 USDT, не фактичний баланс. Власний обсяг та ціна входу кожного сценарію. Адаптивний вихід за ціною, без виходу за потоком. Гепи та прослизання можуть збільшити збиток. Порівнюються лише спільні відомі результати окремо для BBO/Depth; відхилені та невідомі виходи показано окремо.</p>'
        table += audit_table(('Модель','Варіант','Сигнали','Відомі','Відхилені','Невідомі','Очікують'),[(r['model'],r['variant'],r['n'],r['resolved'],r['rejected'],r['unknown'],r['n']-r['resolved']-r['rejected']-r['unknown']) for r in s['risk_coverage']])
        table += audit_table(('Група','Модель','Варіант','Спільні угоди','PnL USDT','Сер. PnL','Сер. R','Win rate %'),[(r['cohort'],r['model'],r['variant'],r['n'],number(r['net']),number(r['mean_net']),number(r['mean_r'],3),number(100*r['wins']/r['n'])) for r in s['risk_pairs']])
        curve='<h2>Реалізований демобаланс</h2><p>До 200 останніх завершених угод. Просадка розрахована за всією історією відомих виходів; внутрішньопозиційна просадка та невідомі результати не враховані.</p>'+chart_svg(perf['curve'])
        status = 200
    except (sqlite3.Error, ValueError, KeyError, TypeError, OverflowError, OSError):
        notice = 'База угод поки недоступна. Перевірте запуск торгового контейнера.'
        cards = table = curve = ''
        status = 503
    body = '''<!doctype html><html lang="uk"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="refresh" content="10">
<title>h00k Scalper</title><style>
:root{color-scheme:dark;font-family:system-ui,sans-serif}body{margin:0;background:#101319;color:#e7ebf1}main{max-width:1150px;margin:auto;padding:24px}header{display:flex;gap:12px;align-items:center;flex-wrap:wrap}h1{font-size:24px}span{color:#80d8c1;font-size:13px}p,small{color:#aab3c0}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(155px,1fr));gap:12px}.metric{border:1px solid #303743;background:#181d26;padding:16px;border-radius:10px;display:grid;gap:8px}strong{font-size:20px}.scroll{overflow:auto}table{width:100%;border-collapse:collapse;font-size:13px;white-space:nowrap} .recent-trades td:first-child,.recent-trades th:first-child{position:sticky;left:0;z-index:1;background:#181d26;box-shadow:2px 0 3px #0005}.recent-trades td:first-child a{color:#80d8c1;margin-left:4px}@media(max-width:600px){.recent-trades td:first-child a{display:block;margin-left:0}}td,th{text-align:left;padding:12px 10px;border-bottom:1px solid #303743}th{color:#aab3c0}footer{color:#aab3c0;font-size:12px;margin-top:20px}
</style></head><body><main><header><h1>h00k Scalper</h1><span>PAPER TRADING · READ ONLY</span></header>'''
    body += '<p>'+esc(notice)+'</p><section class="grid">'+cards+'</section>'+curve+'<h2>Останні угоди</h2><p>Ціни округлено лише для читання; точні модельні значення — у графіку. SL/TP і R:R до витрат, не фактичний результат.</p>'+table
    body += '<footer>Демо-стратегії: fixed SL 0,30%; adaptive SL 0,15–0,50%. TP базовий 0,90%; експериментальний адаптивний TP 0,60–1,20% · Ризик до 0,25%. Реальних ордерів немає. Оновлення кожні 10 секунд.</footer></main></body></html>'
    return status, body.encode('utf-8')

def render_trade(trade_id):
    if not ID.fullmatch(trade_id):return 404,b'Not found'
    try:
        with closing(sqlite3.connect(DB,uri=True,timeout=1)) as conn:
            conn.row_factory=sqlite3.Row
            conn.execute('PRAGMA query_only=ON');conn.execute('BEGIN')
            row=conn.execute('SELECT * FROM trades WHERE id=?',(trade_id,)).fetchone()
            if row is None:return 404,b'Not found'
            signal=json.loads(row['signal']);p=json.loads(row['position'])
            def optional(sql):
                try:return conn.execute(sql,(trade_id,)).fetchone()
                except sqlite3.OperationalError:return None
            execution=optional('SELECT hold_ms FROM execution_metrics WHERE id=?')
            hold=execution[0] if execution and type(execution[0]) is int and 0<=execution[0]<=60000 else None
            depth=optional('SELECT evidence FROM depth_metrics WHERE id=?')
            depth_data=json.loads(depth[0]) if depth else {}
            audit=depth_data.get('position_audit') or {}
            exit_execution=depth_data.get('exit_execution') or {}
            recording=optional('SELECT payload FROM replay_records WHERE id=?')
            entry=optional('SELECT evidence FROM entry_metrics WHERE id=?')
            entry_evidence=json.loads(entry[0]) if entry else {}
            book_ctx=entry_evidence.get('book_context') or {}
            potential=entry_evidence.get('potential') or {}
            cont=entry_evidence.get('continuation') or {}
            moves=potential.get('target_moves_bps') or {}
        ctx=signal.get('impulse_context') or {}
        side='LONG' if p['sign']==1 else 'SHORT'
        title=f"{signal['symbol']} · {signal['exchange']} · {side}"
        quality=compare(audit.get('best_net'),row['net']);gap,ratio=quality['gap'],quality['ratio']
        details=[('Стратегія',p.get('strategy','fixed')),('Напрям сигналу','LONG' if signal.get('direction')=='up' else 'SHORT'),('Напрям позиції',side),('Модель входу','Синтетична (та сама ціна)' if p.get('entry_model')=='synthetic_same_entry' else 'Модельне виконання'),('Ціна звичайного входу',number((p.get('original_plan') or {}).get('entry'),8)),('Модельна затримка входу мс',number(p.get('entry_delay_ms'))),('Комісія за сторону %',number(p['fee']*100,4) if 'fee' in p else '—'),('Запитана кількість',number((p.get('entry_fill') or {}).get('requested_qty'),8)),('Виконана кількість',number(p.get('qty'),8)),('Різниця ціни Reverse bps',number(p.get('entry_delta_bps'))),('Час входу UTC',timestamp(row['opened'])),('Вхід (модельна ціна)',exact_model_price(p['entry'])),('Початковий SL',exact_model_price(p['stop'])),('TP',exact_model_price(p['target'])),('Вихід (модельна ціна)',exact_model_price(row['exit'])),('Причина',row['reason'] or 'open'),('Чистий PnL USDT',money(row['net'])),('Номінал позиції USDT',money(p['entry']*p['qty'])),('Найкращий спостережений PnL',number(audit.get('best_net'))),('Різниця до спостереженого максимуму',number(gap)),('Реалізація піку %',number(ratio)),('Стан порівняння',quality['status']),('Просадка позиції USDT',number(audit.get('drawdown_usd'))),('Утримання мс',hold if hold is not None else '—'),('Маршрут сигналу',signal.get('scanner_route','—')),('Стан імпульсу до входу',ctx.get('label','—')),('Темп 3с / 3с',number(ctx.get('pace_ratio'))),('Delta за напрямом %',number(ctx.get('delta_recent'))),('Відкат від екстремуму %',number(ctx.get('retreat_pct'),3)),('Ознака стакана',book_ctx.get('label','—')),('Протилежна щільність USDT',number(book_ctx.get('wall_usd'))),('Ціна щільності',number(book_ctx.get('wall_price'),8)),('Відстань до щільності bps',number(book_ctx.get('wall_distance_bps'))),('Рух котирування проти сигналу bps',number(book_ctx.get('reversal_bps'))),('Беззбиткове котирування',number(potential.get('breakeven_quote'),8)),('Необхідний рух bps',number(potential.get('hurdle_bps'))),('Попередній рух 3с bps',number(potential.get('recent_progress_bps'))),('Початковий модельний PnL bps',number(potential.get('current_net_bps'))),('Ознаки продовження',cont.get('label','—')),('Вікно сигналу мс',cont.get('window_ms','—')),('Рух у вікні bps',number(cont.get('progress_bps'))),('Рух / поріг витрат',number(cont.get('progress_multiple'))),('Delta за напрямом вікна %',number(cont.get('directional_delta_pct'))),('Застереження',' · '.join(cont.get('flags',[])) or '—'),('Джерело порога витрат',potential.get('hurdle_source','—')),('Беззбитковість повного обсягу bps',number(potential.get('full_size_hurdle_bps'))),('Пік чистого PnL bps',number(audit.get('peak_net_bps'))),('Час до беззбитковості мс',(audit.get('first_target_ms') or {}).get('0') if (audit.get('first_target_ms') or {}).get('0') is not None else '—')]
        sl_pct,tp_pct,rr=trade_levels(p)
        details.extend([('Початковий SL %',number(sl_pct,3)),('TP %',number(tp_pct,3)),('R:R (брутто)',number(rr)),('Модель TP',p.get('target_source','fixed / legacy'))])
        if isinstance(signal.get('universe'),dict):
            u=signal['universe'];details.extend([('Volume 24h USDT',number(u.get('volume_24h'),2)),('AV 1m USDT',number(u.get('av_1m'),2))])
        if p.get('quality_version'):
            quality=(entry_evidence.get('quality') or {}).get('signal') or {}
            details.extend([('Фільтр імпульсу',quality.get('reason','—')),('Рух імпульсу %',number(quality.get('progress_pct'),4)),('Мінімальний рух %',number(quality.get('move_floor_pct'),4)),('Delta імпульсу %',number(quality.get('delta_pct'))),('Прискорення від бази',number(quality.get('pace_ratio')))])
            phase=quality.get('phase') or {}
            details.extend([('Фаза імпульсу',phase.get('label','—')),('Попередній рух за 10с %',number(phase.get('prior_move_pct'),4)),('Попередня Delta %',number(phase.get('prior_delta_pct'))),('Рух 500мс / попередні 500мс',number(phase.get('progress_ratio')))])
            path=((entry_evidence.get('quality') or {}).get('entry') or {}).get('corridor') or {}
            if path:
                details.extend([('Опір стакана',path.get('label','—')),('Покриття стакана',path.get('coverage','—')),('Видима глибина bps',number(path.get('visible_extent_bps'))),('Горизонт перевірки bps',number(path.get('horizon_bps'))),('Опір 0,10% USDT',money(path.get('opposing_10bps_usd'))),('Опір 0,25% USDT',money(path.get('opposing_25bps_usd'))),('Опір 0,50% USDT',money(path.get('opposing_50bps_usd'))),('Спрямований потік USDT/с',money(path.get('aggressive_usd_per_second'))),('Опір / потік',number(path.get('path_flow_ratio')))])
            dynamics=((entry_evidence.get('quality') or {}).get('entry') or {}).get('depth_dynamics') or {}
            if dynamics:
                opposing=dynamics.get('opposing') or {};support=dynamics.get('support') or {}
                details.extend([('Динаміка стакана',dynamics.get('label','—')),('Інтервал знімків мс',number(dynamics.get('interval_ms'))),('Додано опору USDT',money(opposing.get('added_usd'))),('Зменшено опору USDT',money(opposing.get('removed_usd'))),('Зменшено підтримки USDT',money(support.get('removed_usd'))),('Зміна ціни bps',number(dynamics.get('mid_move_bps')))])
            matched=((entry_evidence.get('quality') or {}).get('entry') or {}).get('trade_match') or {}
            if matched:
                details.extend([('Зіставлення стрічки',matched.get('label','—')),('Покриття стрічки',matched.get('coverage','—')),('Угоди за зіставленими цінами USDT',money(matched.get('trade_usd'))),('Зменшення, сумісне з угодами USDT',money(matched.get('trade_consistent_reduction_usd'))),('Непояснене зменшення USDT',money(matched.get('unexplained_reduction_usd'))),('Ознака поповнення USDT',money(matched.get('refill_proxy_usd')))])
                candidate=matched.get('candidate') or {}
                if candidate:
                    details.extend([('Ціна можливої абсорбції',number(candidate.get('price'),10)),('Видима щільність до USDT',money(candidate.get('before_usd'))),('Видима щільність після USDT',money(candidate.get('after_usd'))),('Агресивні угоди на ціні USDT',money(candidate.get('trade_usd')))])
        if p.get('reverse_net_levels'):
            trigger=depth_data.get('net_trigger') or {}
            details.extend([('Ціль чистого PnL %','+0,30'),('Стоп чистого PnL %','−0,30'),('SL / TP','Орієнтовні котирування; рішення за чистим PnL'),('PnL на момент сигналу виходу %',number(trigger.get('net_pct'),4)),('Джерело оцінки виходу',trigger.get('source','—'))])
        if p.get('entry_model')=='delayed_ioc_depth':
            details.extend([('Залишок невиконаного входу',number((p.get('entry_fill') or {}).get('remaining_qty'),8)),('Затримка виходу мс',number(exit_execution.get('observed_delay_ms'))),('Залишок позиції після IOC',number(exit_execution.get('remaining_qty'),8)),('Відомий PnL виконаної частини',money(exit_execution.get('known_partial_net'))),('Ризик на момент виконання',money(p.get('arrival_stop_risk'))),('Перевищення бюджету на вході','Так' if p.get('risk_overrun') else 'Ні')])
        details.extend(('Рух для чистих '+str(t)+' bps',number(moves.get(str(t)))) for t in (0,10,25,50,100))
        body='<h1>'+esc(title)+'</h1><div class="grid">'+''.join('<div><small>'+esc(k)+'</small><strong>'+esc(v)+'</strong></div>' for k,v in details)+'</div>'
        body+='<p>Різниця з максимумом є ретроспективною оцінкою, не доказом можливості передбачити найкращий вихід. Частку показано при додатному спостереженому максимумі, навіть якщо угода завершилася збитком. При відсутньому або суперечливому максимумі різниця не розраховується. Пропуски котирувань можуть занижувати спостережений максимум.</p>'
        if recording is None:body+='<p>Запис Replay відсутній або вже видалений за лімітом зберігання.</p>'
        else:
            try:
                data=decode(recording[0]);points=samples(data)
                if any(data['position'][k]!=p[k] for k in ('entry','qty','sign')):raise ValueError('position mismatch')
                markers=[(0,p['entry'],'Вхід','#80d8c1')]
                if hold is not None and num(row['exit']):markers.append((hold,row['exit'],'Вихід','#f2bc78'))
                body+='<h2>Котирування BID / ASK</h2><p>BID — блакитна, ASK — фіолетова, сіра зона — після завершення основної позиції. SL початковий, не історія trailing stop. Точки мають підказки з часом і ціною.</p>'
                body+=chart([('BID',[(t,b) for t,b,_,_ in points],'#76b7ed'),('ASK',[(t,a) for t,_,a,_ in points],'#b59be8')],[('Вхід',p['entry'],'#80d8c1'),('SL',p['stop'],'#e37580'),('TP',p['target'],'#80d8c1')],markers,hold)
                net=net_series(data,hold)
                body+='<h2>Модельний PnL до виходу</h2><p>Тільки записані оцінки виконання повного обсягу; розриви при відсутній ліквідності або інтервалі понад секунду. Без відомого часу виходу графік PnL не будується.</p>'
                body+=chart([('PnL',net,'#80d8c1')],[('0 USDT',0,'#657184')],[(hold,row['net'],'Вихід','#f2bc78')] if hold is not None and num(row['net']) else [],unit='USDT')
                try:
                    if p.get('entry_model')=='delayed_ioc_depth' or p.get('reverse_net_levels'):
                        raise ValueError('legacy trailing replay does not model net triggers or delayed IOC')
                    alternatives=evaluate_trailing(data,p)
                    body+='<h2>Replay: фіксація чистого прибутку</h2><p>Експериментальні виходи для того самого входу та обсягу, початкового SL і TP. Активація/відступ у назві — bps чистого PnL від номіналу позиції. Контроль без трейлінгу; всі сценарії без flow/fade. Можуть використовувати записані котирування після основного виходу. Невідомий результат не замінюється нулем.</p><table><thead><tr><th>Сценарій</th><th>Причина</th><th>PnL USDT</th><th>Пік USDT</th><th>Час мс</th></tr></thead><tbody>'
                    for name,r in alternatives.items():
                        body+='<tr>'+''.join('<td>'+esc(v)+'</td>' for v in (name,r['reason'],number(r['net']),number(r['peak_net']),r['hold_ms'] if r['hold_ms'] is not None else '—'))+'</tr>'
                    body+='</tbody></table>'
                except (ValueError,TypeError,KeyError,OverflowError,IndexError):
                    body+='<p>Недостатньо коректних даних для порівняння трейлінгу.</p>'
                body+='<p>Кадрів: '+esc(len(points))+' · '+('Запис обрізано. ' if data['truncated'] else '')+'Причина завершення запису: '+esc(data['end_reason'])+'. Не повний ринковий потік.</p>'
            except (ValueError,TypeError,KeyError,OverflowError,IndexError,zlib.error):body+='<p>Запис Replay пошкоджений або несумісний.</p>'
        page='<!doctype html><html lang="uk"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Scalper · Угода</title><style>:root{color-scheme:dark;font-family:system-ui}body{background:#101319;color:#e7ebf1;margin:24px}main{max-width:1150px;margin:auto}a{color:#80d8c1}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px}.grid div{border:1px solid #303743;padding:12px;border-radius:8px}small,strong{display:block}p,small{color:#aab3c0}</style><main><a href="/">← Статистика</a>'+body+'</main></html>'
        return 200,page.encode('utf-8')
    except (sqlite3.Error,ValueError,TypeError,KeyError,OverflowError,OSError):
        return 503,b'Trade data unavailable'

class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(5)
    def do_GET(self):
        if self.path == '/':
            status,data=render()
        elif len(self.path)<=512:
            try:
                parsed=urlsplit(self.path)
                query=parse_qs(parsed.query,max_num_fields=1)
                ids=query.get('id',[])
                if parsed.path!='/trade' or len(ids)!=1:raise ValueError('bad request')
                status,data=render_trade(ids[0])
            except ValueError:
                self.send_error(404);return
        else:
            self.send_error(404);return
        self.send_response(status)
        self.send_header('Content-Type','text/html; charset=utf-8')
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Content-Security-Policy',"default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass
    def log_message(self, *args):
        pass

if __name__ == '__main__':
    HTTPServer(('0.0.0.0',8317),Handler).serve_forever()
