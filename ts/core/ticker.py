"""Stable ticker identity for all Trade System components.

No market prices, account balances, network access or trading rules belong
in this model. This module depends only on base_lib and the standard library.
"""

from base_lib.common import std as S
from base_lib.core.base_classes import BaseString


class SecurityType(S.Enum):
    UNKNOWN = "unknown"
    STOCK = "stock"
    ETF = "etf"
    MUTUAL_FUND = "mutual_fund"
    OPTION = "option"
    INDEX = "index"
    CASH = "cash"
    OTHER = "other"


def normalize_symbol(value: str | BaseString) -> str:
    """Return a stable TS symbol from text or a base_lib string wrapper.

    Do not stringify numeric/missing values, remove punctuation, infer the
    security type or reject an otherwise valid historical identifier just
    because a particular market-data provider cannot quote it.
    """
    if isinstance(value, BaseString):
        value = value.getBase()
    if not isinstance(value, str):
        raise TypeError("Ticker symbol must be text or a text symbol wrapper")

    text = value.strip()
    if not text:
        raise ValueError("Ticker symbol cannot be empty")
    if any(ord(char) < 32 or ord(char) == 127 for char in text):
        raise ValueError("Ticker symbol cannot contain control characters")

    # Normalize identity here, not in a provider or application adapter.
    # Keep punctuation; provider-specific aliases are a separate concern.
    result = text.upper()
    return result


@S.dataclass(frozen=True)
class Ticker:
    """Identity and optional descriptive metadata, independent of market data.

    The current TS universe uses normalized symbol text as its key. Metadata
    does not affect identity; the symbol is immutable after construction.
    Use a separate exchange-qualified identity if multi-market symbols can
    collide in a future version of TS.
    """

    symbol: str
    security_type: SecurityType = S.field(default=SecurityType.UNKNOWN, compare=False)
    name: S.Optional[str] = S.field(default=None, compare=False)
    exchange: S.Optional[str] = S.field(default=None, compare=False)
    currency: S.Optional[str] = S.field(default=None, compare=False)

    def __post_init__(self):
        canonical = normalize_symbol(self.symbol)
        object.__setattr__(self, "symbol", canonical)
        if not isinstance(self.security_type, SecurityType):
            raise TypeError("security_type must be a SecurityType")
        for field_name in ("name", "exchange", "currency"):
            value = getattr(self, field_name)
            if value is not None:
                if not isinstance(value, str):
                    raise TypeError(f"{field_name} must be text or None")
                value = value.strip() or None
                if field_name == "currency" and value is not None:
                    value = value.upper()
                object.__setattr__(self, field_name, value)
        return

    def __str__(self) -> str:
        result = self.symbol
        return result

    @classmethod
    def from_value(cls, value: str | BaseString, *,
                   security_type: SecurityType = SecurityType.UNKNOWN,
                   name: S.Optional[str] = None,
                   exchange: S.Optional[str] = None,
                   currency: S.Optional[str] = None) -> "Ticker":
        """Create a ticker from text or a base_lib wrapper."""
        symbol = normalize_symbol(value)
        result = cls(symbol, security_type, name, exchange, currency)
        return result

    def as_base_string(self) -> BaseString:
        """Return a fresh mutable wrapper for base_lib-based consumers."""
        result = BaseString(self.symbol)
        return result

    def is_stock(self) -> bool:
        result = self.security_type is SecurityType.STOCK
        return result

    def is_etf(self) -> bool:
        result = self.security_type is SecurityType.ETF
        return result

    def is_mutual_fund(self) -> bool:
        result = self.security_type is SecurityType.MUTUAL_FUND
        return result

    def is_option(self) -> bool:
        result = self.security_type is SecurityType.OPTION
        return result

    def metadata(self) -> tuple:
        """Metadata comparison for deliberate registry updates."""
        result = (self.security_type, self.name, self.exchange, self.currency)
        return result

def main():
    """Offline example for inspecting a ticker in the debugger."""
    symbol = BaseString(" aapl ")
    ticker = Ticker.from_value(symbol)
    print(ticker)
    print("Security type:", ticker.security_type.value)
    assert ticker.symbol == "AAPL"
    assert ticker.security_type is SecurityType.UNKNOWN
    return


if __name__ == "__main__":
    main()
