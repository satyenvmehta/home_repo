"""Read-only numeric screening of cached market data; no strategy or trades."""

import math

from base_lib.common import std as S
from ts.core.ticker_policy import TickerPolicy
from ts.market.market_data import MarketData, QuoteData, FundamentalsData
from ts.market.market_data_reader import MarketDataReadResult


class MarketMetric(S.Enum):
    """Supported metrics; percentages are percentage points, ratios unitless."""

    PRICE = "price"
    PREVIOUS_CLOSE = "previous_close"
    VOLUME = "volume"
    AVERAGE_VOLUME = "average_volume"
    HIGH_52_WEEK = "high_52_week"
    LOW_52_WEEK = "low_52_week"
    AVERAGE_50_DAY = "average_50_day"
    AVERAGE_200_DAY = "average_200_day"
    DAY_CHANGE_PCT = "day_change_pct"
    BELOW_52_WEEK_HIGH_PCT = "pct_below_52_week_high"
    INTRADAY_RANGE_PCT = "intraday_range_pct"
    RELATIVE_VOLUME = "relative_volume"
    TRAILING_PE = "trailing_pe"
    FORWARD_PE = "forward_pe"
    PEG_RATIO = "peg_ratio"
    TRAILING_PEG_RATIO = "trailing_peg_ratio"
    DIVIDEND_YIELD_PCT = "dividend_yield_pct"
    REVENUE_GROWTH_PCT = "revenue_growth_pct"
    EARNINGS_GROWTH_PCT = "earnings_growth_pct"
    PROFIT_MARGIN_PCT = "profit_margin_pct"
    MARKET_CAP = "market_cap"
    DEBT_TO_EQUITY = "debt_to_equity"
    RETURN_ON_EQUITY_PCT = "return_on_equity_pct"


def metric_value(data: MarketData, metric: MarketMetric) -> S.Optional[int | float]:
    """Read a native numeric field or an existing safe derived metric."""
    if not isinstance(metric, MarketMetric):
        raise TypeError("metric must be a MarketMetric")
    name = metric.value
    result = None
    if name in QuoteData.FLOAT_FIELDS + QuoteData.INT_FIELDS:
        if data.quote is not None:
            result = getattr(data.quote, name)
    elif name in FundamentalsData.FLOAT_FIELDS + FundamentalsData.INT_FIELDS:
        if data.fundamentals is not None:
            result = getattr(data.fundamentals, name)
    elif data.quote is not None:
        # Derived metrics reuse the existing QuoteData calculations.
        result = getattr(data.quote, name)()
    if isinstance(result, float) and not math.isfinite(result):
        result = None
    return result


@S.dataclass(frozen=True)
class ScreenRule:
    """Inclusive range on one numeric metric; multiple rules use AND."""

    metric: MarketMetric
    minimum: S.Optional[int | float] = None
    maximum: S.Optional[int | float] = None

    def __post_init__(self):
        if not isinstance(self.metric, MarketMetric):
            raise TypeError("metric must be a MarketMetric")
        for value in (self.minimum, self.maximum):
            if value is not None and (type(value) not in (int, float)
                                      or isinstance(value, float) and not math.isfinite(value)):
                raise ValueError("Rule bounds must be finite numbers or None")
        if self.minimum is None and self.maximum is None:
            raise ValueError("At least one bound is required")
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError("Minimum cannot exceed maximum")
        return

    def matches(self, value: int | float) -> bool:
        result = ((self.minimum is None or value >= self.minimum)
                  and (self.maximum is None or value <= self.maximum))
        return result


class ScreenStatus(S.Enum):
    MATCH = "match"
    NO_MATCH = "no_match"
    MISSING_DATA = "missing_data"
    INELIGIBLE = "ineligible"


@S.dataclass(frozen=True)
class RuleOutcome:
    rule: ScreenRule
    value: S.Optional[int | float]
    matched: S.Optional[bool]  # None means no usable value.


