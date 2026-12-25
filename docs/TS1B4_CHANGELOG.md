# TS1B.4 - Yahoo Finance and Reference Provider

Requires TS1A through TS1B.3. Additive only; existing TS, TP, base_lib,
common_include, files and Redis namespaces are unchanged.

## Apply

Copy files into home_repo while preserving their relative paths:

- ts/reference/ticker_reference_provider.py
- ts/market/yahoo_finance_provider.py
- tests/test_ts_yahoo_provider_1b4.py
- TS1B4_CHANGELOG.md (copy into docs/)

The existing yfinance package used by TP is required for live retrieval.
Check the active project virtual environment with:

    python -m pip show yfinance

The development machine had yfinance 1.0 installed. The adapter uses
the public yfinance.Ticker(symbol).get_info() interface and recognized
yfinance exceptions. Offline tests mock the public API and do not test
the installed library against a live Yahoo server. Older package
versions or future Yahoo payload changes may require adaptation.
No install or dependency upgrade was performed.

API reference:
https://ranaroussi.github.io/yfinance/reference/api/yfinance.Ticker.get_info.html

## Architecture

    TickerRegistry / Security Master
                  |
           MarketDataService
             /          \
     YahooFinanceProvider   RedisMarketDataRepository
              |
      yfinance.Ticker.get_info()

YahooFinanceProvider satisfies the existing MarketDataProvider ABC.
It additionally satisfies TickerReferenceProvider (structural Protocol)
for later ticker-universe synchronization. It never writes Redis itself.

    fetch_reference(Ticker("AAPL")) -> TickerReference or None
    fetch_quote(known_ticker) -> QuoteData or None
    fetch_fundamentals(known_ticker) -> FundamentalsData or None

TickerReference carries a resolved Ticker, the provider source and UTC
verified_at. It is an explicitly retrieved classification, not a
promise of exchange-level verification. A recognized Yahoo quoteType
becomes the corresponding SecurityType: EQUITY -> STOCK, ETF -> ETF,
MUTUALFUND -> MUTUAL_FUND, OPTION -> OPTION, INDEX -> INDEX, and known
unsupported categories CURRENCY/CRYPTOCURRENCY/FUTURE -> OTHER.
Unrecognized/missing quoteType returns no reference, and the master
remains UNKNOWN. No security type is inferred from its symbol.

The ticker itself remains immutable; lookup does not change the master.
For an already known security a conflicting reported classification or
currency is rejected, not silently corrected. Reference metadata from
Yahoo can be incomplete; merge reviewed fields when updating an existing
master. Reference lookup supports unknown tickers, while quote fetching
supports STOCK/ETF and fundamental fetching supports STOCK only.
Mutual fund, options, index and other quote support are later phases.
TickerPolicy remains the separate eligibility check.

## Field normalization

The adapter requires a matching symbol in the returned info response.
Use symbol_aliases={"BRK.B": "BRK-B"} only when the explicit provider
alias is known to be correct. The model/Redis symbol stays BRK.B; no
automatic punctuation rewrites. Missing/invalid/nonfinite numeric fields
become None; valid zero is retained. Integer fields preserve exact
integers without float conversion; fractional and extremely large
count values are omitted. Currency stays the provider's trading
currency (GBp pence is represented as GBX to distinguish it from GBP);
there is no FX or subunit conversion.

Quote:
- regularMarketPrice is preferred to currentPrice.
- currentPrice is an alternative only if regularMarketPrice is unavailable;
  its session/timestamp is not assumed. Its as_of remains None.
- No previous-close, bid or ask fallback. If neither last-price field
  is usable, return None so the service preserves existing cached data.
- regularMarketTime is converted from Unix seconds to UTC associated
  with regularMarketPrice only; missing/invalid time stays None, and a
  future reported observation is rejected. Delayed/closed-market
  observations are preserved, never relabeled as real-time.
- regular-market OHLC, previous close and volume are preferred; generic
  corresponding fields can fill missing values. Inverted ranges omitted.
- high/low 52 week, averages, bid/ask and currency use corresponding
  info fields. A single snapshot may hold fields from different periods.

Fundamentals:
- trailingPE, forwardPE, pegRatio, trailingPegRatio, beta, marketCap,
  bookValue, sector and industry mapped directly.
- returnOnEquity, profitMargins, operatingMargins, revenueGrowth and
  earningsGrowth are assumed fractional in Yahoo info (0.15 -> 15%).
- debtToEquity is assumed percentage points (75.5 -> ratio 0.755).
- dividend_yield_pct explicitly represents trailing annual dividend
  yield: trailingAnnualDividendYield * 100. Do not assume the unit of
  dividendYield, whose behavior has varied; if trailingAnnualDividendYield
  is absent, leave the TS field None instead of mixing forward vs trailing.
- as_of is None for fundamentals because valuation, growth and other
  fields may describe different periods.
- These field/unit mappings are based on the TP examples plus the
  adapter's explicit conventions, not a guaranteed Yahoo field schema.
  Verify against actual source data in the live test.

