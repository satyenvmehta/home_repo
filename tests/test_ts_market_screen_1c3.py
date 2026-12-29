"""TS1C.3: cache-only retrieval, freshness, generic numeric screening."""

from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main as unittest_main
from unittest.mock import Mock, patch

from test_ts_market_batch_1c1 import CombinedRedis
from test_ts_ticker_universe_1b5 import create_sources
from ts.core.ticker import Ticker, SecurityType
from ts.core.ticker_policy import TickerPolicy
from ts.market.market_data import MarketData, QuoteData, FundamentalsData
from ts.market.market_data_reader import CacheStatus, MarketDataReader, MarketReadPolicy
from ts.market.market_data_screener import MarketMetric as M, MarketDataScreener, ScreenRule, ScreenStatus, metric_value
from ts.market.market_screen_app import main
from ts.market.redis_market_data_repository import RedisMarketDataRepository
from ts.reference.redis_ticker_repository import RedisTickerRepository


class ScreeningTests(TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 28, 15, tzinfo=timezone.utc)
        self.client = CombinedRedis()
        self.repo = RedisMarketDataRepository(self.client)
        self.reader = MarketDataReader(self.repo, clock=lambda: self.now)
        self.screener = MarketDataScreener()
        self.a = Ticker("AAPL", SecurityType.STOCK)
        self.b = Ticker("MSFT", SecurityType.STOCK)
        self.c = Ticker("NVDA", SecurityType.STOCK)
        return

    def save_quote(self, ticker, *, age=0, source="test", **kwargs):
        quote = QuoteData(ticker.symbol, source, self.now - timedelta(minutes=age), **kwargs)
        self.repo.save_quote(quote)
        return

    def save_fundamentals(self, ticker, **kwargs):
        fundamentals = FundamentalsData(ticker.symbol, "test", self.now, **kwargs)
        self.repo.save_fundamentals(fundamentals)
        return

    def test_cache_read_no_writes_and_preserves_master_identity(self):
        self.save_quote(self.a, price=90, previous_close=100)
        self.save_fundamentals(self.a, trailing_pe=12)
        before = list(self.client.transactions)
        result = self.reader.get_many([self.a, self.a, self.b])
        self.assertEqual(len(result), 2)
        self.assertIs(result[0].market_data.ticker, self.a)
        self.assertEqual(result[0].market_data.price, 90)
        self.assertEqual(result[0].quote_status, CacheStatus.FRESH)
        self.assertEqual(result[0].fundamentals_status, CacheStatus.FRESH)
        self.assertEqual(result[1].quote_status, CacheStatus.MISSING)
        self.assertEqual(result[1].fundamentals_status, CacheStatus.MISSING)
        self.assertEqual(self.client.transactions, before)
        return

    def test_stale_quote_does_not_hide_fresh_fundamentals(self):
        self.save_quote(self.a, age=6, price=90)
        self.save_fundamentals(self.a, trailing_pe=12)
        result = self.reader.get(self.a)
        self.assertEqual(result.quote_status, CacheStatus.STALE)
        self.assertEqual(result.cached.price, 90)
        self.assertIsNone(result.market_data.price)
        self.assertEqual(result.market_data.fundamentals.trailing_pe, 12)
        screen = self.screener.screen([result], [ScreenRule(M.TRAILING_PE, maximum=20)])
        self.assertEqual(screen.matches[0].symbol, "AAPL")
        screen = self.screener.screen([result], [ScreenRule(M.PRICE, minimum=1)])
        self.assertEqual(screen.decisions[0].status, ScreenStatus.MISSING_DATA)
        return

    def test_future_source_mismatch_and_observation_policy(self):
        self.save_quote(self.a, age=-1, price=90)
        self.save_quote(self.b, source="different", price=50)
        self.save_quote(self.c, as_of=self.now - timedelta(hours=1), price=80)
        self.reader.policy = MarketReadPolicy(
            expected_source="test", quote_observation_max_age=timedelta(minutes=5))
        statuses = [r.quote_status for r in self.reader.get_many([self.a, self.b, self.c])]
        self.assertEqual(statuses, [CacheStatus.FUTURE, CacheStatus.SOURCE_MISMATCH,
                                    CacheStatus.OBSERVATION_STALE])
        x = Ticker("X", SecurityType.STOCK)
        self.save_quote(x, price=1)
        self.assertEqual(self.reader.get(x).quote_status, CacheStatus.OBSERVATION_UNKNOWN)
        return

    def test_freshness_boundary_and_stale_fundamentals(self):
        self.save_quote(self.a, age=5, price=40)
        self.repo.save_fundamentals(FundamentalsData(self.a.symbol, "test",
                                                    self.now - timedelta(days=8), trailing_pe=10))
        result = self.reader.get(self.a)
        self.assertEqual(result.quote_status, CacheStatus.FRESH)
        self.assertEqual(result.fundamentals_status, CacheStatus.STALE)
        self.assertIsNone(result.market_data.fundamentals)
        return

    def test_rules_derived_metrics_and_precise_sorting(self):
        for ticker, price, volume, cap in ((self.a, 90, 100, 9007199254740992),
                                           (self.b, 80, 200, 9007199254740993),
                                           (self.c, 70, 0, 10)):
            self.save_quote(ticker, price=price, previous_close=100, high_52_week=100,
                            volume=volume, average_volume=100)
            self.save_fundamentals(ticker, market_cap=cap)
        readings = self.reader.get_many([self.c, self.b, self.a])
        rules = [ScreenRule(M.BELOW_52_WEEK_HIGH_PCT, minimum=10),
                 ScreenRule(M.RELATIVE_VOLUME, minimum=1)]
        result = self.screener.screen(readings, rules, sort_by=M.MARKET_CAP, descending=True)
        self.assertEqual([item.symbol for item in result.market_data()], ["MSFT", "AAPL"])
        self.assertEqual(result.decisions[0].status, ScreenStatus.NO_MATCH)
        self.assertEqual(result.decisions[0].outcomes[1].value, 0)
        self.assertEqual(metric_value(result.matches[0], M.DAY_CHANGE_PCT), -20)
        self.assertEqual(metric_value(result.matches[0], M.MARKET_CAP), 9007199254740993)
        return

    def test_unknown_data_and_definite_failure(self):
        self.save_quote(self.a, price=90, previous_close=0, average_volume=0, volume=100)
        read = self.reader.get(self.a)
        self.assertIsNone(metric_value(read.market_data, M.DAY_CHANGE_PCT))
        self.assertIsNone(metric_value(read.market_data, M.RELATIVE_VOLUME))
        rules = [ScreenRule(M.TRAILING_PE, minimum=1), ScreenRule(M.PRICE, maximum=50)]
        result = self.screener.screen([read], rules)
        self.assertEqual(result.decisions[0].status, ScreenStatus.NO_MATCH)
        self.assertIsNone(result.decisions[0].outcomes[0].matched)
        self.assertIs(result.decisions[0].outcomes[1].matched, False)
        return

    def test_sort_missing_last_and_stable_ties(self):
        self.save_quote(self.a, price=90)
        self.save_quote(self.b, price=90)
        self.save_fundamentals(self.c, trailing_pe=10)
        readings = self.reader.get_many([self.c, self.b, self.a])
        for descending in (False, True):
            result = self.screener.screen(readings, sort_by=M.PRICE, descending=descending)
            self.assertEqual([data.symbol for data in result.market_data()], ["AAPL", "MSFT", "NVDA"])
        return

    def test_ineligible_exclusions_and_missing_data(self):
        etf = Ticker("SPY", SecurityType.ETF)
        unknown = Ticker("UNKNOWN")
        self.save_quote(etf, price=50)
        self.save_quote(unknown, price=20)
        self.save_quote(self.a, price=80)
        readings = self.reader.get_many([etf, unknown, self.a, self.b])
        screen = self.screener.screen(readings)
        self.assertEqual([d.status for d in screen.decisions],
                         [ScreenStatus.INELIGIBLE, ScreenStatus.INELIGIBLE,
                          ScreenStatus.MATCH, ScreenStatus.MISSING_DATA])
        custom = MarketDataScreener(TickerPolicy(screener_types={SecurityType.ETF},
                                                 excluded_symbols={"SPY"}))
        self.assertEqual(custom.screen(readings).matches, ())
        return

    def test_validation_before_reader_io_and_rule_errors(self):
        repo = Mock()
        reader = MarketDataReader(repo, clock=lambda: self.now)
        with self.assertRaises(ValueError):
            reader.get_many([self.a, Ticker("AAPL")])
        with self.assertRaises(TypeError):
            reader.get_many([self.a, "ABC"])
        repo.get.assert_not_called()
        with self.assertRaises(ValueError):
            MarketReadPolicy(quote_max_age=timedelta(0))
        for minimum, maximum in ((None, None), (3, 2), (True, 10), (float("nan"), None)):
            with self.assertRaises(ValueError):
                ScreenRule(M.PRICE, minimum, maximum)
        return

    def test_cache_contract_and_errors_visible(self):
        repo = Mock()
        reader = MarketDataReader(repo, clock=lambda: self.now)
        repo.get.return_value = MarketData(self.b)
        with self.assertRaises(ValueError):
            reader.get(self.a)
        repo.get.side_effect = ValueError("bad cache")
        with self.assertRaisesRegex(ValueError, "bad cache"):
            reader.get(self.a)
        return


