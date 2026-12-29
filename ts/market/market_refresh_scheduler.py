"""Run bounded quote and fundamentals refresh cycles on independent schedules."""

from __future__ import annotations

from zoneinfo import ZoneInfoNotFoundError

from base_lib.common import std as S
from ts.core.ticker import Ticker
from ts.market.market_data_service import (
    MarketDataBatchResult, MarketDataService, utc_now,
)


def _utc(value: S.datetime) -> S.datetime:
    if not isinstance(value, S.datetime) or value.utcoffset() is None:
        raise ValueError("Scheduler clock must return a timezone-aware datetime")
    result = value.astimezone(S.timezone.utc)
    return result


def is_us_market_open(at: S.datetime) -> bool:
    """Use the existing NYSE calendar, including holidays and early closes.

    The optional calendar package is imported only when needed. Fail closed
    rather than guessing hours if calendar support is unavailable.
    """
    at = _utc(at)
    try:
        from base_lib.core.trading_calendar import NYSE, NY_TZ
    except (ImportError, ZoneInfoNotFoundError) as exc:
        raise RuntimeError("NYSE calendar unavailable; check pandas_market_calendars and timezone data") from exc

    day = at.astimezone(NY_TZ).date()
    schedule = NYSE.schedule(start_date=day, end_date=day)
    result = not schedule.empty and bool(
        ((schedule["market_open"] <= at) & (schedule["market_close"] > at)).any()
    )
    return result


@S.dataclass(frozen=True)
class MarketRefreshSchedule:
    """Batch cadence, independent of MarketDataService cache freshness."""

    quote_interval: S.timedelta = S.timedelta(minutes=1)
    fundamentals_interval: S.timedelta = S.timedelta(minutes=15)
    provider_cooldown: S.timedelta = S.timedelta(minutes=5)
    quote_batch_size: int = 25
    fundamentals_batch_size: int = 10
    quotes_only_when_open: bool = True

    def __post_init__(self):
        for interval in (self.quote_interval, self.fundamentals_interval, self.provider_cooldown):
            if not isinstance(interval, S.timedelta) or interval <= S.timedelta(0):
                raise ValueError("Schedule intervals must be positive timedeltas")
        for size in (self.quote_batch_size, self.fundamentals_batch_size):
            if type(size) is not int or size <= 0:
                raise ValueError("Batch sizes must be positive integers")
        if type(self.quotes_only_when_open) is not bool:
            raise TypeError("quotes_only_when_open must be boolean")
        return


class ScheduleStatus(S.Enum):
    ATTEMPTED = "attempted"
    NOT_DUE = "not_due"
    MARKET_CLOSED = "market_closed"
    COOLDOWN = "cooldown"
    NO_TICKERS = "no_tickers"


@S.dataclass(frozen=True)
class ScheduledComponentResult:
    status: ScheduleStatus
    batch: S.Optional[MarketDataBatchResult] = None


@S.dataclass(frozen=True)
class RefreshCycleResult:
    quotes: ScheduledComponentResult
    fundamentals: ScheduledComponentResult
    cooldown_until: S.Optional[S.datetime]


@S.dataclass
class _ScheduleState:
    """In-memory cursor and next eligible execution time for one component."""

    cursor: int = 0
    next_due: S.Optional[S.datetime] = None


