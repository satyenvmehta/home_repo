"""TS1C.1: active universe to bounded cache-first market refresh, fully offline."""

from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main as unittest_main
from unittest.mock import Mock, patch

from test_ts_market_data_1b2 import MemoryRedis
from test_ts_redis_ticker_1b1 import FakeRedis
from test_ts_ticker_universe_1b5 import create_sources
from ts.core.ticker import SecurityType, Ticker
from ts.core.ticker_policy import TickerPolicy
from ts.market.market_data import QuoteData, FundamentalsData
from ts.market.market_data_provider import MarketDataProvider, MarketDataProviderError
from ts.market.market_data_service import MarketDataService, RefreshPolicy, RefreshStatus
from ts.market.redis_market_data_repository import RedisMarketDataRepository
from ts.reference.redis_ticker_repository import RedisTickerRepository
from ts.reference.ticker_universe import TickerUniverse
from ts.reference.ticker_universe_service import TickerUniverseService, main


class CombinedRedis(FakeRedis, MemoryRedis):
    """Use real repository codecs and transactions with independent test stores."""

    def __init__(self):
        FakeRedis.__init__(self)
        MemoryRedis.__init__(self)
        self.close = Mock()
        return


class BatchTests(TestCase):
    def setUp(self):
        self.now = datetime(2026, 1, 2, 12, tzinfo=timezone.utc)
        self.client = CombinedRedis()
        self.master = RedisTickerRepository(self.client)
        self.cache = RedisMarketDataRepository(self.client)
        self.a = Ticker("AAPL", SecurityType.STOCK)
        self.b = Ticker("SPY", SecurityType.ETF)
        self.c = Ticker("MSFT", SecurityType.STOCK)
        self.provider = Mock(spec=MarketDataProvider)
        self.provider.name = "test"
        self.provider.supports_quote.return_value = True
        self.provider.supports_fundamentals.return_value = True
        self.provider.fetch_quote.side_effect = lambda t: QuoteData(t.symbol, "test", self.now, price=90)
        self.provider.fetch_fundamentals.side_effect = lambda t: FundamentalsData(
            t.symbol, "test", self.now, trailing_pe=15)
        self.service = MarketDataService(self.provider, self.cache, clock=lambda: self.now)
        return

    def test_prioritized_active_tickers_only(self):
        for ticker in (self.a, self.b, self.c, Ticker("OLD", SecurityType.STOCK)):
            self.master.save(ticker)
        universe = TickerUniverse({"all": ["AAPL", "MSFT", "SPY", "UNKNOWN"],
                                   "mine": ["SPY", "MSFT"]})
        sync = TickerUniverseService(self.master).sync_security_master(universe)
        eligible = sync.eligible_tickers(priority_sources=["mine"])
        self.assertEqual([t.symbol for t in eligible], ["MSFT", "SPY", "AAPL"])
        filtered = sync.eligible_tickers(TickerPolicy(excluded_symbols={"SPY"}), source="mine")
        self.assertEqual([t.symbol for t in filtered], ["MSFT"])
        batch = self.service.get_many(eligible, limit=2)
        self.assertEqual([m.ticker.symbol for m in batch.market_data()], ["MSFT", "SPY"])
        self.assertEqual([t.symbol for t in batch.remaining_tickers], ["AAPL"])
        self.assertIs(batch.results[0].market_data.ticker, sync.registry.get("MSFT"))
        self.assertEqual(set(self.client.hashes), {"ts:market:quote:MSFT", "ts:market:quote:SPY"})
        self.assertIsNotNone(self.master.get("OLD"))
        self.provider.fetch_fundamentals.assert_not_called()
        return

    def test_dedup_limit_resume_and_cache(self):
        batch = self.service.get_many([self.b, self.b, self.a, self.c], limit=2)
        self.assertEqual(batch.remaining_tickers, (self.c,))
        self.assertEqual([m.ticker for m in batch.market_data()], [self.b, self.a])
        self.assertEqual(self.provider.fetch_quote.call_count, 2)
        again = self.service.get_many([self.b, self.a], limit=2)
        self.assertTrue(all(r.quote_result.status is RefreshStatus.CACHE_HIT for r in again.results))
        self.assertEqual(self.provider.fetch_quote.call_count, 2)
        rest = self.service.get_many(batch.remaining_tickers)
        self.assertEqual(rest.remaining_tickers, ())
        self.assertEqual(self.provider.fetch_quote.call_count, 3)
        return

    def test_provider_failure_stops_batch_and_preserves_completed_cache(self):
        self.provider.fetch_quote.side_effect = [
            QuoteData("AAPL", "test", self.now, price=90), MarketDataProviderError("limit")]
        batch = self.service.get_many([self.a, self.b, self.c])
        self.assertTrue(batch.stopped_on_provider_error)
        self.assertEqual(batch.remaining_tickers, (self.c,))
        self.assertEqual(batch.results[-1].quote_result.status, RefreshStatus.PROVIDER_ERROR)
        self.assertEqual(set(self.client.hashes), {"ts:market:quote:AAPL"})
        return

    def test_fallback_reports_provider_failure_without_erasing_cache(self):
        self.service.get_many([self.a])
        self.now += timedelta(minutes=10)
        self.service.refresh_policy = RefreshPolicy(allow_cache_fallback=True)
        self.provider.fetch_quote.side_effect = MarketDataProviderError("limit")
        batch = self.service.get_many([self.a, self.c])
        item = batch.results[0]
        self.assertTrue(batch.stopped_on_provider_error)
        self.assertEqual(item.quote_result.status, RefreshStatus.CACHE_FALLBACK)
        self.assertEqual(item.quote_result.fallback_reason, RefreshStatus.PROVIDER_ERROR)
        self.assertEqual(batch.remaining_tickers, (self.c,))
        return

    def test_no_data_does_not_stop_and_fundamentals_can_be_separate(self):
        self.provider.fetch_quote.side_effect = [None, QuoteData("SPY", "test", self.now, price=90)]
        batch = self.service.get_many([self.a, self.b])
        self.assertFalse(batch.stopped_on_provider_error)
        self.assertEqual(batch.results[0].quote_result.status, RefreshStatus.NO_DATA)
        self.assertEqual(batch.results[1].quote_result.status, RefreshStatus.REFRESHED)
        batch = self.service.get_many([self.a], include_quote=False, include_fundamentals=True)
        self.assertEqual(batch.results[0].fundamentals_result.status, RefreshStatus.REFRESHED)
        self.assertEqual(self.provider.fetch_quote.call_count, 2)
        return

    def test_validate_entire_input_before_io(self):
        for tickers in ([self.a, "SPY"], [self.a, Ticker("AAPL")]):
            with self.assertRaises((TypeError, ValueError)):
                self.service.get_many(tickers)
        with self.assertRaises(ValueError):
            self.service.get_many([self.a], limit=0)
        with self.assertRaises(ValueError):
            self.service.get_many([self.a], include_quote=False)
        self.assertEqual(self.service.get_many([]).results, ())
        self.provider.fetch_quote.assert_not_called()
        self.assertEqual(self.client.hashes, {})
        return

    def test_cli_explicit_market_refresh_uses_existing_master_and_cache(self):
        self.master.save(self.a)
        self.master.save(self.b)
        self.master.save(self.c)
        self.master.save(Ticker("OLD", SecurityType.STOCK))
        self.provider.fetch_quote.side_effect = lambda t: QuoteData(
            t.symbol, "test", datetime.now(timezone.utc), price=90)
        with TemporaryDirectory() as directory:
            create_sources(Path(directory))
            args = ["--data-dir", directory, "--sync", "--redis-host", "localhost",
                    "--redis-port", "6380", "--market-limit", "1", "--market-source", "my_symbols"]
            with patch("ts.infrastructure.redis_connection.RedisConnection") as connection, \
                    patch("ts.market.yahoo_finance_provider.YahooFinanceProvider", return_value=self.provider):
                connection.return_value.connect.return_value = self.client
                output = StringIO()
                with redirect_stdout(output):
                    main(args)
                    main(args)
                    main(args + ["--market-offset", "1"])
        self.assertIn("AAPL: refreshed", output.getvalue())
        self.assertIn("AAPL: cache_hit", output.getvalue())
        self.assertIn("SPY: refreshed", output.getvalue())
        self.assertEqual(set(self.client.hashes), {"ts:market:quote:AAPL", "ts:market:quote:SPY"})
        self.assertEqual(self.provider.fetch_quote.call_count, 2)
        self.provider.fetch_fundamentals.assert_not_called()
        self.assertIsNotNone(self.master.get("OLD"))
        self.assertEqual(self.client.close.call_count, 3)
        return

    def test_invalid_market_cli_no_connection(self):
        with TemporaryDirectory() as directory:
            create_sources(Path(directory))
            with patch("ts.infrastructure.redis_connection.RedisConnection") as connection:
                for flags in (["--market-limit", "1"], ["--market-offset", "1"],
                              ["--sync", "--redis-host", "localhost", "--redis-port", "6380",
                               "--market-limit", "1", "--market-source", "unknown"]):
                    with redirect_stdout(StringIO()), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                        main(["--data-dir", directory] + flags)
                connection.assert_not_called()
        return


if __name__ == "__main__":
    unittest_main()
