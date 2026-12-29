"""Provider contract for normalized, provider-independent market snapshots."""

from base_lib.common import std as S
from ts.core.ticker import SecurityType, Ticker
from ts.market.market_data import FundamentalsData, QuoteData


class MarketDataProviderError(RuntimeError):
    """Expected external failure; message must be safe to show to the caller."""


class ProviderContractError(ValueError):
    """A provider returned data inconsistent with its declared contract."""


class MarketDataProvider(S.ABC):
    """Adapter boundary. Providers handle parsing, units and provider symbols.

    Return None if no usable snapshot is available. Raise
    MarketDataProviderError for expected external failures (e.g. timeouts
    and rate limits). Programming/contract errors are not silently caught.
    The returned snapshot must match the requested canonical symbol and
    provider name, with actual UTC-aware retrieval time and optional
    observation time. Never use cached/demo values as fresh live results.
    """

    @property
    @S.abstractmethod
    def name(self) -> str:
        """Stable source identifier used in the snapshot's source field."""

    @S.abstractmethod
    def supports_quote(self, ticker: Ticker) -> bool:
        """Indicate whether this security type supports quote retrieval."""

    @S.abstractmethod
    def supports_fundamentals(self, ticker: Ticker) -> bool:
        """Indicate whether this security type supports fundamental retrieval."""

    @S.abstractmethod
    def fetch_quote(self, ticker: Ticker) -> S.Optional[QuoteData]:
        """Fetch a complete normalized quote snapshot or None."""

    @S.abstractmethod
    def fetch_fundamentals(self, ticker: Ticker) -> S.Optional[FundamentalsData]:
        """Fetch a normalized fundamentals snapshot or None."""


class SharedResponseProvider(MarketDataProvider):
    """Optional capability for providers whose raw response serves multiple components."""

    @S.abstractmethod
    def response_scope(self, ticker: Ticker, *, max_age: S.timedelta, force: bool):
        """Return a context manager limiting response reuse for one service call."""


@S.dataclass(frozen=True)
class DemoMarketDataProvider(MarketDataProvider):
    """Deterministic synthetic adapter for offline demonstrations only.

    Intentionally restricted to TS-DEMO to prevent accidental use with
    real securities. Never configure this in a production application.
    """

    clock: S.Callable[[], S.datetime] = lambda: S.datetime.now(S.timezone.utc)

    @property
    def name(self) -> str:
        result = "synthetic-demo"
        return result

    def supports_quote(self, ticker: Ticker) -> bool:
        result = ticker.symbol == "TS-DEMO" and ticker.security_type in (
            SecurityType.STOCK, SecurityType.ETF)
        return result

    def supports_fundamentals(self, ticker: Ticker) -> bool:
        result = ticker.symbol == "TS-DEMO" and ticker.security_type is SecurityType.STOCK
        return result

    def fetch_quote(self, ticker: Ticker) -> S.Optional[QuoteData]:
        result = None
        if self.supports_quote(ticker):
            result = QuoteData(ticker.symbol, self.name, self.clock(),
                               price=90.0, previous_close=100.0)
        return result

    def fetch_fundamentals(self, ticker: Ticker) -> S.Optional[FundamentalsData]:
        result = None
        if self.supports_fundamentals(ticker):
            result = FundamentalsData(ticker.symbol, self.name, self.clock(),
                                      trailing_pe=15.0, revenue_growth_pct=10.0)
        return result


def main():
    """Standalone synthetic example; no provider/network connection."""
    ticker = Ticker("TS-DEMO", SecurityType.STOCK)
    provider = DemoMarketDataProvider()
    quote = provider.fetch_quote(ticker)
    fundamentals = provider.fetch_fundamentals(ticker)
    print("Provider:", provider.name)
    print("Synthetic price:", quote.price)
    print("Synthetic trailing PE:", fundamentals.trailing_pe)
    return


if __name__ == "__main__":
    main()
