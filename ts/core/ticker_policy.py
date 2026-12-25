"""Opt-in operation eligibility, separate from ticker identity.

These are TS-only policy options; no legacy trading filters are imported.
"""

from base_lib.common import std as S
from ts.core.ticker import SecurityType, Ticker, normalize_symbol


@S.dataclass(frozen=True)
class TickerPolicy:
    """Configurable eligibility by confirmed security type and exclusions.

    Conservative example defaults: stock/ETF market retrieval and stock
    screening. UNKNOWN is not silently treated as STOCK. A policy can
    explicitly opt into other types when its provider supports them.
    """

    market_data_types: frozenset[SecurityType] = frozenset(
        (SecurityType.STOCK, SecurityType.ETF)
    )
    screener_types: frozenset[SecurityType] = frozenset((SecurityType.STOCK,))
    excluded_symbols: frozenset[str] = frozenset()

    def __post_init__(self):
        for field_name in ("market_data_types", "screener_types"):
            types = frozenset(getattr(self, field_name))
            if any(not isinstance(item, SecurityType) for item in types):
                raise TypeError(f"{field_name} must contain SecurityType values")
            object.__setattr__(self, field_name, types)

        if isinstance(self.excluded_symbols, str):
            raise TypeError("excluded_symbols must be a collection, not a single string")
        exclusions = frozenset(normalize_symbol(item) for item in self.excluded_symbols)
        object.__setattr__(self, "excluded_symbols", exclusions)
        return

    def can_fetch_market_data(self, ticker: Ticker) -> bool:
        result = (ticker.symbol not in self.excluded_symbols
                  and ticker.security_type in self.market_data_types)
        return result

    def can_include_in_screener(self, ticker: Ticker) -> bool:
        result = (ticker.symbol not in self.excluded_symbols
                  and ticker.security_type in self.screener_types)
        return result

def main():
    """Offline policy example using an explicitly classified sample record."""
    ticker = Ticker("AAPL", SecurityType.STOCK)
    unknown = Ticker("EXAMPLE")
    policy = TickerPolicy()
    eligible = policy.can_fetch_market_data(ticker)
    unknown_eligible = policy.can_fetch_market_data(unknown)
    print("Market data eligible:", ticker.symbol, eligible)
    print("Unclassified eligible:", unknown.symbol, unknown_eligible)
    assert eligible
    assert not unknown_eligible
    return


if __name__ == "__main__":
    main()