class ScreenAppTests(TestCase):
    def test_preview_and_invalid_rule_do_not_connect(self):
        with TemporaryDirectory() as directory:
            create_sources(Path(directory))
            with patch("ts.infrastructure.redis_connection.RedisConnection") as connection:
                output = StringIO()
                with redirect_stdout(output):
                    main(["--data-dir", directory, "--source", "my_symbols"])
                self.assertIn("Preview only", output.getvalue())
                with redirect_stdout(StringIO()), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                    main(["--data-dir", directory, "--minimum", "1"])
                connection.assert_not_called()
        return

    def test_actual_repositories_read_only_no_provider_and_missing_master(self):
        client = CombinedRedis()
        master = RedisTickerRepository(client)
        cache = RedisMarketDataRepository(client)
        now = datetime.now(timezone.utc)
        for symbol in ("AAPL", "SPY", "MSFT"):
            master.save(Ticker(symbol, SecurityType.STOCK))
            cache.save_quote(QuoteData(symbol, "test", now, price=50, previous_close=40))
        values = client.values.copy()
        hashes = {key: val.copy() for key, val in client.hashes.items()}
        ttls = client.ttls.copy()
        transactions = list(client.transactions)
        with TemporaryDirectory() as directory:
            create_sources(Path(directory))
            with patch("ts.infrastructure.redis_connection.RedisConnection") as connection, \
                    patch("ts.market.yahoo_finance_provider.YahooFinanceProvider") as provider:
                connection.return_value.connect.return_value = client
                output = StringIO()
                with redirect_stdout(output):
                    main(["--data-dir", directory, "--source", "my_symbols", "--read-cache",
                          "--redis-host", "localhost", "--redis-port", "6380",
                          "--metric", "price", "--minimum", "40", "--sort-by", "price"])
                provider.assert_not_called()
        self.assertIn("Missing from Security Master: 1", output.getvalue())
        self.assertIn("Matching tickers: 2", output.getvalue())
        self.assertNotIn("MSFT\t", output.getvalue())
        self.assertEqual(client.values, values)
        self.assertEqual(client.hashes, hashes)
        self.assertEqual(client.ttls, ttls)
        self.assertEqual(client.transactions, transactions)
        client.close.assert_called_once()
        return


if __name__ == "__main__":
    unittest_main()
