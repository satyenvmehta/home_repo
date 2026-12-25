"""Typed market snapshots, independent of providers and Redis.

Prices are ordinary floats for analytics, not settlement/accounting values.
Fields ending in _pct use percentage points (5 means 5%); ratios do not.
None means unavailable, never an artificial zero.
"""

import math
from base_lib.common import std as S
from ts.core.ticker import Ticker, normalize_symbol


def _utc(value: S.datetime) -> S.datetime:
    if not isinstance(value, S.datetime) or value.utcoffset() is None:
        raise ValueError("Market timestamps must be timezone-aware")
    result = value.astimezone(S.timezone.utc)
    return result


def _text(value: str, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be non-empty text")
    result = value.strip()
    return result


@S.dataclass(frozen=True)
class _Snapshot:
    """Identity and provenance shared by independently fetched snapshots."""

    symbol: str
    source: str
    fetched_at: S.datetime
    as_of: S.Optional[S.datetime] = None

    # Concrete subclasses declare numeric/text fields and validity rules.
    FLOAT_FIELDS: S.ClassVar[tuple[str, ...]] = ()
    INT_FIELDS: S.ClassVar[tuple[str, ...]] = ()
    TEXT_FIELDS: S.ClassVar[tuple[str, ...]] = ()
    NONNEGATIVE_FIELDS: S.ClassVar[tuple[str, ...]] = ()

    def __post_init__(self):
        object.__setattr__(self, "symbol", normalize_symbol(self.symbol))
        object.__setattr__(self, "source", _text(self.source, "source"))
        fetched = _utc(self.fetched_at)
        object.__setattr__(self, "fetched_at", fetched)
        if self.as_of is not None:
            observed = _utc(self.as_of)
            if observed > fetched:
                raise ValueError("as_of cannot be later than fetched_at")
            object.__setattr__(self, "as_of", observed)

        for name in self.FLOAT_FIELDS:
            value = getattr(self, name)
            if value is not None:
                if type(value) not in (int, float) or not math.isfinite(value):
                    raise ValueError(f"{name} must be a finite number or None")
                object.__setattr__(self, name, float(value))

        for name in self.INT_FIELDS:
            value = getattr(self, name)
            if value is not None and type(value) is not int:
                raise ValueError(f"{name} must be an integer or None")

        for name in self.TEXT_FIELDS:
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, _text(value, name))

        for name in self.NONNEGATIVE_FIELDS:
            value = getattr(self, name)
            if value is not None and value < 0:
                raise ValueError(f"{name} cannot be negative")

        metrics = self.FLOAT_FIELDS + self.INT_FIELDS + self.TEXT_FIELDS
        if not any(getattr(self, name) is not None for name in metrics):
            raise ValueError("A snapshot must contain at least one data field")
        return

    def is_fetch_fresh(self, max_age: S.timedelta, *, now: S.datetime) -> bool:
        """Check time since retrieval, not time of the underlying observation."""
        if not isinstance(max_age, S.timedelta) or max_age < S.timedelta(0):
            raise ValueError("max_age must be a non-negative timedelta")
        age = _utc(now) - self.fetched_at
        result = S.timedelta(0) <= age <= max_age
        return result


@S.dataclass(frozen=True)
class QuoteData(_Snapshot):
    """Latest quote/range/volume snapshot. No previous-close fallback."""

    price: S.Optional[float] = None
    previous_close: S.Optional[float] = None
    open_price: S.Optional[float] = None
    day_high: S.Optional[float] = None
    day_low: S.Optional[float] = None
    bid: S.Optional[float] = None
    ask: S.Optional[float] = None
    volume: S.Optional[int] = None
    average_volume: S.Optional[int] = None
    high_52_week: S.Optional[float] = None
    low_52_week: S.Optional[float] = None
    average_50_day: S.Optional[float] = None
    average_200_day: S.Optional[float] = None
    currency: S.Optional[str] = None

    FLOAT_FIELDS: S.ClassVar[tuple[str, ...]] = (
        "price", "previous_close", "open_price", "day_high", "day_low", "bid", "ask",
        "high_52_week", "low_52_week", "average_50_day", "average_200_day",
    )
    INT_FIELDS: S.ClassVar[tuple[str, ...]] = ("volume", "average_volume")
    TEXT_FIELDS: S.ClassVar[tuple[str, ...]] = ("currency",)
    NONNEGATIVE_FIELDS: S.ClassVar[tuple[str, ...]] = FLOAT_FIELDS + INT_FIELDS

    def __post_init__(self):
        super().__post_init__()
        for low, high in ((self.day_low, self.day_high), (self.low_52_week, self.high_52_week)):
            if low is not None and high is not None and low > high:
                raise ValueError("Low price cannot exceed high price")
        if self.currency is not None:
            object.__setattr__(self, "currency", self.currency.upper())
        # Currency alone is reference metadata, not a usable quote.
        if not any(getattr(self, name) is not None for name in self.FLOAT_FIELDS + self.INT_FIELDS):
            raise ValueError("A quote must contain at least one price or volume field")
        return

    def day_change_pct(self) -> S.Optional[float]:
        """Signed percentage-point change from previous close."""
        result = None
        if self.price is not None and self.previous_close not in (None, 0):
            result = (self.price - self.previous_close) / self.previous_close * 100
        return result

    def pct_below_52_week_high(self) -> S.Optional[float]:
        """Positive below the high; negative if price exceeds the reported high."""
        result = None
        if self.price is not None and self.high_52_week not in (None, 0):
            result = (self.high_52_week - self.price) / self.high_52_week * 100
        return result

    def intraday_range_pct(self) -> S.Optional[float]:
        """Daily high-low range relative to the opening price."""
        result = None
        if (self.day_high is not None and self.day_low is not None
                and self.open_price not in (None, 0)):
            result = (self.day_high - self.day_low) / self.open_price * 100
        return result

    def relative_volume(self) -> S.Optional[float]:
        """Ratio to reported average volume (1.0 means equal)."""
        result = None
        if self.volume is not None and self.average_volume not in (None, 0):
            result = self.volume / self.average_volume
        return result


