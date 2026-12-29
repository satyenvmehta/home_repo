"""TS1C.2: deterministic scheduler and explicit application integration."""

from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timedelta, timezone
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, main as unittest_main
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

import pandas as pd

from test_ts_market_batch_1c1 import CombinedRedis
from test_ts_ticker_universe_1b5 import create_sources
from ts.core.ticker import Ticker, SecurityType
from ts.core.ticker_policy import TickerPolicy
from ts.market.market_data import QuoteData, FundamentalsData
from ts.market.market_data_provider import MarketDataProvider, MarketDataProviderError
from ts.market.market_data_service import MarketDataService, RefreshStatus
from ts.market.redis_market_data_repository import RedisMarketDataRepository
from ts.market.market_refresh_scheduler import (
    MarketRefreshScheduler, MarketRefreshSchedule, ScheduleStatus, is_us_market_open,
)
from ts.market.market_refresh_app import main
from ts.reference.redis_ticker_repository import RedisTickerRepository


class SchedulerTests(TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 28, 15, tzinfo=timezone.utc)
        self.client = CombinedRedis()
        self.provider = Mock(spec=MarketDataProvider)
        self.provider.name = "test"
        self.provider.supports_quote.return_value = True
        self.provider.supports_fundamentals.return_value = True
        self.provider.fetch_quote.side_effect = lambda t: QuoteData(t.symbol, "test", self.now, price=50)
        self.provider.fetch_fundamentals.side_effect = lambda t: FundamentalsData(
            t.symbol, "test", self.now, trailing_pe=12)
        self.service = MarketDataService(self.provider, RedisMarketDataRepository(self.client),
                                         clock=lambda: self.now)
        self.tickers = [Ticker(s, SecurityType.STOCK) for s in ("MSFT", "AAPL", "NVDA")]
        self.open = Mock(return_value=True)
        self.scheduler = MarketRefreshScheduler(
            self.service, self.tickers,
            MarketRefreshSchedule(quote_batch_size=1, fundamentals_batch_size=2),
            market_is_open=self.open, clock=lambda: self.now,
        )
        return

    def advance(self, minutes):
        self.now += timedelta(minutes=minutes)
        return

    def symbols(self, component):
        result = [item.market_data.ticker.symbol for item in component.batch.results]
        return result

    def test_independent_round_robin_and_due_intervals(self):
        first = self.scheduler.run_cycle()
        self.assertEqual(self.symbols(first.quotes), ["MSFT"])
        self.assertEqual(self.symbols(first.fundamentals), ["MSFT", "AAPL"])
        immediate = self.scheduler.run_cycle()
        self.assertEqual(immediate.quotes.status, ScheduleStatus.NOT_DUE)
        self.assertEqual(immediate.fundamentals.status, ScheduleStatus.NOT_DUE)
        self.advance(1)
        second = self.scheduler.run_cycle()
        self.assertEqual(self.symbols(second.quotes), ["AAPL"])
        self.assertEqual(second.fundamentals.status, ScheduleStatus.NOT_DUE)
        self.advance(1)
        third = self.scheduler.run_cycle()
        self.assertEqual(self.symbols(third.quotes), ["NVDA"])
        self.advance(1)
        fourth = self.scheduler.run_cycle()
        self.assertEqual(self.symbols(fourth.quotes), ["MSFT"])
        self.assertEqual(fourth.quotes.batch.results[0].quote_result.status, RefreshStatus.CACHE_HIT)
        self.advance(12)
        later = self.scheduler.run_cycle()
        self.assertEqual(self.symbols(later.fundamentals), ["NVDA", "MSFT"])
        self.assertEqual(later.fundamentals.batch.results[1].fundamentals_result.status,
                         RefreshStatus.CACHE_HIT)
        return

    def test_closed_market_fundamentals_run_and_quotes_resume(self):
        self.open.return_value = False
        first = self.scheduler.run_cycle()
        self.assertEqual(first.quotes.status, ScheduleStatus.MARKET_CLOSED)
        self.assertEqual(first.fundamentals.status, ScheduleStatus.ATTEMPTED)
        self.provider.fetch_quote.assert_not_called()
        self.open.return_value = True
        second = self.scheduler.run_cycle()
        self.assertEqual(self.symbols(second.quotes), ["MSFT"])
        self.assertEqual(second.fundamentals.status, ScheduleStatus.NOT_DUE)
        return

    def test_failure_shares_cooldown_and_retries_failed_ticker(self):
        self.scheduler.schedule = MarketRefreshSchedule(quote_batch_size=3, fundamentals_batch_size=1)
        self.provider.fetch_quote.side_effect = [
            QuoteData("MSFT", "test", self.now, price=50), MarketDataProviderError("rate limit")]
        first = self.scheduler.run_cycle()
        self.assertEqual(self.symbols(first.quotes), ["MSFT", "AAPL"])
        self.assertTrue(first.quotes.batch.stopped_on_provider_error)
        self.assertEqual(first.fundamentals.status, ScheduleStatus.COOLDOWN)
        self.advance(4)
        second = self.scheduler.run_cycle()
        self.assertEqual(second.quotes.status, ScheduleStatus.COOLDOWN)
        self.assertEqual(second.fundamentals.status, ScheduleStatus.COOLDOWN)
        self.assertEqual(self.provider.fetch_quote.call_count, 2)
        self.provider.fetch_quote.side_effect = lambda t: QuoteData(t.symbol, "test", self.now, price=50)
        self.advance(1)
        third = self.scheduler.run_cycle()
        self.assertEqual(self.symbols(third.quotes), ["AAPL", "NVDA", "MSFT"])
        self.assertEqual(self.symbols(third.fundamentals), ["MSFT"])
        self.assertIsNone(third.cooldown_until)
        return

    def test_fundamental_error_blocks_next_quote_cycle(self):
        self.provider.fetch_fundamentals.side_effect = MarketDataProviderError("rate limit")
        first = self.scheduler.run_cycle()
        self.assertTrue(first.fundamentals.batch.stopped_on_provider_error)
        self.advance(1)
        second = self.scheduler.run_cycle()
        self.assertEqual(second.quotes.status, ScheduleStatus.COOLDOWN)
        return

    def test_dedup_policy_and_empty_universe(self):
        a = self.tickers[0]
        self.service.ticker_policy = TickerPolicy(excluded_symbols={"AAPL"})
        scheduler = MarketRefreshScheduler(self.service, [a, a, self.tickers[1], Ticker("UNKNOWN")],
                                           clock=lambda: self.now, market_is_open=self.open)
        self.assertEqual(scheduler.tickers, (a,))
        result = scheduler.run_cycle()
        self.assertEqual(self.symbols(result.quotes), ["MSFT"])
        empty = MarketRefreshScheduler(self.service, [], clock=lambda: self.now).run_cycle()
        self.assertEqual(empty.quotes.status, ScheduleStatus.NO_TICKERS)
        self.assertEqual(empty.fundamentals.status, ScheduleStatus.NO_TICKERS)
        with self.assertRaises(ValueError):
            MarketRefreshScheduler(self.service, [a, Ticker("MSFT")])
        return

    def test_invalid_schedule_and_naive_clock(self):
        with self.assertRaises(ValueError):
            MarketRefreshSchedule(quote_batch_size=True)
        with self.assertRaises(ValueError):
            MarketRefreshSchedule(provider_cooldown=timedelta(0))
        with self.assertRaises(ValueError):
            MarketRefreshScheduler(self.service, self.tickers, clock=lambda: datetime(2026, 1, 1)).run_cycle()
        return

    def test_explicit_closed_market_override(self):
        self.scheduler.schedule = MarketRefreshSchedule(quotes_only_when_open=False)
        self.open.return_value = False
        cycle = self.scheduler.run_cycle()
        self.assertEqual(cycle.quotes.status, ScheduleStatus.ATTEMPTED)
        self.open.assert_not_called()
        return


