FROM python:3.13-slim AS runtime
WORKDIR /app
RUN pip install --no-cache-dir websockets==16.0
COPY trader.py report.py dashboard.py warm_quotes.py strategy.py trade_flow.py depth_book.py liquidity.py market_audit.py entry_audit.py shadow.py replay_capture.py replay_report.py performance.py signal_diagnostics.py health.py quote_entry.py recovery.py risk_shadow.py polling.py impulse_entry.py position_audit.py trade_view.py exit_quality.py trail_replay.py trail_report.py market_scanner.py fast_impulse.py activity_profile.py micro_impulse.py impulse_context.py entry_book_context.py entry_potential.py continuation.py cost_model.py hot_quote.py risk_budget.py reverse_trade.py paper_execution.py impulse_quality.py market_universe.py entry_trade_match.py rejection_audit.py entry_path.py adaptive_entry.py feed_watchdog.py entry_score.py adaptive_stop.py candidate_report.py relative_market.py /app/
RUN mkdir -p /data /signals && chown 65532:65532 /data /signals
USER 65532:65532
CMD ["python","-u","trader.py"]

FROM runtime AS verify
COPY bridge.py test_*.py /app/

FROM runtime AS production