@S.dataclass(frozen=True)
class FundamentalsData(_Snapshot):
    """Slower-changing valuation, profitability and classification metrics."""

    trailing_pe: S.Optional[float] = None
    forward_pe: S.Optional[float] = None
    peg_ratio: S.Optional[float] = None
    trailing_peg_ratio: S.Optional[float] = None
    dividend_yield_pct: S.Optional[float] = None
    return_on_equity_pct: S.Optional[float] = None
    debt_to_equity: S.Optional[float] = None
    market_cap: S.Optional[int] = None
    beta: S.Optional[float] = None
    profit_margin_pct: S.Optional[float] = None
    operating_margin_pct: S.Optional[float] = None
    revenue_growth_pct: S.Optional[float] = None
    earnings_growth_pct: S.Optional[float] = None
    book_value_per_share: S.Optional[float] = None
    sector: S.Optional[str] = None
    industry: S.Optional[str] = None

    FLOAT_FIELDS: S.ClassVar[tuple[str, ...]] = (
        "trailing_pe", "forward_pe", "peg_ratio", "trailing_peg_ratio",
        "dividend_yield_pct", "return_on_equity_pct", "debt_to_equity", "beta",
        "profit_margin_pct", "operating_margin_pct", "revenue_growth_pct",
        "earnings_growth_pct", "book_value_per_share",
    )
    INT_FIELDS: S.ClassVar[tuple[str, ...]] = ("market_cap",)
    TEXT_FIELDS: S.ClassVar[tuple[str, ...]] = ("sector", "industry")
    NONNEGATIVE_FIELDS: S.ClassVar[tuple[str, ...]] = ("market_cap", "dividend_yield_pct")


@S.dataclass(frozen=True)
class MarketData:
    """Combine a master Ticker with any available market snapshots."""

    ticker: Ticker
    quote: S.Optional[QuoteData] = None
    fundamentals: S.Optional[FundamentalsData] = None

    def __post_init__(self):
        if not isinstance(self.ticker, Ticker):
            raise TypeError("ticker must be a Ticker")
        for item, expected_type in ((self.quote, QuoteData), (self.fundamentals, FundamentalsData)):
            if item is not None:
                if not isinstance(item, expected_type):
                    raise TypeError(f"Expected {expected_type.__name__}")
                if item.symbol != self.ticker.symbol:
                    raise ValueError("Snapshot symbol does not match ticker")
        return

    @property
    def symbol(self) -> str:
        result = self.ticker.symbol
        return result

    @property
    def price(self) -> S.Optional[float]:
        result = self.quote.price if self.quote is not None else None
        return result


def main():
    """Synthetic offline sample; no live prices or server connection."""
    now = S.datetime(2026, 1, 1, tzinfo=S.timezone.utc)
    ticker = Ticker("DEMO")
    quote = QuoteData(ticker.symbol, "demo", now, price=90, previous_close=100,
                      high_52_week=120, low_52_week=75, volume=200, average_volume=100)
    fundamentals = FundamentalsData(ticker.symbol, "demo", now, trailing_pe=15)
    market = MarketData(ticker, quote, fundamentals)
    print("Synthetic ticker:", market.symbol)
    print("Price:", market.price)
    print("Daily change %:", quote.day_change_pct())
    print("Below 52-week high %:", quote.pct_below_52_week_high())
    print("Relative volume:", quote.relative_volume())
    return


if __name__ == "__main__":
    main()