class CalendarTests(TestCase):
    def test_calendar_session_boundaries_and_holidays(self):
        # Inject the existing calendar boundary; no external dependency needed.
        module = SimpleNamespace(NYSE=Mock(), NY_TZ=ZoneInfo("UTC"))
        with patch.dict("sys.modules", {"base_lib.core.trading_calendar": module}):
            opened = datetime(2026, 12, 24, 14, 30, tzinfo=timezone.utc)
            closed = datetime(2026, 12, 24, 18, tzinfo=timezone.utc)
            module.NYSE.schedule.return_value = pd.DataFrame({
                "market_open": [opened], "market_close": [closed]})
            self.assertFalse(is_us_market_open(opened - timedelta(seconds=1)))
            self.assertTrue(is_us_market_open(opened))
            self.assertTrue(is_us_market_open(closed - timedelta(seconds=1)))
            self.assertFalse(is_us_market_open(closed))
            module.NYSE.schedule.return_value = pd.DataFrame(columns=["market_open", "market_close"])
            self.assertFalse(is_us_market_open(closed))
        return

    def test_missing_calendar_fails_without_guessing(self):
        with patch.dict("sys.modules", {"base_lib.core.trading_calendar": None}):
            with self.assertRaisesRegex(RuntimeError, "calendar unavailable"):
                is_us_market_open(datetime.now(timezone.utc))
        return


