# TS1C.1 - Active ticker universe market-data refresh

Requires TS1B.5B and base_lib Phase 7A.3. This is an incremental package;
no changes to base_lib, legacy TP, file loading, existing market data
models, Redis keys/schema/TTL, or provider implementations.

## Application interface

    tickers = sync.eligible_tickers(
        market_service.ticker_policy,
        priority_sources=["my_symbols", "ticker_file"],
    )
    batch = market_service.get_many(tickers, limit=10)
    records = batch.market_data()  # list[MarketData]

Here sync is a TickerSyncResult from TickerUniverseService and
market_service is the existing MarketDataService configured with
YahooFinanceProvider and RedisMarketDataRepository. The registry returns
the classified master Ticker instances, not newly created identities.

Use source="my_symbols" to restrict eligibility to one file. UNKNOWN and
excluded securities are not queried; default market eligibility is
confirmed STOCK or ETF. If a symbol is removed from the active files,
its master record remains untouched but is not included in the batch.
No duplicate market requests occur for overlapping source membership.

get_many() validates the input before I/O, deduplicates in supplied order,
and limits attempted tickers (including cache hits). Default limit is
25, quotes only. The batch includes per-component outcomes and ordered
remaining_tickers. A provider error (including a labeled cached fallback
caused by a provider error) stops the batch after the affected ticker.
The failed ticker is in results, not remaining_tickers; review and retry
it separately once the provider recovers. Other expected no-data cases
continue. Contract, cache/storage and unexpected errors propagate.
Previous successful cache writes are preserved. No automatic retries,
concurrency, scheduling, or global provider request limit.

For fundamentals only, call get_many(tickers, limit=10,
include_quote=False, include_fundamentals=True). The existing service
can also request both components, which can attempt two component fetches
per ticker before the batch evaluates the provider outcome.

The existing freshness policies remain quotes 5 minutes and fundamentals
7 days, measured from retrieval time (not exchange observation time).
Redis retention remains 3 days / 14 days respectively. No explicit
cache TTL changes or master expiration. No generic repository abstraction
added in this phase; existing domain repositories are reused.

## Standalone demo (offline)

    python -m ts.market.market_data_service

## Real files, explicit opt-in

Preview is unchanged and makes no Redis writes or Yahoo requests:

    python -m ts.reference.ticker_universe_service --data-dir "G:\My Drive\vepar"

After reviewing the preview, specify your actual Redis port/host. The
following is an example for localhost:6379 (change for your setup):

    python -m ts.reference.ticker_universe_service --data-dir "G:\My Drive\vepar" --sync --redis-host localhost --redis-port 6379 --market-source my_symbols --market-limit 5

This registers current identities in the existing master and refreshes
only quotes for up to five eligible tickers in MySymbols.xlsx. Without
--market-source all four active sources are considered, with my_symbols
and ticker_file first. --resolve-limit is still zero by default, so newly
registered UNKNOWN tickers are skipped. To classify a small number first,
explicitly add --resolve-limit 5. A reference provider error skips market
refresh for this run. Existing master classifications are reused.

A second identical run should use fresh cached quotes, if available. If
starting subsequent pages, use --market-offset N based on the printed
offset only when the eligible source snapshot/order is unchanged.
On provider failure the printed retry offset includes the failed ticker.
No live requests or writes were made in development.

## Files

- ts/market/market_data_service.py
- ts/reference/ticker_universe_service.py
- tests/test_ts_market_batch_1c1.py
- TS1C1_CHANGELOG.md (copy to docs/)

## Validation

Eight new offline integration tests exercise real repository codecs with
in-memory Redis and a mocked provider; batch ordering, eligibility,
deduplication, limits, cache hits, fallback/stop, independent fundamentals,
and explicit command-line opt-in. Both existing standalone demos run.

All 160 TS regression tests passed (including the eight new tests).
Full repository suite and live services were not tested.
