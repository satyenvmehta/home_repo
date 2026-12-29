"""Read market snapshots without fetching, refreshing or writing market data."""

from typing import Protocol

from base_lib.common import std as S
from ts.core.ticker import Ticker
from ts.market.market_data import MarketData
from ts.market.market_data_service import utc_now


class MarketDataRepository(Protocol):
    def get(self, ticker: Ticker) -> MarketData: ...


class CacheStatus(S.Enum):
    FRESH = "fresh"
    MISSING = "missing"
    STALE = "stale"
    FUTURE = "future"
    SOURCE_MISMATCH = "source_mismatch"
    OBSERVATION_UNKNOWN = "observation_unknown"
    OBSERVATION_STALE = "observation_stale"


@S.dataclass(frozen=True)
class MarketReadPolicy:
    """Retrieval freshness; optionally require an observation timestamp too."""

    quote_max_age: S.timedelta = S.timedelta(minutes=5)
    fundamentals_max_age: S.timedelta = S.timedelta(days=7)
    quote_observation_max_age: S.Optional[S.timedelta] = None
    expected_source: S.Optional[str] = None

    def __post_init__(self):
        for age in (self.quote_max_age, self.fundamentals_max_age):
            if not isinstance(age, S.timedelta) or age <= S.timedelta(0):
                raise ValueError("Cache ages must be positive timedeltas")
        age = self.quote_observation_max_age
        if age is not None and (not isinstance(age, S.timedelta) or age <= S.timedelta(0)):
            raise ValueError("Quote observation age must be a positive timedelta or None")
        if self.expected_source is not None and (
                not isinstance(self.expected_source, str)
                or not self.expected_source.strip()
                or self.expected_source != self.expected_source.strip()):
            raise ValueError("expected_source must be canonical non-empty text or None")
        return


@S.dataclass(frozen=True)
class MarketDataReadResult:
    """Keep rejected snapshots for inspection; expose only usable components."""

    cached: MarketData
    quote_status: CacheStatus
    fundamentals_status: CacheStatus

    @property
    def market_data(self) -> MarketData:
        quote = self.cached.quote if self.quote_status is CacheStatus.FRESH else None
        fundamentals = self.cached.fundamentals if self.fundamentals_status is CacheStatus.FRESH else None
        result = MarketData(self.cached.ticker, quote, fundamentals)
        return result


@S.dataclass
class MarketDataReader:
    """Read supplied master tickers from the cache using one time per batch."""

    repository: MarketDataRepository
    policy: MarketReadPolicy = S.field(default_factory=MarketReadPolicy)
    clock: S.Callable[[], S.datetime] = utc_now

    def _now(self) -> S.datetime:
        now = self.clock()
        if not isinstance(now, S.datetime) or now.utcoffset() is None:
            raise ValueError("Reader clock must return a timezone-aware datetime")
        result = now.astimezone(S.timezone.utc)
        return result

    def _status(self, snapshot, max_age: S.timedelta, now: S.datetime,
                observation_age: S.Optional[S.timedelta] = None) -> CacheStatus:
        if snapshot is None:
            result = CacheStatus.MISSING
        elif snapshot.fetched_at > now:
            result = CacheStatus.FUTURE
        elif self.policy.expected_source is not None and snapshot.source != self.policy.expected_source:
            result = CacheStatus.SOURCE_MISMATCH
        elif not snapshot.is_fetch_fresh(max_age, now=now):
            result = CacheStatus.STALE
        elif observation_age is not None and snapshot.as_of is None:
            result = CacheStatus.OBSERVATION_UNKNOWN
        elif observation_age is not None and now - snapshot.as_of > observation_age:
            result = CacheStatus.OBSERVATION_STALE
        else:
            result = CacheStatus.FRESH
        return result

    def _read(self, ticker: Ticker, now: S.datetime) -> MarketDataReadResult:
        cached = self.repository.get(ticker)
        if not isinstance(cached, MarketData) or cached.symbol != ticker.symbol:
            raise ValueError("Cache returned incorrect market data")
        if cached.ticker.metadata() != ticker.metadata():
            raise ValueError("Cache returned conflicting ticker metadata")
        # Use the supplied master identity even if the repository returned a copy.
        cached = MarketData(ticker, cached.quote, cached.fundamentals)
        quote_status = self._status(cached.quote, self.policy.quote_max_age, now,
                                    self.policy.quote_observation_max_age)
        fundamentals_status = self._status(cached.fundamentals, self.policy.fundamentals_max_age, now)
        result = MarketDataReadResult(cached, quote_status, fundamentals_status)
        return result

    def get(self, ticker: Ticker) -> MarketDataReadResult:
        if not isinstance(ticker, Ticker):
            raise TypeError("ticker must be a Ticker")
        result = self._read(ticker, self._now())
        return result

    def get_many(self, tickers: S.Iterable[Ticker]) -> list[MarketDataReadResult]:
        """Validate/deduplicate before Redis reads; keep caller's priority order."""
        unique = {}
        for ticker in tickers:
            if not isinstance(ticker, Ticker):
                raise TypeError("tickers must contain Ticker objects")
            prior = unique.get(ticker.symbol)
            if prior is not None and prior.metadata() != ticker.metadata():
                raise ValueError(f"Conflicting ticker metadata: {ticker.symbol}")
            unique.setdefault(ticker.symbol, ticker)
        now = self._now()
        results = [self._read(ticker, now) for ticker in unique.values()]
        return results


def main():
    """Offline read-only demo; no Redis connection."""
    from ts.core.ticker import SecurityType
    from ts.market.market_data import QuoteData

    now = S.datetime(2026, 12, 28, 15, tzinfo=S.timezone.utc)
    ticker = Ticker("TS-DEMO", SecurityType.STOCK)
    quote = QuoteData(ticker.symbol, "synthetic", now - S.timedelta(minutes=10), price=42)

    class DemoRepository:
        def get(self, ticker):
            result = MarketData(ticker, quote)
            return result

    reader = MarketDataReader(DemoRepository(), clock=lambda: now)
    result = reader.get(ticker)
    print("Quote:", result.quote_status.value, "raw price:", result.cached.price,
          "usable price:", result.market_data.price)
    return


if __name__ == "__main__":
    main()
