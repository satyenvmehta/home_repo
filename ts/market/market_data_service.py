"""Cache-first market data orchestration, independent of Redis and providers."""

from collections.abc import Iterable
from contextlib import nullcontext
from typing import Protocol
from base_lib.common import std as S
from ts.core.ticker import SecurityType, Ticker
from ts.core.ticker_policy import TickerPolicy
from ts.market.market_data import FundamentalsData, MarketData, QuoteData
from ts.market.market_data_provider import (
    MarketDataProvider, MarketDataProviderError, ProviderContractError, SharedResponseProvider,
)


class MarketDataCache(Protocol):
    """Structural interface fulfilled by RedisMarketDataRepository."""

    def get_quote(self, ticker: Ticker) -> S.Optional[QuoteData]: ...
    def get_fundamentals(self, ticker: Ticker) -> S.Optional[FundamentalsData]: ...
    def save_quote(self, quote: QuoteData) -> QuoteData: ...
    def save_fundamentals(self, fundamentals: FundamentalsData) -> FundamentalsData: ...


def utc_now() -> S.datetime:
    result = S.datetime.now(S.timezone.utc)
    return result


class RefreshStatus(S.Enum):
    CACHE_HIT = "cache_hit"
    REFRESHED = "refreshed"
    NOT_REQUESTED = "not_requested"
    INELIGIBLE = "ineligible"
    UNSUPPORTED = "unsupported"
    NO_DATA = "no_data"
    PROVIDER_ERROR = "provider_error"
    CACHE_FALLBACK = "cache_fallback"
    OLDER_OBSERVATION = "older_observation"


@S.dataclass(frozen=True)
class RefreshPolicy:
    """Retrieval-age thresholds, separate from Redis retention TTLs."""

    quote_max_age: S.timedelta = S.timedelta(minutes=5)
    fundamentals_max_age: S.timedelta = S.timedelta(days=7)
    allow_cache_fallback: bool = False

    def __post_init__(self):
        for age in (self.quote_max_age, self.fundamentals_max_age):
            if not isinstance(age, S.timedelta) or age <= S.timedelta(0):
                raise ValueError("Refresh ages must be positive timedeltas")
        if type(self.allow_cache_fallback) is not bool:
            raise TypeError("allow_cache_fallback must be a boolean")
        return


@S.dataclass(frozen=True)
class ComponentResult:
    """Explicit outcome for one independently refreshed component."""

    status: RefreshStatus
    detail: S.Optional[str] = None
    fallback_reason: S.Optional[RefreshStatus] = S.field(default=None, kw_only=True)


@S.dataclass(frozen=True)
class MarketDataResult:
    """MarketData plus explicit quote/fundamentals outcomes."""

    market_data: MarketData
    quote_result: ComponentResult
    fundamentals_result: ComponentResult


@S.dataclass(frozen=True)
class MarketDataBatchResult:
    """Attempted ticker results and the ordered unprocessed remainder."""

    results: tuple[MarketDataResult, ...]
    remaining_tickers: tuple[Ticker, ...]
    stopped_on_provider_error: bool = False

    def market_data(self) -> list[MarketData]:
        """Return snapshots; inspect results for component status/freshness."""
        records = [item.market_data for item in self.results]
        return records


