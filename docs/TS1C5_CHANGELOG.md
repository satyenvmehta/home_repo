# TS1C.5 - Unified TS initializer

Requires TS1C.4. Adds one application/service module, one test module and
this changelog. No changes to any existing TS, TP, base_lib, Redis keys,
retention policies, source files or scheduler.

## Why

Previously, the reference/master synchronization and market-data
refresh were separate commands. They each created their own provider.
The initializer makes initial setup one operation, using the existing
services and a single YahooFinanceProvider instance.

## Walkthrough

    TickerFileLoader (base_lib ETL)
       -> TickerLoadResult (four sources, deduplicated TickerUniverse)
       -> TickerUniverseService (permanent Security Master)
       -> eligible classified canonical Ticker objects
       -> MarketDataService (cache first, quotes + fundamentals)
       -> TSInitializationResult

Read ts/ts_initializer.py, starting at the TSInitializer.initialize
method. It performs orchestration only. The file loader, master repository,
provider, ticker policy and market service remain responsible for their
existing tasks. The program entry point (main) creates one Redis connection
and one provider. Both services receive that same provider.

The Python interface accepts a data directory or an already loaded
TickerLoadResult, so a caller need not read the files twice:

    provider = YahooFinanceProvider()
    initializer = TSInitializer(
        TickerUniverseService(RedisTickerRepository(client), provider),
        MarketDataService(provider, RedisMarketDataRepository(client)))
    result = initializer.initialize(data_dir, source="my_symbols",
                                    reference_limit=20, market_limit=5)

Inspect result.sync, result.market_batch, result.eligible_count and
result.loaded. The caller owns the injected Redis connection.

## Run on Windows PowerShell

Preview (reads all four source files; no Redis connection or Yahoo requests):

    python -m ts.ts_initializer --data-dir "G:\My Drive\vepar" --source my_symbols

Register all sources and classify/initialize a bounded selection:

    python -m ts.ts_initializer --data-dir "G:\My Drive\vepar" --source my_symbols --run --redis-host localhost --redis-port 6379 --resolve-limit 20 --market-limit 5

- All four source files are always used for identity registration.
- --source restricts classification and market initialization only.
  Omit it for the combined universe. my_symbols and ticker_file take
  priority over the remaining sources.
- --resolve-limit bounds UNKNOWN reference attempts (20 by default).
  Classified master identities are reused. 0 disables classification.
- --market-limit bounds eligible tickers processed (5 by default).
  Cache hits count toward the limit. 0 disables both market components.
- With both limits 0, only registration/reuse of active identities occurs.
- --market-offset skips an explicit number of eligible classified
  tickers. With a stable eligible ordering, --resolve-limit 0
  --market-offset 5 --market-limit 5 can process the next five.
  If classification or source files change, the ordering can change.
  Offset is not a persistent cursor. The periodic scheduler remains the
  recommended way to refresh the entire eligible universe over time.
- --skip-reference SYMBOL is repeatable, skips UNKNOWN lookups only,
  and does not delete the identity or exclude a classified ticker from
  market data eligibility.
- Redis database defaults to 0. Optional credentials continue to use
  TS_REDIS_USERNAME and TS_REDIS_PASSWORD environment variables.
- This is an explicit one-time initialization, so quote retrieval is
  permitted outside market hours, subject to existing freshness policies.
  The ongoing market_refresh_app retains its own market-hours safeguards.

## Failure behavior and limitations

Invalid source rows prevent live initialization before Redis writes.
All active identities are registered before classification.
A reference provider error stops further provider calls, including the
market stage. A market provider error stops the market batch using
existing service behavior. The CLI returns nonzero on these failures;
completed writes remain. No transaction spanning all sources/services,
no automatic retries, no persistent cursor. Old master entries are not
deleted. An UNKNOWN or unsupported security remains in the master.

The shared Yahoo raw response cache is optional reuse, not a promise
that every classified ticker needs only one retrieval: the response must
remain fresh and resident when the market stage runs. Accurate quote
and fundamentals status/timestamps remain governed by existing services.
A reference limit of 20 and market limit of 5 means at most 20 reference
attempts and 5 market tickers processed, not a bound of 25 HTTP calls.

## Test

    python -m unittest discover -s tests -p "test_ts_initializer_1c5.py" -v
    python -m unittest discover -s tests -p "test_ts*.py"

Offline tests exercise full file loading, permanent registration, selective
classification, shared raw response reuse, cache hits, registration-only
mode, offsets, failure stops, invalid rows, and preview/live CLI wiring.
Actual production Redis, files and Yahoo were not exercised.

## Files (copy relative to repo root)

- ts/ts_initializer.py
- tests/test_ts_initializer_1c5.py
- TS1C5_CHANGELOG.md (place in docs/)

All 202 TS regression tests passed, including seven new tests. CLI help passed. Base_lib dependency checker: 0 errors and 2 existing warnings. Full repository test suite not run.
