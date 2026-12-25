"""Offline provider/service integration tests for TS1B.3."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock

from test_ts_market_data_1b2 import MemoryRedis
from ts.core.ticker import SecurityType, Ticker
from ts.core.ticker_policy import TickerPolicy
from ts.market.market_data import FundamentalsData, QuoteData
from ts.market.market_data_provider import (
    DemoMarketDataProvider, MarketDataProvider, MarketDataProviderError, ProviderContractError,
)
from ts.market.market_data_service import MarketDataService, RefreshPolicy, RefreshStatus
from ts.market.redis_market_data_repository import RedisMarketDataRepository

ROOT = Path(__file__).resolve().parent.parent
START = datetime(2026, 1, 2, 12, tzinfo=timezone.utc)


class ProviderTests(unittest.TestCase):
    def test_interface_cannot_be_instantiated(self):
        with self.assertRaises(TypeError):
            MarketDataProvider()
        return

    def test_demo_is_only_for_explicit_synthetic_ticker(self):
        provider = DemoMarketDataProvider(clock=lambda: START)
        ticker = Ticker("TS-DEMO", SecurityType.STOCK)
        quote = provider.fetch_quote(ticker)
        fundamentals = provider.fetch_fundamentals(ticker)
        self.assertEqual(quote.source, provider.name)
        self.assertEqual(quote.fetched_at, START)
        self.assertEqual(fundamentals.trailing_pe, 15)
        self.assertIsNone(provider.fetch_quote(Ticker("AAPL", SecurityType.STOCK)))
        self.assertIsNone(provider.fetch_fundamentals(Ticker("TS-DEMO", SecurityType.ETF)))
        return

    def test_refresh_policy_validation(self):
        for value in (timedelta(0), timedelta(seconds=-1), 5):
            with self.assertRaises(ValueError):
                RefreshPolicy(quote_max_age=value)
        with self.assertRaises(TypeError):
            RefreshPolicy(allow_cache_fallback="yes")
        return


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.now = START
        self.ticker = Ticker("AAPL", SecurityType.STOCK)
        self.client = MemoryRedis()
        self.repository = RedisMarketDataRepository(self.client)
        self.provider = Mock(spec=MarketDataProvider)
        self.provider.name = "test-provider"
        self.provider.supports_quote.return_value = True
        self.provider.supports_fundamentals.return_value = True
        self.provider.fetch_quote.side_effect = self.make_quote
        self.provider.fetch_fundamentals.side_effect = self.make_fundamentals
        self.service = MarketDataService(self.provider, self.repository, clock=lambda: self.now)
        return

    def make_quote(self, ticker):
        result = QuoteData(ticker.symbol, self.provider.name, self.now, price=90)
        return result

    def make_fundamentals(self, ticker):
        result = FundamentalsData(ticker.symbol, self.provider.name, self.now, trailing_pe=15)
        return result

    def test_first_fetch_persists_and_second_uses_cache(self):
        first = self.service.get_market_data(self.ticker)
        second = self.service.get_market_data(self.ticker)
        self.assertEqual(first.quote_result.status, RefreshStatus.REFRESHED)
        self.assertEqual(first.fundamentals_result.status, RefreshStatus.REFRESHED)
        self.assertEqual(second.quote_result.status, RefreshStatus.CACHE_HIT)
        self.assertEqual(second.fundamentals_result.status, RefreshStatus.CACHE_HIT)
        self.assertEqual(first.market_data, second.market_data)
        self.assertIs(second.market_data.ticker, self.ticker)
        self.provider.fetch_quote.assert_called_once_with(self.ticker)
        self.provider.fetch_fundamentals.assert_called_once_with(self.ticker)
        self.assertEqual(len(self.client.transactions), 2)
        return

    def test_quote_and_fundamentals_refresh_independently(self):
        first = self.service.get_market_data(self.ticker)
        self.now += timedelta(minutes=6)
        second = self.service.get_market_data(self.ticker)
        self.assertEqual(second.quote_result.status, RefreshStatus.REFRESHED)
        self.assertEqual(second.fundamentals_result.status, RefreshStatus.CACHE_HIT)
        self.assertEqual(second.market_data.fundamentals, first.market_data.fundamentals)
        self.now += timedelta(days=8)
        third = self.service.get_market_data(self.ticker, include_quote=False)
        self.assertEqual(third.quote_result.status, RefreshStatus.NOT_REQUESTED)
        self.assertIsNone(third.market_data.quote)
        self.assertEqual(third.fundamentals_result.status, RefreshStatus.REFRESHED)
        self.assertEqual(self.provider.fetch_quote.call_count, 2)
        self.assertEqual(self.provider.fetch_fundamentals.call_count, 2)
        return

    def test_force_refresh_fresh_component(self):
        self.service.get_market_data(self.ticker)
        self.now += timedelta(seconds=1)
        result = self.service.get_market_data(self.ticker, force=True, include_fundamentals=False)
        self.assertEqual(result.quote_result.status, RefreshStatus.REFRESHED)
        self.assertEqual(self.provider.fetch_quote.call_count, 2)
        self.assertEqual(self.provider.fetch_fundamentals.call_count, 1)
        return

    def test_policy_avoids_unknown_and_exclusions_even_when_forced(self):
        for ticker in (Ticker("UNKNOWN"), Ticker("OPTION", SecurityType.OPTION)):
            result = self.service.get_market_data(ticker, force=True)
            self.assertEqual(result.quote_result.status, RefreshStatus.INELIGIBLE)
            self.assertEqual(result.fundamentals_result.status, RefreshStatus.INELIGIBLE)
        self.service.ticker_policy = TickerPolicy(excluded_symbols={"AAPL"})
        result = self.service.get_market_data(self.ticker)
        self.assertEqual(result.quote_result.status, RefreshStatus.INELIGIBLE)
        self.provider.supports_quote.assert_not_called()
        self.provider.fetch_quote.assert_not_called()
        self.assertEqual(self.client.hashes, {})
        return

    def test_unsupported_is_distinct_from_ineligible(self):
        self.provider.supports_fundamentals.return_value = False
        ticker = Ticker("SPY", SecurityType.ETF)
        result = self.service.get_market_data(ticker)
        self.assertEqual(result.quote_result.status, RefreshStatus.REFRESHED)
        self.assertEqual(result.fundamentals_result.status, RefreshStatus.UNSUPPORTED)
        self.provider.fetch_fundamentals.assert_not_called()
        return

    def test_unrequested_no_reads_or_provider_calls(self):
        repository = Mock()
        service = MarketDataService(self.provider, repository, clock=lambda: self.now)
        result = service.get_market_data(self.ticker, include_quote=False, include_fundamentals=False)
        self.assertEqual(result.quote_result.status, RefreshStatus.NOT_REQUESTED)
        self.assertEqual(result.fundamentals_result.status, RefreshStatus.NOT_REQUESTED)
        self.assertEqual(repository.mock_calls, [])
        self.provider.supports_quote.assert_not_called()
        return

    def test_no_data_and_expected_error_do_not_overwrite_cache(self):
        first = self.service.get_market_data(self.ticker)
        self.now += timedelta(days=8)
        self.provider.fetch_quote.side_effect = MarketDataProviderError("rate limit")
        self.provider.fetch_fundamentals.side_effect = None
        self.provider.fetch_fundamentals.return_value = None
        result = self.service.get_market_data(self.ticker)
        self.assertEqual(result.quote_result.status, RefreshStatus.PROVIDER_ERROR)
        self.assertEqual(result.quote_result.detail, "rate limit")
        self.assertEqual(result.fundamentals_result.status, RefreshStatus.NO_DATA)
        self.assertIsNone(result.market_data.price)
        self.assertIsNone(result.market_data.fundamentals)
        self.assertEqual(self.repository.get_quote(self.ticker), first.market_data.quote)
        self.assertEqual(self.repository.get_fundamentals(self.ticker), first.market_data.fundamentals)
        self.assertEqual(len(self.client.transactions), 2)
        return

    def test_expected_error_does_not_block_other_component(self):
        self.provider.fetch_quote.side_effect = MarketDataProviderError("timeout")
        result = self.service.get_market_data(self.ticker)
        self.assertEqual(result.quote_result.status, RefreshStatus.PROVIDER_ERROR)
        self.assertEqual(result.fundamentals_result.status, RefreshStatus.REFRESHED)
        return

    def test_opt_in_cache_fallback_explicit_no_write(self):
        previous = self.service.get_market_data(self.ticker)
        self.now += timedelta(minutes=6)
        self.service.refresh_policy = RefreshPolicy(allow_cache_fallback=True)
        self.provider.fetch_quote.side_effect = MarketDataProviderError("offline")
        result = self.service.get_market_data(self.ticker, include_fundamentals=False)
        self.assertEqual(result.quote_result.status, RefreshStatus.CACHE_FALLBACK)
        self.assertIn("provider_error", result.quote_result.detail)
        self.assertEqual(result.market_data.quote, previous.market_data.quote)
        self.assertEqual(len(self.client.transactions), 2)
        return

    def test_provider_switch_does_not_use_old_provider_as_cache_hit_or_fallback(self):
        self.service.get_market_data(self.ticker)
        self.provider.name = "new-provider"
        self.now += timedelta(seconds=1)
        self.service.refresh_policy = RefreshPolicy(allow_cache_fallback=True)
        self.provider.fetch_quote.side_effect = MarketDataProviderError("offline")
        result = self.service.get_market_data(self.ticker)
        self.assertEqual(result.quote_result.status, RefreshStatus.PROVIDER_ERROR)
        self.assertIsNone(result.market_data.quote)
        self.assertEqual(result.fundamentals_result.status, RefreshStatus.REFRESHED)
        self.assertEqual(result.market_data.fundamentals.source, "new-provider")
        return

    def test_older_observation_not_replacing_cache(self):
        earlier = QuoteData("AAPL", self.provider.name, START, as_of=START, price=90)
        self.repository.save_quote(earlier)
        self.now += timedelta(minutes=6)
        old = QuoteData("AAPL", self.provider.name, self.now,
                        as_of=START - timedelta(seconds=1), price=80)
        self.provider.fetch_quote.side_effect = None
        self.provider.fetch_quote.return_value = old
        result = self.service.get_market_data(self.ticker, include_fundamentals=False)
        self.assertEqual(result.quote_result.status, RefreshStatus.OLDER_OBSERVATION)
        self.assertIsNone(result.market_data.quote)
        self.assertEqual(self.repository.get_quote(self.ticker), earlier)
        return

    def test_contract_errors_not_silently_swallowed(self):
        valid = self.make_quote(self.ticker)
        for invalid in (self.make_fundamentals(self.ticker), replace(valid, symbol="MSFT"),
                        replace(valid, source="another"),
                        replace(valid, fetched_at=START+timedelta(days=1)),
                        replace(valid, fetched_at=START-timedelta(days=1))):
            with self.subTest(invalid=invalid):
                self.provider.fetch_quote.side_effect = None
                self.provider.fetch_quote.return_value = invalid
                with self.assertRaises(ProviderContractError):
                    self.service.get_market_data(self.ticker, include_fundamentals=False)
        self.assertEqual(self.client.hashes, {})
        return

    def test_unexpected_provider_error_and_cache_error_propagate(self):
        self.provider.fetch_quote.side_effect = RuntimeError("bug")
        with self.assertRaises(RuntimeError):
            self.service.get_market_data(self.ticker)
        self.provider.fetch_quote.side_effect = self.make_quote
        repository = Mock()
        repository.get_quote.side_effect = ConnectionError("cache unavailable")
        service = MarketDataService(self.provider, repository, clock=lambda: self.now)
        with self.assertRaises(ConnectionError):
            service.get_market_data(self.ticker)
        return

    def test_invalid_clock_and_flags(self):
        with self.assertRaises(TypeError):
            self.service.get_market_data("AAPL")
        with self.assertRaises(TypeError):
            self.service.get_market_data(self.ticker, force=1)
        self.service.clock = lambda: START.replace(tzinfo=None)
        with self.assertRaises(ValueError):
            self.service.get_market_data(self.ticker)
        return


class DemoTests(unittest.TestCase):
    def test_offline_examples(self):
        for module, text in (
            ("ts.market.market_data_provider", "Synthetic price:"),
            ("ts.market.market_data_service", "Second quote: cache_hit"),
        ):
            result = subprocess.run([sys.executable, "-m", module], cwd=ROOT,
                                    capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(text, result.stdout)
        return

    def test_offline_imports_have_no_provider_or_redis_dependency(self):
        code = """
import sys
from importlib.abc import MetaPathFinder
class Block(MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in ('redis', 'yfinance', 'tp', 'common_include'):
            raise AssertionError(fullname)
        return None
sys.meta_path.insert(0, Block())
from ts.market.market_data_provider import MarketDataProvider
from ts.market.market_data_service import MarketDataService
"""
        result = subprocess.run([sys.executable, "-c", code], cwd=ROOT,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return


if __name__ == "__main__":
    unittest.main()
