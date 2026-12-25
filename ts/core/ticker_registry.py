"""Ticker lookup shared by consumers, backed by the familiar BaseDict."""

from base_lib.common import std as S
from base_lib.core.base_container_classes import BaseDict
from base_lib.core.base_classes import BaseString
from ts.core.ticker import Ticker, normalize_symbol


@S.dataclass
class TickerRegistry:
    """One Ticker record per normalized symbol within a TS run.

    Use composition so callers cannot accidentally insert arbitrary
    dictionary keys or non-Ticker values via BaseDict.append.
    No global singleton: the application decides when to create a registry.
    """

    _tickers: BaseDict = S.field(default_factory=BaseDict, init=False, repr=False)

    def get(self, symbol: str | BaseString | Ticker) -> S.Optional[Ticker]:
        key = symbol.symbol if isinstance(symbol, Ticker) else normalize_symbol(symbol)
        result = self._tickers.getValue(key)
        return result

    def register(self, ticker: Ticker, *, replace: bool = False) -> Ticker:
        """Register once; require explicit replacement for different metadata.

        Replacing metadata creates a new immutable record. Existing holders
        of the old record retain its original snapshot.
        """
        if not isinstance(ticker, Ticker):
            raise TypeError("register requires a Ticker")
        current = self.get(ticker.symbol)
        if current is not None:
            if current.metadata() == ticker.metadata():
                return current
            if not replace:
                raise ValueError(f"Different metadata already registered for {ticker.symbol}")
        self._tickers.append(ticker.symbol, ticker)
        return ticker

    def get_or_create(self, symbol: str | BaseString) -> Ticker:
        """Return the existing record, or create an unclassified identity."""
        key = normalize_symbol(symbol)
        current = self.get(key)
        if current is None:
            ticker = Ticker(key)
            current = self.register(ticker)
        return current

    def symbols(self) -> list[str]:
        """Stable sorted symbols for repeatable reports and tests."""
        result = sorted(self._tickers.getKeyList())
        return result

    def list_tickers(self) -> list[Ticker]:
        result = [self._tickers.getValue(symbol) for symbol in self.symbols()]
        return result

    def size(self) -> int:
        result = self._tickers.size()
        return result

def main():
    """Offline example: repeated lookups return the same registered ticker."""
    registry = TickerRegistry()
    ticker = registry.get_or_create(" aapl ")
    same_ticker = registry.get_or_create("AAPL")
    registry.get_or_create("MSFT")
    symbols = registry.symbols()
    print("Registered:", symbols)
    print("Same object:", ticker is same_ticker)
    assert ticker is same_ticker
    assert registry.size() == 2
    return


if __name__ == "__main__":
    main()
