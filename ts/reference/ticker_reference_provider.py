"""Reference lookup interface, separate from quote/fundamentals retrieval."""

from typing import Protocol
from base_lib.common import std as S
from ts.core.ticker import SecurityType, Ticker


@S.dataclass(frozen=True)
class TickerReference:
    """Provider-confirmed classification and optional descriptive metadata."""

    ticker: Ticker
    source: str
    verified_at: S.datetime

    def __post_init__(self):
        if not isinstance(self.ticker, Ticker):
            raise TypeError("ticker must be a Ticker")
        if self.ticker.security_type is SecurityType.UNKNOWN:
            raise ValueError("A verified reference must have a known security type")
        if not isinstance(self.source, str) or not self.source.strip():
            raise ValueError("source must be non-empty text")
        if not isinstance(self.verified_at, S.datetime) or self.verified_at.utcoffset() is None:
            raise ValueError("verified_at must be timezone-aware")
        object.__setattr__(self, "source", self.source.strip())
        object.__setattr__(self, "verified_at", self.verified_at.astimezone(S.timezone.utc))
        return


class TickerReferenceProvider(Protocol):
    """Structural contract for future ticker-universe synchronization."""

    def fetch_reference(self, ticker: Ticker) -> S.Optional[TickerReference]:
        """Resolve a known or UNKNOWN identity without mutating the master."""
        ...


def main():
    """Offline reference object example."""
    ticker = Ticker("TS-DEMO", SecurityType.STOCK, "Synthetic company")
    reference = TickerReference(ticker, "synthetic-demo", S.datetime.now(S.timezone.utc))
    print("Synthetic reference:", reference.ticker.symbol, reference.ticker.security_type.value)
    return


if __name__ == "__main__":
    main()