## Rate limits and failure handling

yfinance is imported lazily at the production I/O boundary. The adapter
converts recognized rate limits to YahooRateLimitError, transport and
known library failures to MarketDataProviderError, with safe diagnostic
messages. Missing ticker responses are not proof of delisting. Missing
identity returns no data. Unexpected programming errors propagate.

When an explicit rate limit is seen, the provider instance blocks
additional requests for 60 seconds by default (configurable via
rate_limit_cooldown_seconds). No automatic sleep/retry.
Reuse the same provider instance for the cooldown to be effective.
This is a single-instance sequential safeguard, not a global or
thread-safe quota controller. yfinance may itself perform multiple HTTP
requests or suppress some failures; live data may be unavailable.

Each component method independently requests info when invoked. If both
quote and fundamentals require refresh, the first call may fetch info
twice, or three times if reference resolution is also done. Do not
assume one HTTP request per method. Coalescing quote/fundamental data
from one info response, batch refresh, scheduling and backoff policies
are future universe-refresh improvements. We intentionally do not reuse
a raw cached payload and label it as newly fetched.

## Offline examples

    python -m ts.reference.ticker_reference_provider
    python -m ts.market.yahoo_finance_provider

No live requests. The Yahoo adapter is demonstrated with injected
synthetic info. Do not use that injected loader in production.

## Live test (explicitly opt in on your own machine)

    python -m ts.market.yahoo_finance_provider --live AAPL

This requests Yahoo reference and quote information for the specified
ticker; output includes observation/retrieval timestamps and currency.
It does not read or write Redis. For a stock's fundamentals as well:

    python -m ts.market.yahoo_finance_provider --live AAPL --fundamentals

For an explicit provider alias:

    python -m ts.market.yahoo_finance_provider --live BRK.B --yahoo-symbol BRK-B

With an UNKNOWN ticker the live example resolves classification first.
Do not run the whole ticker universe in this demonstration; wait if
limited. Live data may be delayed or unavailable depending on Yahoo.

## Connect to the existing application and Redis

The following example explicitly registers only one ticker in the
chosen master and obtains market snapshots using the existing service.
Use your own configured instance(s); the ports below are illustrative,
not automatically configured. Redis Security Master should be a
dedicated durable instance (e.g. 6380) separate from the market cache
(e.g. 6379). Close each client as shown. Never use the temporary cache
as a permanent master if legacy TP can FLUSHALL.

    from ts.core.ticker import SecurityType
    from ts.infrastructure.redis_connection import RedisConfig, RedisConnection
    from ts.reference.redis_ticker_repository import RedisTickerRepository
    from ts.market.redis_market_data_repository import RedisMarketDataRepository
    from ts.market.yahoo_finance_provider import YahooFinanceProvider
    from ts.market.market_data_service import MarketDataService

    master_connection = RedisConnection(RedisConfig("localhost", 6380))
    cache_connection = RedisConnection(RedisConfig("localhost", 6379))
    provider = YahooFinanceProvider()
    master_client = master_connection.connect()
    try:
        cache_client = cache_connection.connect()
        try:
            master = RedisTickerRepository(master_client)
            cache = RedisMarketDataRepository(cache_client)
            ticker = master.get_or_create("AAPL")

            if ticker.security_type is SecurityType.UNKNOWN:
                reference = provider.fetch_reference(ticker)
                if reference is not None:
                    # Review classification/metadata before using replace=True.
                    record = master.save(
                        reference.ticker, replace=True,
                        source=reference.source, verified_at=reference.verified_at,
                    )
                    ticker = record.ticker

            service = MarketDataService(provider, cache)
            result = service.get_market_data(ticker)
            print(result.quote_result.status.value, result.market_data.price)
            print(result.fundamentals_result.status.value)
        finally:
            cache_client.close()
    finally:
        master_client.close()

The sample intentionally only classifies UNKNOWN tickers, and assumes
the UNKNOWN record has no existing curated descriptive metadata. Do
not blindly replace curated metadata. The universe synchronization
phase will handle review/merge rules and preserve master identities
when a file membership changes. UNKNOWN remains ineligible for actual
market retrieval if a classification could not be resolved.

## Tests

    python -m unittest discover -s tests -p "test_ts_yahoo_provider_1b4.py" -v
    python -m unittest discover -s tests -p "test_ts_*.py" -q

All 111 TS-specific tests passed on Python 3.10, including all 22 new tests.

22 new offline tests exercise API mock, mapping, reference lookup,
transmission of explicit alias only, missing/zero data, time, units,
identity/currency mismatch, cooldown, transport sanitization,
service/cache integration and offline demonstrations.

No live Yahoo or Redis connection was made during implementation.
The prior combined whole-repository regression result could not be
collected due to a security review over possible external telemetry.
Only the TS-specific offline tests are being run in this phase.

Next: TS1B.5 - configurable TickerFileLoader and TickerUniverse
(existing sp_500.xlsx, nasd_100.xlsx, ticker.csv, MySymbols.xlsx).
