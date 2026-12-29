"""TS1C.5: exercise the entire initialization flow without live I/O."""

from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main as unittest_main
from unittest.mock import Mock, patch

from test_ts_market_batch_1c1 import CombinedRedis
from test_ts_ticker_universe_1b5 import create_sources, write_workbook
from test_ts_yahoo_provider_1b4 import example_info
from ts.core.ticker import Ticker, SecurityType
from ts.market.market_data_service import MarketDataService, RefreshStatus
from ts.market.redis_market_data_repository import RedisMarketDataRepository
from ts.market.yahoo_finance_provider import YahooFinanceProvider, YahooRateLimitError
from ts.reference.redis_ticker_repository import RedisTickerRepository
from ts.reference.ticker_file_loader import TickerFileError
from ts.reference.ticker_universe_service import TickerUniverseService, ReferenceStatus
from ts.ts_initializer import TSInitializer, main


class InitializerTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        create_sources(self.root)
        self.client = CombinedRedis()
        self.master = RedisTickerRepository(self.client)
        self.cache = RedisMarketDataRepository(self.client)
        self.now = datetime(2026, 1, 2, 12, tzinfo=timezone.utc)
        self.info_loader = Mock(side_effect=lambda symbol: dict(example_info(), symbol=symbol))
        self.provider = YahooFinanceProvider(info_loader=self.info_loader,
                                             clock=lambda: self.now, monotonic_clock=lambda: 100.0)
        self.initializer = TSInitializer(TickerUniverseService(self.master, self.provider),
                                         MarketDataService(self.provider, self.cache, clock=lambda: self.now))
        return

    def test_register_all_classify_selected_and_reuse_response(self):
        self.master.save(Ticker("OLD", SecurityType.STOCK))
        result = self.initializer.initialize(self.root, source="my_symbols",
                                             reference_limit=2, market_limit=2)
        self.assertEqual(len(result.sync.registered_symbols), 7)
        self.assertEqual(result.sync.reference_attempts, 2)
        self.assertEqual(result.eligible_count, 2)
        self.assertEqual(len(result.sync.unknown_symbols()), 5)
        self.assertIsNotNone(self.master.get("OLD"))
        self.assertEqual([c.args[0] for c in self.info_loader.call_args_list], ["AAPL", "BRK.B"])
        self.assertEqual(len(result.market_batch.results), 2)
        for item in result.market_batch.results:
            self.assertEqual(item.quote_result.status, RefreshStatus.REFRESHED)
            self.assertEqual(item.fundamentals_result.status, RefreshStatus.REFRESHED)
        second = self.initializer.initialize(self.root, source="my_symbols",
                                             reference_limit=0, market_limit=2)
        self.assertEqual(len(second.sync.reused_symbols), 7)
        self.assertEqual(self.info_loader.call_count, 2)
        for item in second.market_batch.results:
            self.assertEqual(item.quote_result.status, RefreshStatus.CACHE_HIT)
            self.assertEqual(item.fundamentals_result.status, RefreshStatus.CACHE_HIT)
        return

    def test_reference_failure_prevents_market_requests(self):
        self.master.save(Ticker("AAPL", SecurityType.STOCK))
        self.info_loader.side_effect = YahooRateLimitError("limited")
        result = self.initializer.initialize(self.root, source="my_symbols")
        self.assertEqual(result.sync.registry.size(), 7)
        self.assertEqual(result.sync.symbols_with_status(ReferenceStatus.PROVIDER_ERROR), ["BRK.B"])
        self.assertIsNone(result.market_batch)
        self.assertIn("failed", result.market_deferred_reason)
        self.info_loader.assert_called_once_with("BRK.B")
        return

    def test_registration_only_and_offset(self):
        result = self.initializer.initialize(self.root, reference_limit=0, market_limit=0)
        self.assertEqual(len(result.sync.registered_symbols), 7)
        self.info_loader.assert_not_called()
        self.assertIsNone(result.market_batch)
        result = self.initializer.initialize(self.root, source="my_symbols",
                                             reference_limit=3, market_limit=1, market_offset=1)
        self.assertEqual(result.eligible_count, 3)
        self.assertEqual(result.market_batch.results[0].market_data.ticker.symbol, "BRK.B")
        self.assertEqual([t.symbol for t in result.market_batch.remaining_tickers], ["SPY"])
        self.assertEqual(self.info_loader.call_count, 3)
        return

    def test_skip_reference_and_invalid_configuration(self):
        with self.assertRaises(KeyError):
            self.initializer.initialize(self.root, source="unknown")
        with self.assertRaises(ValueError):
            self.initializer.initialize(self.root, market_offset=-1)
        self.assertIsNone(self.master.get("AAPL"))
        result = self.initializer.initialize(self.root, source="my_symbols", reference_limit=1,
                                             market_limit=0, skip_reference_symbols=["aapl"])
        self.info_loader.assert_called_once_with("BRK.B")
        self.assertEqual(result.sync.symbols_with_status(ReferenceStatus.RESOLVED), ["BRK.B"])
        return

    def test_invalid_rows_stop_before_registration(self):
        write_workbook(self.root / "MySymbols.xlsx", [["MySymbol"], [100]])
        with self.assertRaises(TickerFileError):
            self.initializer.initialize(self.root)
        self.assertIsNone(self.master.get("AAPL"))
        self.info_loader.assert_not_called()
        return

    def test_cli_preview_and_live(self):
        self.now = datetime.now(timezone.utc)
        args = ["--data-dir", str(self.root), "--source", "my_symbols",
                "--resolve-limit", "2", "--market-limit", "2"]
        with patch("ts.infrastructure.redis_connection.RedisConnection") as connection, \
             patch("ts.market.yahoo_finance_provider.YahooFinanceProvider", return_value=self.provider) as provider:
            output = StringIO()
            with redirect_stdout(output):
                main(args)
            self.assertIn("Preview only", output.getvalue())
            connection.assert_not_called()
            provider.assert_not_called()
            connection.return_value.connect.return_value = self.client
            with redirect_stdout(output):
                main(args + ["--run", "--redis-host", "localhost", "--redis-port", "6379"])
            provider.assert_called_once()
            self.client.close.assert_called_once()
            self.assertEqual(self.info_loader.call_count, 2)
            self.assertIn("New master identities: 7", output.getvalue())
        return

    def test_cli_reports_partial_failure_and_closes_connection(self):
        self.info_loader.side_effect = YahooRateLimitError("limited")
        with patch("ts.infrastructure.redis_connection.RedisConnection") as connection, \
             patch("ts.market.yahoo_finance_provider.YahooFinanceProvider", return_value=self.provider):
            connection.return_value.connect.return_value = self.client
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()), self.assertRaises(SystemExit) as exc:
                main(["--data-dir", str(self.root), "--run", "--redis-host", "localhost", "--redis-port", "6379"])
            self.assertEqual(exc.exception.code, 1)
            self.client.close.assert_called_once()
            self.info_loader.assert_called_once()
        return


if __name__ == "__main__":
    unittest_main()

