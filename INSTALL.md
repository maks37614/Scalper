# Installation on the existing h00k VPS

Paper trading only; do not enter exchange API keys. Requires existing Docker Compose, systemd, Python 3 and Hunter data volume h00k_app_data. Run as root. Existing h00k.top code and containers are not changed.

    git clone https://github.com/maks37614/Scalper.git /home/ubuntu/trader
    cd /home/ubuntu/trader
    bash install.sh

If Hunter has more than one enabled account, privately identify your own account on the host and set HUNTER_USER_ID in bridge.env (copy bridge.env.example, chmod 600, edit with nano). Do not share IDs or raw Hunter JSON. Restart only the bridge:
    
    systemctl restart h00k-impulse-bridge

Enable Hunter for the desired futures exchange(s), direction both for LONG/SHORT, and observed trade activity; existing Telegram confirmation and notification quota still govern persisted events. No API key needed. The bridge exports only public fields and does not write to the source volume.

    cd /home/ubuntu/trader
    systemctl status h00k-impulse-bridge --no-pager
    docker compose -p h00k-impulse-trader ps
    docker compose -p h00k-impulse-trader logs -f trader
    docker compose -p h00k-impulse-trader exec -T trader python /app/report.py

Stop: docker compose -p h00k-impulse-trader stop trader; systemctl stop h00k-impulse-bridge.
Restart: systemctl start h00k-impulse-bridge; docker compose -p h00k-impulse-trader up -d.
Never use down -v unless deliberately deleting paper trading history. A restart during an open simulated trade marks it unresolved and prevents further entries. Review before restarting.

## Defaults and limitations
The bot uses a separate SQLite ledger, 1000 USDT initial virtual balance, fixed 0.30% stop and 0.90% target, 15s nominal holding limit, 0.25% modeled risk including ordinary fees/slippage, 1% UTC daily loss limit, one position, 30s entry cooldown, max 1x notional. Fee 0.06% each side, slippage 0.05% each side, max spread 0.08%, entry deviation <=0.1%. Decision age <=1s, original activity <=2.5s. Parameters currently fixed in trader.py, not a web panel. Quotes can gap and losses exceed modeled risk; unresolved exits halt subsequent entries. No real orders, funding, exchange filters, full depth, trailing/adaptive exits or actual execution latency measurement. Opening a new public quote socket after a signal can lead to many missed entries. Hunter history depends on notification limits. Live-market integration and deployment not yet validated. This project uses small extra host resources. Offline tests: python -m pip install websockets==16.0; python -m unittest -v test_trader.py.

## Read-only dashboard at trader.h00k.top
The separate dashboard listens on 127.0.0.1:8317 on the host. It reads the paper SQLite ledger without opening real orders or modifying records. No configuration controls yet. Check using GET:
    
    curl -sS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8317/

For public access create a DNS A record trader pointing to the VPS, configure a separate Nginx virtual host with HTTPS and password authentication. Do not expose port 8317 or the database publicly. See DASHBOARD.md.

## Audit update
Bridge heartbeat and status are required. Update bridge and containers together using install.sh. The dashboard shows the latest Hunter signal, bridge state, heartbeat and outcomes of actual attempts retained seven days. The history count is not a lifetime signal counter; snapshots may omit events due to Hunter quotas. No retroactive fills. An unconfigured bridge pins its first unique enabled account for the process lifetime; for stable selection across restarts set HUNTER_USER_ID explicitly. Current one-second entry deadline includes connection setup; a warm quote feed is not yet implemented. Bybit unchanged level-1 snapshots refresh liveness only with newer timestamps and consistent prices/sizes. Daily remaining modeled risk caps new positions; gaps can still exceed it. No live orders.

