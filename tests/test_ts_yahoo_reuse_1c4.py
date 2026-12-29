"""TS1C.4: bounded Yahoo response reuse and service freshness semantics."""

from datetime import datetime, timedelta, timezone
from unittest import TestCase, main as unittest_main
from unittest.mock import Mock

from test_ts_market_data_1b2 import MemoryRedis
from test_ts_yahoo_provider_1b4 import example_info
from ts.core.ticker import Ticker, SecurityType
from ts.market.market_data_provider import MarketDataProviderError
from ts.market.market_data_service import MarketDataService, RefreshPolicy, RefreshStatus
from ts.market.market_refresh_scheduler import MarketRefreshSchedule, MarketRefreshScheduler
from ts.market.redis_market_data_repository import RedisMarketDataRepository
from ts.market.yahoo_finance_provider import YahooFinanceProvider, YahooRateLimitError


class ResponseReuseTests(TestCase):
    def setUp(self):
        self.now = datetime(2026, 1, 2, 12, tzinfo=timezone.utc)
        self.tick = 100.0
        self.client = MemoryRedis()
        self.repository = RedisMarketDataRepository(self.client)
        self.loader = Mock(side_effect=lambda symbol: dict(example_info(), symbol=symbol))
        self.provider = YahooFinanceProvider(info_loader=self.loader,
                                             clock=lambda: self.now, monotonic_clock=lambda: self.tick)
        self.service = MarketDataService(self.provider, self.repository, clock=lambda: self.now)
        self.a = Ticker("AAPL", SecurityType.STOCK)
        self.b = Ticker("MSFT", SecurityType.STOCK)
        return

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)
        self.tick += seconds
        return

    def test_reference_quote_fundamentals_share_original_timestamp(self):
        reference = self.provider.fetch_reference(Ticker("AAPL"))
        self.advance(5)
        result = self.service.get_market_data(reference.ticker)
        self.loader.assert_called_once_with("AAPL")
        self.assertEqual(result.market_data.quote.fetched_at, reference.verified_at)
        self.assertEqual(result.market_data.fundamentals.fetched_at, reference.verified_at)
        self.assertEqual(result.quote_result.status, RefreshStatus.REFRESHED)
        self.assertEqual(result.fundamentals_result.status, RefreshStatus.REFRESHED)
        self.assertEqual(len(self.client.transactions), 2)
        return

    def test_cold_service_requests_both_with_one_loader_call(self):
        first = self.service.get_market_data(self.a)
        second = self.service.get_market_data(self.a)
        self.loader.assert_called_once_with("AAPL")
        self.assertEqual(first.market_data, second.market_data)
        self.assertEqual(second.quote_result.status, RefreshStatus.CACHE_HIT)
        self.assertEqual(second.fundamentals_result.status, RefreshStatus.CACHE_HIT)
        self.assertEqual(len(self.client.transactions), 2)
        return

    def test_independent_scheduler_batches_share_recent_info(self):
        scheduler = MarketRefreshScheduler(
            self.service, [self.a, self.b],
            MarketRefreshSchedule(quote_batch_size=2, fundamentals_batch_size=2),
            clock=lambda: self.now, market_is_open=lambda at: True,
        )
        cycle = scheduler.run_cycle()
        self.assertEqual(len(cycle.quotes.batch.results), 2)
        self.assertEqual(len(cycle.fundamentals.batch.results), 2)
        self.assertEqual([call.args[0] for call in self.loader.call_args_list], ["AAPL", "MSFT"])
        self.assertEqual(len(self.client.transactions), 4)
        return

    def test_force_bypasses_previous_response_but_shares_new_response(self):
        first = self.service.get_market_data(self.a)
        self.advance(1)
        self.loader.side_effect = lambda symbol: dict(example_info(), symbol=symbol, regularMarketPrice=99)
        result = self.service.get_market_data(self.a, force=True)
        self.assertEqual(self.loader.call_count, 2)
        self.assertEqual(first.market_data.price, 90)
        self.assertEqual(result.market_data.price, 99)
        self.assertEqual(result.market_data.quote.fetched_at, self.now)
        self.assertEqual(result.market_data.fundamentals.fetched_at, self.now)
        return

    def test_expiry_and_stricter_service_policy(self):
        first = self.provider.fetch_reference(self.a)
        self.advance(30)
        quote = self.provider.fetch_quote(self.a)
        self.assertEqual(self.loader.call_count, 2)
        self.assertNotEqual(quote.fetched_at, first.verified_at)
        self.service.refresh_policy = RefreshPolicy(quote_max_age=timedelta(seconds=2))
        self.advance(3)
        result = self.service.get_market_data(self.a, include_fundamentals=False)
        self.assertEqual(self.loader.call_count, 3)
        self.assertEqual(result.market_data.quote.fetched_at, self.now)
        return

    def test_cache_bounds_and_disabled_reuse(self):
        self.provider.info_cache_size = 1
        self.provider.fetch_reference(self.a)
        self.provider.fetch_reference(self.b)
        self.provider.fetch_quote(self.a)
        self.assertEqual(self.loader.call_count, 3)
        self.provider.info_reuse_seconds = 0
        self.provider.fetch_quote(self.a)
        self.provider.fetch_fundamentals(self.a)
        self.assertEqual(self.loader.call_count, 5)
        return

    def test_cached_mapping_is_copied_and_metadata_is_rechecked(self):
        payload = example_info()
        self.loader.side_effect = None
        self.loader.return_value = payload
        self.provider.fetch_reference(self.a)
        payload["regularMarketPrice"] = 10
        quote = self.provider.fetch_quote(self.a)
        self.assertEqual(quote.price, 90)
        with self.assertRaises(MarketDataProviderError):
            self.provider.fetch_quote(Ticker("AAPL", SecurityType.STOCK, currency="EUR"))
        self.loader.assert_called_once()
        return

    def test_failed_or_missing_responses_not_cached_and_cooldown_retained(self):
        self.provider.fetch_reference(self.a)
        self.loader.side_effect = YahooRateLimitError("rate limited")
        with self.assertRaises(YahooRateLimitError):
            self.provider.fetch_reference(self.b)
        # Cooldown still takes precedence even over a previous response.
        with self.assertRaises(YahooRateLimitError):
            self.provider.fetch_quote(self.a)
        self.assertEqual(self.loader.call_count, 2)
        self.advance(60)
        self.loader.side_effect = None
        self.loader.return_value = None
        self.assertIsNone(self.provider.fetch_reference(self.b))
        self.assertIsNone(self.provider.fetch_reference(self.b))
        self.assertEqual(self.loader.call_count, 4)
        return

    def test_validation(self):
        for seconds in (-1, float("nan"), True):
            with self.assertRaises(ValueError):
                YahooFinanceProvider(info_reuse_seconds=seconds)
        with self.assertRaises(ValueError):
            YahooFinanceProvider(info_cache_size=0)
        return


if __name__ == "__main__":
    unittest_main()