class ApplicationTests(TestCase):
    def test_preview_and_invalid_source_do_not_connect(self):
        with TemporaryDirectory() as directory:
            create_sources(Path(directory))
            with patch("ts.infrastructure.redis_connection.RedisConnection") as connection:
                output = StringIO()
                with redirect_stdout(output):
                    main(["--data-dir", directory, "--source", "my_symbols"])
                self.assertIn("Preview only", output.getvalue())
                with redirect_stdout(StringIO()), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                    main(["--data-dir", directory, "--source", "absent"])
                connection.assert_not_called()
        return

    def test_run_selects_source_and_uses_one_connection_for_multiple_cycles(self):
        client = CombinedRedis()
        master = RedisTickerRepository(client)
        for symbol in ("AAPL", "MSFT", "SPY"):
            master.save(Ticker(symbol, SecurityType.STOCK))
        provider = Mock(spec=MarketDataProvider)
        provider.name = "test"
        provider.supports_quote.return_value = True
        provider.supports_fundamentals.return_value = True
        provider.fetch_quote.side_effect = lambda t: QuoteData(
            t.symbol, "test", datetime.now(timezone.utc), price=50)
        provider.fetch_fundamentals.side_effect = lambda t: FundamentalsData(
            t.symbol, "test", datetime.now(timezone.utc), trailing_pe=12)
        with TemporaryDirectory() as directory:
            create_sources(Path(directory))
            with patch("ts.infrastructure.redis_connection.RedisConnection") as connection, \
                    patch("ts.market.yahoo_finance_provider.YahooFinanceProvider", return_value=provider), \
                    patch("ts.market.market_refresh_app.time.sleep") as sleep:
                connection.return_value.connect.return_value = client
                output = StringIO()
                with redirect_stdout(output):
                    main(["--data-dir", directory, "--source", "my_symbols", "--run",
                          "--redis-host", "localhost", "--redis-port", "6380",
                          "--cycles", "2", "--quote-batch", "1", "--fundamentals-batch", "1",
                          "--quotes-anytime"])
                connection.return_value.connect.assert_called_once()
                sleep.assert_called_once()
        provider.fetch_quote.assert_called_once()
        provider.fetch_fundamentals.assert_called_once()
        self.assertEqual(provider.fetch_quote.call_args.args[0].symbol, "AAPL")
        self.assertIn("Cycle 2", output.getvalue())
        self.assertIn("not_due", output.getvalue())
        self.assertIsNotNone(master.get("MSFT"))
        client.close.assert_called_once()
        return


if __name__ == "__main__":
    unittest_main()
