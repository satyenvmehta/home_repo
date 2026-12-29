# TS1C.4 - Reuse Yahoo info responses

Requires TS1C.3A. No Redis schema, TTL, ticker identity, scheduler,
screening or base_lib changes.

## Problem

YahooFinanceProvider fetch_reference, fetch_quote and fetch_fundamentals
all call the same injected info_loader, whose production implementation
uses yfinance.Ticker(symbol).get_info(). Quotes/fundamentals use many
fields from that one response. Repeated calls can waste requests.

## Design

The provider now retains a short-lived, bounded, in-process LRU of
validated info responses, keyed by the explicit Yahoo symbol. By default
a response is reusable for 30 seconds, up to 256 symbols. Constructor
parameters info_reuse_seconds and info_cache_size are keyword-only;
setting info_reuse_seconds=0 disables reuse for direct retrieval/tests.
This is not a substitute for the existing durable Redis cache.

A response is validated against each requested ticker, including the
reported symbol, security classification and currency. A shallow copy of
the mapping protects the numeric/text fields from later mutation.
Missing/invalid responses and provider errors are not cached. The
existing rate-limit cooldown takes precedence even over cached raw
responses. Both wall-clock retrieval age and monotonic age are checked.

The optional SharedResponseProvider capability allows the generic
MarketDataService to constrain response reuse by the stricter requested
component freshness threshold and bypass earlier raw data on force=True.
A new response fetched during a forced call can serve both components.
The other provider adapters continue to use the unchanged fetch contract.

The original fetched_at timestamp is preserved on reuse; no artificial
freshness/wall-clock reset. Reference verified_at likewise retains the
retrieval time. The existing Redis cache hits avoid all provider calls.
When a fresh raw response is used to populate a missing/stale Redis
component, the service reports REFRESHED (Redis was populated); that
does not necessarily mean a new network request occurred.

## Expected request counts

A single provider instance, same symbol and response still within reuse
window and cache capacity:

- Cold quote + fundamentals: previous 2 loader calls, now 1.
- Classification, quote and fundamentals: previous 3, now 1.
- Separate overlapping scheduler batches within reuse window: one
  loader call per shared symbol, not one call per component.
- Fresh Redis components: 0 loader calls.
- Force: bypass prior raw response; both components may share new one.

These are counts of info_loader invocations, not underlying HTTP calls;
yfinance can perform multiple HTTP requests internally. No guarantee of
avoiding rate limits. No reuse across separate commands, processes,
expired responses, or different provider instances. Missing responses
are not negatively cached. The provider remains single-threaded.

## Application interface

    provider = YahooFinanceProvider()
    service = MarketDataService(provider, repository)
    result = service.get_market_data(ticker)

Optional customization:

    provider = YahooFinanceProvider(info_reuse_seconds=15, info_cache_size=128)

The existing application and scheduler commands require no changes.

## Testing

    python -m ts.market.yahoo_finance_provider
    python -m unittest discover -s tests -p "test_ts_yahoo_reuse_1c4.py" -v

Nine new offline tests verify the request counts, original timestamps,
force, strict freshness, bounded eviction, disabled reuse, validation,
cooldown and independent scheduler integration. Existing focused
adapter parsing tests explicitly disable response reuse so independent
mocked response changes remain observable.

Actual Yahoo responses and live Redis were not tested. A lighter quote
endpoint is deferred: this phase retains the current complete info
field mapping and observation-time semantics. No new dependency or
external API contract was introduced.

## Files

- ts/market/market_data_provider.py
- ts/market/market_data_service.py
- ts/market/yahoo_finance_provider.py
- tests/test_ts_yahoo_provider_1b4.py
- tests/test_ts_yahoo_reuse_1c4.py
- TS1C4_CHANGELOG.md (copy to docs/)

All 195 TS regression tests passed, including the nine new tests.
Offline Yahoo demo passed. Base_lib dependency checker: 0 errors, 2 existing warnings.
Full repository suite and live I/O were not tested.
