# TS1B.3 - Market Data Provider and Refresh Service

Requires TS1A through TS1B.2. This is an additive phase. No existing
source files or tests change, including base_lib, tp, common_include
and the existing TS Security Master and cache repository.

## Apply

Copy these files into home_repo, preserving the relative paths:

- ts/market/market_data_provider.py
- ts/market/market_data_service.py
- tests/test_ts_market_provider_1b3.py
- TS1B3_CHANGELOG.md (copy into docs/)

## Architecture

    Application / Strategy
             |
      MarketDataService
      /        |        \
    Policy   Provider   Cache
              |          |
       Future Yahoo    RedisMarketDataRepository
       Finance adapter (TS1B.2)

The provider is an abstract class, not a Redis updater. It knows how
to fetch and normalize one provider's data. MarketDataService decides
when to fetch, manages cache reads/writes, and returns MarketData
plus component-level outcomes. This design lets us replace a provider
without changing the service, market model or trading strategies.

MarketDataCache is a small structural interface (typing.Protocol).
The existing RedisMarketDataRepository fulfills it without inheritance
or modifications. An in-memory implementation can also fulfill it.

## Provider contract

A concrete MarketDataProvider implements:

    name
    supports_quote(ticker)
    supports_fundamentals(ticker)
    fetch_quote(ticker)
    fetch_fundamentals(ticker)

The support methods are cheap capability checks, not network requests.
TickerPolicy is separately responsible for application eligibility.
Default TickerPolicy allows quote/fundamental retrieval for STOCK/ETF;
a provider can declare that ETF fundamentals are unsupported. UNKNOWN
is not silently assumed to be STOCK, nor are excluded tickers fetched.

The adapter maps provider symbols, units, timestamps, quote semantics
and missing values to QuoteData/FundamentalsData. In particular, _pct
fields use percentage points and debt_to_equity uses a ratio as
documented in TS1B.2. Return None for no usable data, and raise
MarketDataProviderError with a safe diagnostic for expected external
failures (rate limits, timeouts, etc.). Do not include credentials
or confidential provider responses in error messages. Unexpected
programming errors should propagate.

The service checks returned type, ticker symbol, source identifier and
retrieval timestamp. Source must match provider.name. Fetched_at
must be a real time of retrieval and not stale/future relative to
the configured maximum age and service clock. ProviderContractError
indicates an invalid adapter contract and propagates rather than being
silently converted into no data. as_of is observation/reference time
if reported: the service rejects a regressing known as_of from the
same provider, but cannot establish market freshness when as_of is
absent, or when a provider returns delayed data. Source observations
across different providers are not compared.

## Refresh policy

Default values are:
- quote_max_age = 5 minutes
- fundamentals_max_age = 7 days
- allow_cache_fallback = False

These are configurable and measure age since retrieval, not age of
the underlying price observation or fiscal-period data. They are NOT
the separate 3-day/14-day Redis retention TTLs from TS1B.2. The service
is demand-driven. It does not run an automatic scheduler, market-hours
calendar, rate limiter, retries, backoff, batch fetch or background
loop. Choose appropriate policies for future refresh scheduling.

The same symbol's cached result is used only if its source matches
the currently configured provider, it is retrieval-fresh, and force
is false. A switch of provider causes a refresh; the cache remains
one latest record per component, not a separate history per provider.

include_quote/include_fundamentals select independent components.
When not requested, ineligible or unsupported, no read or fetch of
that component happens and it is absent from the returned MarketData.
force=True bypasses the freshness check, not the safety/eligibility
checks. If a provider returns a valid snapshot, REFRESHED represents a
successful provider result and cache save (possibly idempotent in the
repository). A repeated identical timestamp may not extend retention.

## Outcome handling

Use result.market_data, result.quote_result and result.fundamentals_result.

    CACHE_HIT           fresh retrieval-time cache, same provider
    REFRESHED           successful provider response and save
    NOT_REQUESTED       component intentionally skipped
    INELIGIBLE          TickerPolicy denied retrieval
    UNSUPPORTED         provider capability denied retrieval
    NO_DATA             provider returned no usable data
    PROVIDER_ERROR      expected external failure
    OLDER_OBSERVATION   same-provider observation regressed
    CACHE_FALLBACK      explicitly opted-in previous cache on failure

Expected failures on one component do not prevent the other component
from refreshing. Failed/no-data/older observations never erase cache.
By default those outcomes return None for that component. If
allow_cache_fallback=True, an existing same-provider, non-future
retrieval-time cache snapshot may be returned with CACHE_FALLBACK
and the original reason in detail. This may be stale and must not
be treated as a fresh quote. Another provider's result is never used
as a fallback. Programming errors, invalid stored data and Redis
connectivity/write errors propagate. The two component writes are
independent; the single-writer assumptions of the TS1B.2 repository
still apply.

## Offline demonstrations

    python -m ts.market.market_data_provider
    python -m ts.market.market_data_service

Both demos use ONLY explicitly synthetic TS-DEMO data. The synthetic
provider refuses other symbols and does not support ETF fundamentals.
The service demo uses a local in-memory cache. No Redis server,
Yahoo Finance package, network access or brokerage data needed.

Expected output includes:

    Synthetic price: 90.0
    First quote: refreshed
    Second quote: cache_hit
    First fundamentals: refreshed
    Second fundamentals: cache_hit

## Optional live Redis cache integration

The actual provider is not implemented yet; this example tests the service
with the existing Redis repository and SYNTHETIC TS-DEMO values only.
Use a test instance/database and confirm TS-DEMO is not a real ticker
in your universe. The port below is illustrative; use your chosen cache
Redis server. This example writes only TS-DEMO market hashes for ten
minutes, not security master records. It does not retrieve actual quotes.

    from ts.core.ticker import SecurityType, Ticker
    from ts.infrastructure.redis_connection import RedisConfig, RedisConnection
    from ts.market.market_data_provider import DemoMarketDataProvider
    from ts.market.market_data_service import MarketDataService
    from ts.market.redis_market_data_repository import RedisMarketDataRepository

    ticker = Ticker("TS-DEMO", SecurityType.STOCK)
    connection = RedisConnection(RedisConfig(host="localhost", port=6379))
    client = connection.connect()
    try:
        repository = RedisMarketDataRepository(
            client, quote_ttl_seconds=600, fundamentals_ttl_seconds=600
        )
        provider = DemoMarketDataProvider()
        service = MarketDataService(provider, repository)
        first = service.get_market_data(ticker, force=True)
        second = service.get_market_data(ticker)
        print(first.quote_result.status.value)
        print(second.quote_result.status.value)
    finally:
        client.close()

Inspect if desired: redis-cli HGETALL ts:market:quote:TS-DEMO.
Do not configure DemoMarketDataProvider in production.

## Tests

    python -m unittest discover -s tests -p "test_ts_market_provider_1b3.py" -v
    python -m unittest discover -s tests -p "test_*.py" -q

All 19 new offline tests passed. The preceding phase had 250 passing tests.
The 269-test combined regression outcome could not be collected because
the environment security review blocked the result over a potential
external telemetry connection. Combined regression remains to be verified
in a network-isolated environment.

19 new offline tests cover ABC enforcement, demo restrictions,
refresh policies, component selection, independent refresh, cache hit,
forced update, eligibility and exclusions, provider capabilities,
provider failures, fallback, older observation protection, source
switch, response contract, error propagation and offline imports.
The service integrates with RedisMarketDataRepository through the
existing in-memory Redis test double. No actual Redis or market data
network connection was made during development.

Next: TS1B.4 - YahooFinanceProvider adapter; no service rewrite required.
