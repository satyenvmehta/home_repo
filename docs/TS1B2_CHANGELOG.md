# TS1B.2 - OO MarketData and Redis market cache

Requires TS1A with demos, TS1B.1, and TS1B.1A. This is an additive change.
No existing TP, common_include, base_lib, TS files or legacy keys change.

## Apply

Copy the following files into home_repo preserving paths:

- ts/market/__init__.py
- ts/market/market_data.py
- ts/market/redis_market_data_repository.py
- tests/test_ts_market_data_1b2.py
- TS1B2_CHANGELOG.md (copy into docs/)

## Design

MarketData joins a master Ticker with optional QuoteData and
FundamentalsData. These are immutable dataclasses with native Python
values; no BaseObject or BaseString wrappers are needed. The small
internal _Snapshot base shares identity, timestamp and data validation.
The model avoids duplicating security name/type/exchange. Supply the
Ticker from TickerRegistry or RedisTickerRepository when loading market
data. A ticker can have a quote, fundamentals, both, or neither.

QuoteData carries price, previous close, open/high/low, bid/ask, volume
and average volume, 52-week high/low, 50/200-day average, and currency.
FundamentalsData carries trailing/forward P/E, PEG and trailing PEG,
dividend yield, return on equity, debt/equity, market capitalization,
beta, profit and operating margins, revenue and earnings growth,
book value per share, sector and industry.

All snapshots have normalized symbol, source, fetched_at and optional
as_of. Timestamps must be timezone-aware and are converted to UTC.
fetched_at is retrieval time; as_of is provider observation/reference
time if known, not necessarily the fiscal date of each constituent
fundamental field. Never manufacture as_of from fetched_at when a
provider does not report it. is_fetch_fresh checks retrieval age only:
it does not establish that the market is open or an observation is live.

Missing values are None, never silently zero. Numeric fields accept
native finite int/float (integer fields only int); strings, booleans,
NaN and infinities are rejected. Provider-specific parsing, unit
conversion, currency handling, fallback policy and identity/classification
mapping belong in the provider adapter phase. Prices use floats for
analytics, not Decimal settlement/accounting. A price may be zero, but
no derived division is performed with a missing/zero denominator.

Percentage fields ending in _pct use percentage points (5 means 5%).
Debt/equity and relative volume are ratios (1 == 100%), P/E and PEG
are dimensionless multiples. Dividend yield, ROE, margin, growth and
debt/equity unit normalization is the future provider adapter's job.

Quote helpers:
- day_change_pct(): signed change from previous close.
- pct_below_52_week_high(): positive below high, negative above high.
- intraday_range_pct(): (high-low)/open * 100.
- relative_volume(): volume / average_volume.

RSI, historical swing, direction flips, and yo-yo classification from
TP depend on historical data/windows; defer them to a distinct
technical/analytics layer rather than duplicating those calculations.

## Redis storage

RedisMarketDataRepository(client) uses the same injected client pattern
as the Security Master. No import opens a connection or imports Redis.

    ts:ticker:AAPL                       permanent master JSON (unchanged)
    ts:market:quote:AAPL                 Redis HASH
    ts:market:fundamentals:AAPL          Redis HASH
    mrkt:AAPL                           legacy TP (untouched)

Separate hashes allow independent refresh and expiry. All fields in
schema version 1 are written, including empty string for None, and
timestamps are ISO UTC strings. Existing stored data from other schemas,
malformed hashes or mismatching identity is rejected instead of silently
fixed. Decoding supports bytes and text Redis clients. Numeric values
are stored as text and recovered as native numbers, including large ints.

save_quote and save_fundamentals use HSET + EXPIRE in a transaction for
each component. Earlier fetched_at snapshots or conflicting equal-time
records are rejected. Identical retries do not extend retention. Missing
fields in a newer snapshot replace earlier fields, not merge silently;
treat source results as component-level snapshots. A quote refresh does
not affect fundamentals, or vice versa.

Default retention: quote 3 days, fundamentals 14 days. These are
configurable positive TTLs, NOT refresh schedules or guarantees of
freshness. No automatic background refresh; no deletion or flush.
Cache retention does not guarantee record availability after eviction.
The master ticker's no-TTL record is separate. A distinct Redis server
for the master protects against legacy FLUSHALL. Reuse a connection when
appropriate; separate config/client may be used for master vs market.

Concurrency: assume one writer per symbol/component. The timestamp
check is not an atomic CAS; two concurrent writers can race. HSET and
EXPIRE are executed in a Redis transaction (Redis does not roll back
individual command errors). The two component reads are not a single
consistent snapshot. This is a latest-value cache, not historical storage.
Fetched-at ordering does not guarantee newer provider observation times;
a provider adapter must manage delayed, fallback or out-of-order quotes.

## Offline examples

    python -m ts.market.market_data
    python -m ts.market.redis_market_data_repository

Both examples use synthetic values and do not connect to Redis. The
second demonstrates how a hash encodes/decodes; no writes occur.

## Optional live integration from your application

Run this as an explicitly chosen local test AFTER choosing the intended
cache Redis server. Port 6379 is illustrative (existing local cache).
This creates two short-lived SYNTHETIC market hashes under TS-DEMO only.
It does not register a master ticker or claim that these are real prices.
If TS-DEMO is already in use, substitute an unused test symbol.

    from datetime import datetime, timezone
    from ts.core.ticker import Ticker
    from ts.infrastructure.redis_connection import RedisConfig, RedisConnection
    from ts.market.market_data import QuoteData, FundamentalsData
    from ts.market.redis_market_data_repository import RedisMarketDataRepository

    ticker = Ticker("TS-DEMO")
    now = datetime.now(timezone.utc)
    config = RedisConfig(host="localhost", port=6379)
    connection = RedisConnection(config)
    client = connection.connect()

    try:
        repository = RedisMarketDataRepository(
            client, quote_ttl_seconds=600, fundamentals_ttl_seconds=600
        )
        quote = QuoteData(ticker.symbol, "synthetic-demo", now,
                          price=90.0, previous_close=100.0)
        fundamentals = FundamentalsData(ticker.symbol, "synthetic-demo", now,
                                        trailing_pe=15.0)

        saved_quote = repository.save_quote(quote)
        saved_fundamentals = repository.save_fundamentals(fundamentals)
        market = repository.get(ticker)
        print(market.price)
        print(market.fundamentals.trailing_pe)
    finally:
        client.close()

Inspect from Ubuntu with matching host/port/db before expiry:

    redis-cli HGETALL ts:market:quote:TS-DEMO
    redis-cli HGETALL ts:market:fundamentals:TS-DEMO
    redis-cli TTL ts:market:quote:TS-DEMO

## Tests

    python -m unittest discover -s tests -p "test_ts_market_data_1b2.py" -v
    python -m unittest discover -s tests -p "test_*.py" -q

All 250 regression tests passed on Python 3.10 (235 previous + 15 new).

15 new offline tests cover typed data, missing and zero values, UTC
and freshness, calculations, invalid values, composition, hash round
trip, integer accuracy, namespace independence, expiry contracts
through a test double, conflicts, invalid stored records and offline
imports/demos. No actual connection to Redis, market data service,
or brokerage application was made during development.

Next: TS1B.3 - MarketData provider abstraction and refresh orchestration.
TS1B.4 - Yahoo Finance provider implementation.