## Quote connection warm-up and signal observation
One idle, unsubscribed public socket per exchange is attempted; a single trade may temporarily add a third connection while a standby is replaced. A signal subscribes to its instrument over the standby socket if available, otherwise opens a direct socket. No market-wide book subscription. A new quote is still required within the original 1-second decision deadline. The dashboard shows standby state, newly observed signals (not old initial history), and observed block reasons; it continues observing while a position is open. Quote availability and latency must be validated on the VPS. No automatic recovery of unresolved simulated fills, no real orders. Source notification quotas remain unchanged.

## Durable audit update
The trader takes an exclusive process lock on its own ledger, records trade and outcome atomically, and persists decision-to-entry latency, route, observed best/worst executable-side price movement in basis points (before exit fees/slippage), and holding time. These are paper measurements, not actual fills. SIGTERM/SIGINT stop new entries and mark any remaining open position unresolved rather than inventing an exit. Updating during an open paper trade can therefore halt new entries; check before updating. No automated reconciliation of missing market data. Legacy closed trades without execution metrics show blanks.

A triggered paper exit is latched. If first-level liquidity is insufficient, the model waits at most 750 ms for a fresh executable quote with sufficient size, without cancelling the original stop/target/timeout. Actual subsequent quote and assumed slippage determine PnL. If none arrives, the trade remains unresolved and new entries halt. This is a bounded simulation, not a guarantee of real execution or a full-depth fill model.

## Optional adaptive paper strategy
Default remains fixed. To experiment, set SCALPER_STRATEGY=adaptive in the local Compose .env (preserve other lines), then run install.sh when no position is open. Set fixed to revert. Bridge exports only validated Hunter five-second range evidence. Adaptive stop is max(0.15%, 1.5× baseline p90 range, 0.5× recent range, 2× spread + 0.05%); reject missing evidence or required distance above 0.50%. TP remains 0.90%; sizing retains existing risk and fees/slippage. Trailing activates after 0.45% favorable executable quote movement, never widens the original stop, and attempts to cover modeled costs; gaps can still cause losses. Price-only fade requires at least five seconds, insufficient follow-through and adverse retracement; it is not a market-trade flow detector. These rules are experimental, not backtested. Dashboard separates outcomes by mode; the account, cooldown and risk budget remain shared. No actual orders. Run python -m unittest -v test_strategy.py for pure strategy checks.

## Optional trade-flow evidence
Adaptive mode collects public trades only while a position is open, on an independent socket; fixed mode is unchanged. Binance uses aggregate market trades (ordinary quantity nq where provided), Bybit excludes flagged block/RPI trades. Two adjacent 2-second arrival windows require 4 seconds of coverage, recent evidence, five events and at least 1000 USDT per window. Binance aggregated events are not individual fill counts. Delayed/duplicate/gapped/overflowed evidence cannot trigger exits until coverage returns. With SCALPER_FLOW_EXIT=1 and SCALPER_STRATEGY=adaptive, an optional price-confirmed opposing-flow exit can trigger after 5 seconds: prior directional delta >=20%, recent <=-25%, recent turnover at least half of previous, retracement >=0.15%, favorable move <=0.10%. Stop/target/timeout and existing price-fade take precedence. Default SCALPER_FLOW_EXIT=0 collects evidence only. Flow disconnection never disables price-based stops. Dashboard shows evidence at exit, not live tape. Thresholds are experimental and unvalidated; no live orders or keys.

## Optional depth execution
SCALPER_DEPTH=1 selects Binance partial top-20 depth at 100 ms or Bybit level-50 snapshot/delta instead of BBO; default 0 preserves existing strategy. One instrument per session. Entry size uses the upper allowed entry-price bound; the model walks visible levels, rejects insufficient depth, >5 bps book impact or the existing 0.1% price-deviation limit. Exit walks the opposite side without an impact cap; insufficient depth retains the existing bounded wait and halt. A 5 bps residual adverse slippage assumption remains on top of visible depth impact. Snapshot inconsistency, disconnect or Binance previous-update gap invalidate the book. Bybit monotonic IDs do not prove complete coverage; resnapshots conservatively terminate an active simulation. Band imbalance and opposing displayed liquidity within 10 bps of midpoint are recorded at entry and exit only; they are not proof of absorption or cancellations. This is optional experimental paper modeling, not queue simulation or real fills. Live feed compatibility not yet verified. Run python -m unittest -v test_depth_book.py for deterministic module checks.

