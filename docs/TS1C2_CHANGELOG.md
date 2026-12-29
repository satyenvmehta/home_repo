# TS1C.2 - Market refresh scheduling

Requires the committed TS1C.1 and base_lib Phase 7A.3. Only new TS files
and tests; the existing market-data service, Security Master, Redis
schema, and TP/base_lib code are unchanged.

## Application interface

    from ts.market.market_refresh_scheduler import MarketRefreshScheduler, MarketRefreshSchedule

    tickers = sync.eligible_tickers(market_service.ticker_policy,
                                    priority_sources=["my_symbols", "ticker_file"])
    scheduler = MarketRefreshScheduler(market_service, tickers)
    cycle = scheduler.run_cycle()

Keep one scheduler instance alive between cycles. The application can
control polling or call the supplied bounded command. No threads or
background scheduling starts on import or construction.

## Defaults

- Quote batch: 25 tickers every 1 minute, only during regular NYSE sessions.
- Fundamentals batch: 10 tickers every 15 minutes, independent of market hours.
- Shared provider cooldown: 5 minutes after an expected provider failure.
- The CLI starts more conservatively: 5 tickers per component, poll every
  60 seconds, one cycle unless explicitly increased.
- Existing cache thresholds and TTLs are unchanged: 5-minute quote
  freshness / 3-day retention; 7-day fundamentals freshness / 14-day
  retention. Cadence is how often to check batches, not a guaranteed data
  update interval or an exchange quote timestamp.
- Each component has its own rotating cursor; no starvation from always
  starting at the first N symbols. The cursor moves by attempted tickers
  (including cache hits, unsupported and no-data outcomes). If a provider
  fails, resume from the failed ticker after both cooldown and its
  component interval have elapsed. The other component also observes
  the shared cooldown. Failed storage/contract/programming operations
  propagate instead of being treated as recoverable provider failures.
- The ticker snapshot, cursor and cooldown are process-local. Restarting
  reloads files, resets both cursors, and retains existing Redis data;
  a changed universe requires a restart/new scheduler. No persistence,
  concurrency, retries within a cycle, or global cross-process rate limit.
  Use one refresh writer per cache namespace.
- The quote gate uses the existing NYSE schedule (holiday and early
  close support) at batch start, not at every individual request.
  This is for the US regular market session, not exchange-specific
  scheduling for foreign assets, premarket or after-hours.

The actual calendar package is lazy/optional for offline runs. If it
is unavailable, the default live command refuses to proceed rather
than assume weekday hours. An explicit --quotes-anytime disables the
gate; this is useful for deliberate closed-market testing.

## Offline demo

    python -m ts.market.market_refresh_scheduler

Uses a synthetic provider and in-memory cache. No live connections.

## Application command

Preview the actual source files, no Redis or Yahoo requests:

    python -m ts.market.market_refresh_app --data-dir "G:\My Drive\vepar" --source my_symbols

Then explicitly opt in using your Redis host/port (6379 is only an example):

    python -m ts.market.market_refresh_app --data-dir "G:\My Drive\vepar" --source my_symbols --run --redis-host localhost --redis-port 6379 --cycles 3

The command syncs selected ticker identities with zero reference
lookups, uses only eligible classified master tickers, then performs
bounded polling. It uses the existing provider and repository. To test
outside regular market hours, append --quotes-anytime intentionally.
Without --source the four active ticker sources are combined and
my_symbols/ticker_file are prioritized. To configure batch sizes, use
--quote-batch and --fundamentals-batch. The command refuses invalid
source rows before writing. No changes to existing preview/sync commands.

Use --cycles N (for example 10) to retain scheduler state across N
cycles. A one-cycle invocation repeatedly launched externally would
reset the cursor. No Windows task has been installed or configured.

## Validation

11 new offline tests cover independent cadence, cursor rotation,
cache reuse, shared cooldown, retry of the failed ticker, closed-market
gate (mocked calendar including early close and holiday), explicit
override, validation, and live application wiring with simulated
Redis/provider. Actual NYSE calendar package is not installed in the
test environment. No real provider/Redis I/O or actual user files tested.

## Files

- ts/market/market_refresh_scheduler.py
- ts/market/market_refresh_app.py
- tests/test_ts_market_scheduler_1c2.py
- TS1C2_CHANGELOG.md (copy to docs/)

All 171 TS regression tests passed. Offline demo and application help ran.
Base_lib dependency checker reported 0 errors and 2 existing warnings.
Full repository suite was not run.