@S.dataclass
class MarketDataService:
    """Orchestrate eligibility, cache lookup, provider call and cache write.

    No scheduler, retries or threading. A call decides if a refresh is due.
    Cached fallback is opt-in, explicitly labeled, and limited to the
    same provider; expected provider failures do not erase the cache.
    """

    provider: MarketDataProvider
    repository: MarketDataCache
    ticker_policy: TickerPolicy = S.field(default_factory=TickerPolicy)
    refresh_policy: RefreshPolicy = S.field(default_factory=RefreshPolicy)
    clock: S.Callable[[], S.datetime] = utc_now

    def _now(self) -> S.datetime:
        value = self.clock()
        if not isinstance(value, S.datetime) or value.utcoffset() is None:
            raise ValueError("Service clock must return a timezone-aware datetime")
        result = value.astimezone(S.timezone.utc)
        return result

    def _fallback(self, cached, provider_name: str, status: RefreshStatus, detail: str):
        """Never silently substitute a stale or another provider's snapshot."""
        if (self.refresh_policy.allow_cache_fallback and cached is not None
                and cached.source == provider_name and cached.fetched_at <= self._now()):
            result = (cached, ComponentResult(RefreshStatus.CACHE_FALLBACK,
                                              f"{status.value}: {detail}", fallback_reason=status))
        else:
            result = (None, ComponentResult(status, detail))
        return result

    def _resolve(self, ticker: Ticker, *, requested: bool, force: bool,
                 model, supported, read, fetch, save, max_age: S.timedelta):
        # Do not query a cache or provider for unrequested/ineligible components.
        if not requested:
            return None, ComponentResult(RefreshStatus.NOT_REQUESTED)
        if not self.ticker_policy.can_fetch_market_data(ticker):
            return None, ComponentResult(RefreshStatus.INELIGIBLE)
        if not supported(ticker):
            return None, ComponentResult(RefreshStatus.UNSUPPORTED)

        provider_name = self.provider.name
        if not isinstance(provider_name, str) or not provider_name or provider_name.strip() != provider_name:
            raise ProviderContractError("Provider name must be non-empty canonical text")

        cached = read(ticker)
        if cached is not None:
            if not isinstance(cached, model) or cached.symbol != ticker.symbol:
                raise ValueError("Cache returned a mismatched component")
            if (not force and cached.source == provider_name
                    and cached.is_fetch_fresh(max_age, now=self._now())):
                return cached, ComponentResult(RefreshStatus.CACHE_HIT)

        # Only documented provider failures are handled as recoverable.
        # Cache failures and programming errors remain visible to callers.
        try:
            snapshot = fetch(ticker)
        except MarketDataProviderError as exc:
            result = self._fallback(cached, provider_name, RefreshStatus.PROVIDER_ERROR, str(exc))
            return result
        if snapshot is None:
            result = self._fallback(cached, provider_name, RefreshStatus.NO_DATA,
                                    "Provider returned no usable data")
            return result

        if not isinstance(snapshot, model):
            raise ProviderContractError(f"Expected {model.__name__}")
        if snapshot.symbol != ticker.symbol or snapshot.source != provider_name:
            raise ProviderContractError("Provider returned a mismatched symbol or source")
        if not snapshot.is_fetch_fresh(max_age, now=self._now()):
            raise ProviderContractError("Provider returned an old or future retrieval timestamp")

        # A newly fetched payload may still contain an older observed quote.
        # Compare reported observations only within the same provider.
        if (cached is not None and cached.source == provider_name
                and cached.as_of is not None and snapshot.as_of is not None
                and snapshot.as_of < cached.as_of):
            result = self._fallback(cached, provider_name, RefreshStatus.OLDER_OBSERVATION,
                                    "Provider observation precedes cached observation")
            return result

        saved = save(snapshot)
        result = (saved, ComponentResult(RefreshStatus.REFRESHED))
        return result

    def get_market_data(self, ticker: Ticker, *, include_quote: bool = True,
                        include_fundamentals: bool = True, force: bool = False) -> MarketDataResult:
        """Return requested components and their outcomes; do not hide stale data."""
        if not isinstance(ticker, Ticker):
            raise TypeError("ticker must be a Ticker")
        if any(type(flag) is not bool for flag in (include_quote, include_fundamentals, force)):
            raise TypeError("Refresh flags must be booleans")

        # Only providers explicitly supporting shared responses receive this
        # scope. Other adapters retain their existing fetch contract.
        scope = nullcontext()
        if isinstance(self.provider, SharedResponseProvider):
            ages = []
            if include_quote:
                ages.append(self.refresh_policy.quote_max_age)
            if include_fundamentals:
                ages.append(self.refresh_policy.fundamentals_max_age)
            if ages and self.ticker_policy.can_fetch_market_data(ticker):
                scope = self.provider.response_scope(ticker, max_age=min(ages), force=force)

        with scope:
            quote, quote_result = self._resolve(
                ticker, requested=include_quote, force=force, model=QuoteData,
                supported=self.provider.supports_quote,
                read=self.repository.get_quote, fetch=self.provider.fetch_quote,
                save=self.repository.save_quote, max_age=self.refresh_policy.quote_max_age)
            fundamentals, fundamentals_result = self._resolve(
                ticker, requested=include_fundamentals, force=force, model=FundamentalsData,
                supported=self.provider.supports_fundamentals,
                read=self.repository.get_fundamentals, fetch=self.provider.fetch_fundamentals,
                save=self.repository.save_fundamentals, max_age=self.refresh_policy.fundamentals_max_age)
        market_data = MarketData(ticker, quote, fundamentals)
        result = MarketDataResult(market_data, quote_result, fundamentals_result)
        return result


    def get_many(self, tickers: Iterable[Ticker], *, limit: int = 25,
                 include_quote: bool = True, include_fundamentals: bool = False,
                 force: bool = False) -> MarketDataBatchResult:
        """Refresh at most limit distinct tickers in caller-supplied order.

        Cache hits count toward the limit. Stop after a ticker reports an
        external provider failure; return the unprocessed remainder so the
        caller can resume explicitly. No retries or background work.
        """
        if type(limit) is not int or limit <= 0:
            raise ValueError("limit must be a positive integer")
        if any(type(flag) is not bool for flag in (include_quote, include_fundamentals, force)):
            raise TypeError("Refresh flags must be booleans")
        if not include_quote and not include_fundamentals:
            raise ValueError("Request at least one market data component")

        # Validate and deduplicate before any cache/provider operation.
        unique = {}
        for ticker in tickers:
            if not isinstance(ticker, Ticker):
                raise TypeError("tickers must contain Ticker objects")
            previous = unique.get(ticker.symbol)
            if previous is not None and previous.metadata() != ticker.metadata():
                raise ValueError(f"Conflicting ticker metadata: {ticker.symbol}")
            unique.setdefault(ticker.symbol, ticker)

        ordered = list(unique.values())
        results = []
        stopped = False
        for ticker in ordered[:limit]:
            item = self.get_market_data(
                ticker, include_quote=include_quote,
                include_fundamentals=include_fundamentals, force=force,
            )
            results.append(item)
            components = (item.quote_result, item.fundamentals_result)
            if any(component.status is RefreshStatus.PROVIDER_ERROR
                   or component.fallback_reason is RefreshStatus.PROVIDER_ERROR
                   for component in components):
                stopped = True
                break

        remaining = tuple(ordered[len(results):])
        result = MarketDataBatchResult(tuple(results), remaining, stopped)
        return result