@S.dataclass
class MarketRefreshScheduler:
    """Single-process scheduler; no threads or hidden network operations.

    Pass a fixed ordered active ticker snapshot. Each cycle runs at most
    one batch per component. Keep this instance alive between cycles so
    independent round-robin positions and provider cooldown are retained.
    """

    service: MarketDataService
    tickers: S.Iterable[Ticker]
    schedule: MarketRefreshSchedule = S.field(default_factory=MarketRefreshSchedule)
    market_is_open: S.Callable[[S.datetime], bool] = is_us_market_open
    clock: S.Callable[[], S.datetime] = utc_now
    _quotes: _ScheduleState = S.field(default_factory=_ScheduleState, init=False, repr=False)
    _fundamentals: _ScheduleState = S.field(default_factory=_ScheduleState, init=False, repr=False)
    _cooldown_until: S.Optional[S.datetime] = S.field(default=None, init=False)

    def __post_init__(self):
        # Preserve the supplied priority order and canonical master objects.
        unique = {}
        for ticker in self.tickers:
            if not isinstance(ticker, Ticker):
                raise TypeError("tickers must contain Ticker objects")
            prior = unique.get(ticker.symbol)
            if prior is not None and prior.metadata() != ticker.metadata():
                raise ValueError(f"Conflicting ticker metadata: {ticker.symbol}")
            unique.setdefault(ticker.symbol, ticker)
        self.tickers = tuple(ticker for ticker in unique.values()
                             if self.service.ticker_policy.can_fetch_market_data(ticker))
        return

    def _run_component(self, *, quotes: bool) -> ScheduledComponentResult:
        state = self._quotes if quotes else self._fundamentals
        interval = self.schedule.quote_interval if quotes else self.schedule.fundamentals_interval
        size = self.schedule.quote_batch_size if quotes else self.schedule.fundamentals_batch_size
        now = _utc(self.clock())

        if not self.tickers:
            result = ScheduledComponentResult(ScheduleStatus.NO_TICKERS)
        elif self._cooldown_until is not None and now < self._cooldown_until:
            result = ScheduledComponentResult(ScheduleStatus.COOLDOWN)
        elif state.next_due is not None and now < state.next_due:
            result = ScheduledComponentResult(ScheduleStatus.NOT_DUE)
        elif quotes and self.schedule.quotes_only_when_open and not self.market_is_open(now):
            result = ScheduledComponentResult(ScheduleStatus.MARKET_CLOSED)
        else:
            # Rotate rather than always processing the first N active tickers.
            ordered = self.tickers[state.cursor:] + self.tickers[:state.cursor]
            batch = self.service.get_many(
                ordered, limit=size, include_quote=quotes, include_fundamentals=not quotes,
            )
            completed = _utc(self.clock())
            attempted = len(batch.results)
            if batch.stopped_on_provider_error:
                # Retry the failed ticker (not the whole batch) after cooldown.
                attempted -= 1
                self._cooldown_until = completed + self.schedule.provider_cooldown
            state.cursor = (state.cursor + attempted) % len(self.tickers)
            state.next_due = completed + interval
            result = ScheduledComponentResult(ScheduleStatus.ATTEMPTED, batch)
        return result

    def run_cycle(self) -> RefreshCycleResult:
        """Check due work once; share provider failure cooldown across components."""
        now = _utc(self.clock())
        if self._cooldown_until is not None and now >= self._cooldown_until:
            self._cooldown_until = None
        quotes = self._run_component(quotes=True)
        fundamentals = self._run_component(quotes=False)
        result = RefreshCycleResult(quotes, fundamentals, self._cooldown_until)
        return result


def main():
    """Offline deterministic demo: inspect cycle results with breakpoints."""
    from ts.core.ticker import SecurityType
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

    now = S.datetime(2026, 12, 28, 15, tzinfo=S.timezone.utc)
    clock = lambda: now
    service = MarketDataService(DemoMarketDataProvider(clock=clock), DemoCache(), clock=clock)
    scheduler = MarketRefreshScheduler(
        service, [Ticker("TS-DEMO", SecurityType.STOCK)],
        clock=clock, market_is_open=lambda at: True,
    )
    for minutes in (0, 1, 5, 15):
        now = S.datetime(2026, 12, 28, 15, minutes, tzinfo=S.timezone.utc)
        cycle = scheduler.run_cycle()
        print(f"{now.isoformat()}: quotes={cycle.quotes.status.value}, "
              f"fundamentals={cycle.fundamentals.status.value}")
        if cycle.quotes.batch:
            print("  Quote:", cycle.quotes.batch.results[0].quote_result.status.value)
    return


if __name__ == "__main__":
    main()