## Observational liquidity audit
When SCALPER_DEPTH=1, record a bounded per-position audit on the opposing side within 10 bps of midpoint. A large displayed level is at least 10,000 USDT and at least 4× median of at least four visible levels. Track the same price for up to 3 seconds, only while inside the visible range and band; a drop to <=40% and return to >=80% of original size are observed depletion/refill, not identified cancellations or executions. Candidate absorption additionally requires valid adaptive trade-flow evidence, directional delta >=35%, aggressive turnover >=max(10,000 USD, half the displayed level), a persistent nearby wall and <=4 bps midpoint displacement over about 2 seconds. At most 10 samples/second and 24 retained samples. Reset comparison across gaps >600 ms. Counters are observations, not unique orders. No automatic entries or exits from this module. Dashboard shows summaries on completed or unresolved trades. Local deterministic module tests: python -m unittest -v test_liquidity.py.

## Market evidence audit
All paper trades now collect price-only failed-follow-through candidates (not confirmed false breakouts). With depth enabled, both opposing and supporting sides also collect displayed liquidity vacuum observations within a fixed 10 bps price band. Require visible outer coverage, at least four baseline samples over >=500 ms, baseline >=10000 USDT, and depth <=35% of baseline for >=200 ms; reset across quote gaps or midpoint shifts >2 bps. Re-arm after recovery >=80%; observation window at most 3 seconds. Impulse audit checks after 3 seconds and at least 2 seconds of continuous quotes: reversal after >=20 bps favorable movement and >=25 bps retracement with price <=-5 bps versus entry; or <10 bps favorable movement and <=-15 bps adverse. Opposing trade-flow confirmation is recorded separately if available. Early exits before sufficient coverage cannot be classified. Neither detector changes trading decisions. Results appear in the dashboard only after closure. New module tests: python -m unittest -v test_market_audit.py.

## Entry quality audit
No change to entry or exit thresholds. Record signal/decision/quote ages, signed entry deviation, directional midpoint movement, spread and estimated execution cost in basis points (1 bps = 0.01%) when a quote is obtained. Accepted trades use modeled fill; rejected trades with a quote usually use BBO estimates. No-quote attempts still appear in normal outcomes but do not invent entry evidence. Store accepted evidence atomically with the trade and keep rejected evidence for seven days. Dashboard cohorts separate strategy, depth model, flow exit flag and decision-age band; they are observational, not a simultaneous A/B test and not a forecast of continuation. Unknown PnL excluded from mean and win rate. Run python -m unittest -v test_entry_audit.py for deterministic calculations.

## Matched shadow exits
SCALPER_SHADOW=1 (default) compares four fixed exit scenarios on every admitted paper entry, sharing entry fill and quantity; the scenarios are not independent wallets or equal-risk sizing. Stops/targets/hold times: 0.20%/0.60%/10s; 0.30%/0.90%/15s; 0.50%/0.90%/15s; 0.30%/0.50%/5s. Each uses the same observed quote/depth, fee/slippage assumptions, 750 ms bounded depth wait, and latched trigger. No extra subscriptions; after main closure keep observing until scenarios resolve or the session ends. Main PnL and daily risk are unaffected; the existing 30-second entry cooldown is longer than the nominal observation window. Missing data/restart mark shadow outcomes unresolved, not zero. The dashboard reports coverage and matched complete-case comparison, which may have selection bias; rejected signals are not simulated and no out-of-sample profitability is established. SCALPER_SHADOW=0 disables new scenarios. Tests: python -m unittest -v test_shadow.py.