def main():
    """Offline demonstration using an intentionally local in-memory cache."""
    from ts.market.market_data_provider import DemoMarketDataProvider

    class DemoCache:
        def __init__(self):
            self.quotes = {}
            self.fundamentals = {}
            return

        def get_quote(self, ticker):
            result = self.quotes.get(ticker.symbol)
            return result

        def get_fundamentals(self, ticker):
            result = self.fundamentals.get(ticker.symbol)
            return result

        def save_quote(self, quote):
            self.quotes[quote.symbol] = quote
            return quote

        def save_fundamentals(self, fundamentals):
            self.fundamentals[fundamentals.symbol] = fundamentals
            return fundamentals

    ticker = Ticker("TS-DEMO", SecurityType.STOCK)
    provider = DemoMarketDataProvider()
    repository = DemoCache()
    service = MarketDataService(provider, repository)
    first = service.get_market_data(ticker)
    second = service.get_market_data(ticker)
    batch = service.get_many([ticker, ticker], limit=1)
    print("Batch attempted:", len(batch.results))
    print("Batch quote:", batch.results[0].quote_result.status.value)
    print("Batch remaining:", len(batch.remaining_tickers))
    print("Synthetic price:", first.market_data.price)
    print("First quote:", first.quote_result.status.value)
    print("Second quote:", second.quote_result.status.value)
    print("First fundamentals:", first.fundamentals_result.status.value)
    print("Second fundamentals:", second.fundamentals_result.status.value)
    return


if __name__ == "__main__":
    main()
