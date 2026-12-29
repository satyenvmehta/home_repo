# TS1C.3 - Cached market data retrieval and numeric screening

Requires committed TS1C.2. New read-only modules; no changes to base_lib,
legacy TP, Redis schema, refresh scheduling or Yahoo provider.

## Application interface

    from ts.market.market_data_reader import MarketDataReader
    from ts.market.market_data_screener import MarketDataScreener, MarketMetric as M, ScreenRule

    reader = MarketDataReader(market_repository)
    tickers = sync.registry.list_tickers()
    readings = reader.get_many(tickers)
    screener = MarketDataScreener()
    screened = screener.screen(
        readings, [ScreenRule(M.PRICE, minimum=40, maximum=50)],
        sort_by=M.PRICE, descending=True,
    )
    records = screened.market_data()  # list[MarketData]

The numeric bounds above are merely synthetic demonstration values. No
buy/sell strategy, scoring system, investment action, or portfolio
logic is defined. The application supplies its own filtering criteria.

The reader uses the existing Redis repository get(ticker) method only.
It accepts canonical master tickers, checks metadata, deduplicates in
input order, and provides one read result per symbol. The reader does
not instantiate a market provider, refresh data, write Redis, or
register missing master identities. Unexpected storage errors propagate.

## Data quality

For each component, the result exposes a CacheStatus and retainable
cached data for inspection. result.market_data includes only components
marked FRESH. Stale values are not silently used in screen rules. Missing
values stay None, never zero. Quote and fundamentals are independent.

Defaults: quotes retrieved within the last 5 minutes, fundamentals
retrieved within 7 days, inclusive at the boundary. These are retrieval
ages, not observation freshness. Future timestamps are rejected.
MarketReadPolicy supports explicit expected_source and
quote_observation_max_age. The latter excludes quotes with missing or
too old as_of timestamps. If not supplied, as_of is not required and
retrieval freshness alone does not guarantee recent observations.
By default snapshots from different providers can be combined; each
component retains its own source and time. No currency conversion is
performed: price and market-cap comparisons assume compatible units.
A full batch uses one reference clock time; concurrently refreshed
snapshots newer than that reference are conservatively excluded.

## Screening

- Default TickerPolicy admits confirmed STOCK only for screening.
  Pass a custom policy to include ETFs or exclude symbols.
- Multiple numeric range rules are inclusive and use AND.
- All per-rule outcomes are retained. A definite false rule gives
  NO_MATCH; otherwise a missing required metric gives MISSING_DATA.
  A ticker with no usable components also gives MISSING_DATA, even
  with no rules. An ineligible ticker is reported separately.
- Quote-derived fields use existing QuoteData methods (daily change,
  distance below 52-week high, intraday range, relative volume).
  Other supported metrics are direct numeric quote/fundamentals fields.
  No division by zero, no artificial zero; non-finite computed values
  are treated as unavailable. Negative metrics are retained.
- Sort optional; absent sort values last in either direction, ties
  ordered by symbol. Integer field precision is preserved.
- Returns typed MarketData objects, not DataFrames; decisions report
  cache status and rule-level results. No history, RSI, sector averages
  or transaction-dependent signals in this phase.

## Offline demos

    python -m ts.market.market_data_reader
    python -m ts.market.market_data_screener

## Screen actual files and existing cache

Preview (no Redis connection):

    python -m ts.market.market_screen_app --data-dir "G:\My Drive\vepar" --source my_symbols

Explicit cache read and sort (6379 is only an example, use your port):

    python -m ts.market.market_screen_app --data-dir "G:\My Drive\vepar" --source my_symbols --read-cache --redis-host localhost --redis-port 6379 --sort-by day_change_pct --descending

No filters are assumed in that command. Use --metric, --minimum and/or
--maximum to apply a caller-chosen numeric rule. Python supports
multiple rules. --limit controls display only, not data retrieval.
--include-etfs enables ETF screening. --quote-max-age-minutes permits
explicit historical snapshot use, and --quote-observation-max-age-minutes
adds an observation freshness requirement. Missing master symbols are
reported without registration; invalid source rows are rejected before
connecting. This command neither creates nor refreshes any records.

## Files

- ts/market/market_data_reader.py
- ts/market/market_data_screener.py
- ts/market/market_screen_app.py
- tests/test_ts_market_screen_1c3.py
- TS1C3_CHANGELOG.md (copy to docs/)

## Validation

12 new offline tests passed for actual repository codecs using a
simulated Redis client, source selection, read-only invariants,
freshness, quote/fundamental independence, derived metrics, sorting,
eligibility and rule diagnostics. Demos and command help passed.
No real Redis/Yahoo I/O or actual user files were tested.

All 183 TS regression tests passed including the 12 new tests.
Base_lib dependency checker reported 0 errors and 2 existing warnings.
Full repository suite was not run.