@S.dataclass(frozen=True)
class ScreenDecision:
    reading: MarketDataReadResult
    status: ScreenStatus
    outcomes: tuple[RuleOutcome, ...] = ()


@S.dataclass(frozen=True)
class ScreenResult:
    decisions: tuple[ScreenDecision, ...]
    matches: tuple[MarketData, ...]

    def market_data(self) -> list[MarketData]:
        results = list(self.matches)
        return results


@S.dataclass
class MarketDataScreener:
    """Apply explicit caller-supplied rules; never fetch or rank by advice."""

    ticker_policy: TickerPolicy = S.field(default_factory=TickerPolicy)

    def screen(self, readings: S.Iterable[MarketDataReadResult],
               rules: S.Iterable[ScreenRule] = (), *,
               sort_by: S.Optional[MarketMetric] = None,
               descending: bool = False) -> ScreenResult:
        rules = tuple(rules)
        if any(not isinstance(rule, ScreenRule) for rule in rules):
            raise TypeError("rules must contain ScreenRule objects")
        if sort_by is not None and not isinstance(sort_by, MarketMetric):
            raise TypeError("sort_by must be a MarketMetric")
        if type(descending) is not bool:
            raise TypeError("descending must be boolean")

        decisions = []
        matches = []
        for reading in readings:
            if not isinstance(reading, MarketDataReadResult):
                raise TypeError("readings must contain MarketDataReadResult objects")
            data = reading.market_data
            outcomes = []
            if not self.ticker_policy.can_include_in_screener(data.ticker):
                status = ScreenStatus.INELIGIBLE
            else:
                for rule in rules:
                    value = metric_value(data, rule.metric)
                    matched = None if value is None else rule.matches(value)
                    outcomes.append(RuleOutcome(rule, value, matched))
                # A definite rule failure excludes the ticker even if another
                # metric is unavailable; preserve each outcome for diagnosis.
                if any(item.matched is False for item in outcomes):
                    status = ScreenStatus.NO_MATCH
                elif any(item.matched is None for item in outcomes) or (
                        data.quote is None and data.fundamentals is None):
                    status = ScreenStatus.MISSING_DATA
                else:
                    status = ScreenStatus.MATCH
                    matches.append(data)
            decision = ScreenDecision(reading, status, tuple(outcomes))
            decisions.append(decision)

        if sort_by is not None:
            # Missing sort metrics stay last in both directions. Ties use
            # canonical symbol order, preserving exact integer market caps.
            def sort_key(data):
                value = metric_value(data, sort_by)
                numeric = 0 if value is None else (-value if descending else value)
                result = (value is None, numeric, data.symbol)
                return result

            matches = sorted(matches, key=sort_key)

        result = ScreenResult(tuple(decisions), tuple(matches))
        return result


def main():
    """Synthetic numeric filter example, not a trading strategy."""
    from ts.core.ticker import SecurityType, Ticker
    from ts.market.market_data import QuoteData
    from ts.market.market_data_reader import CacheStatus

    now = S.datetime(2026, 12, 28, 15, tzinfo=S.timezone.utc)
    readings = []
    for symbol, price in (("DEMO-A", 42), ("DEMO-B", 35), ("DEMO-C", 60)):
        ticker = Ticker(symbol, SecurityType.STOCK)
        quote = QuoteData(symbol, "synthetic", now, price=price)
        readings.append(MarketDataReadResult(MarketData(ticker, quote),
                                             CacheStatus.FRESH, CacheStatus.MISSING))
    rules = [ScreenRule(MarketMetric.PRICE, minimum=40, maximum=50)]
    screened = MarketDataScreener().screen(readings, rules, sort_by=MarketMetric.PRICE)
    print("Synthetic matches:", [data.symbol for data in screened.market_data()])
    print("Decisions:", [(item.reading.cached.symbol, item.status.value) for item in screened.decisions])
    return


if __name__ == "__main__":
    main()
