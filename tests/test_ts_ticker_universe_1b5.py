"""TS1B.5 tests: temporary CSV/Excel files and simulated Redis/provider."""

from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timezone
import io
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from openpyxl import Workbook
from test_ts_redis_ticker_1b1 import FakeRedis
from ts.core.ticker import SecurityType, Ticker
from ts.core.ticker_policy import TickerPolicy
from ts.market.market_data_provider import MarketDataProviderError
from ts.reference.redis_ticker_repository import RedisTickerRepository
from ts.reference.ticker_file_loader import TickerFileError, TickerFileLoader, TickerSource
from ts.reference.ticker_reference_provider import TickerReference
from ts.reference.ticker_universe import TickerUniverse
from ts.reference.ticker_universe_service import (
    ReferenceStatus, TickerUniverseService, main,
)

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 1, 3, tzinfo=timezone.utc)


def write_workbook(path, rows, sheet_name="Sheet1"):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = sheet_name
    for row in rows:
        sheet.append(row)
    workbook.save(path)
    workbook.close()
    return


def create_sources(root):
    write_workbook(root / "sp_500.xlsx", [["Symbol", "Name"], [" aapl ", "Example"], ["MSFT", "Example"]])
    write_workbook(root / "nasd_100.xlsx", [["Ticker"], ["AAPL"], ["NVDA"]])
    (root / "ticker.csv").write_text("Code,Description\nBRK.B,example\nNA,test\n00123,test\nAAPL,test\n",
                                   encoding="utf-8-sig")
    write_workbook(root / "MySymbols.xlsx", [["MySymbol"], ["aapl"], ["SPY"], ["BRK.B"]])
    return


class UniverseTests(unittest.TestCase):
    def test_unique_membership_and_priorities(self):
        raw = {"sp500": [" aapl ", "MSFT", "AAPL"], "mine": ["SPY", "aapl"], "empty": []}
        universe = TickerUniverse(raw)
        raw["sp500"].append("NVDA")
        self.assertEqual(universe.symbols(), ["AAPL", "MSFT", "SPY"])
        self.assertEqual(universe.symbols("sp500"), ["AAPL", "MSFT"])
        self.assertEqual(universe.source_names(), ["sp500", "mine", "empty"])
        self.assertEqual(universe.sources_for(" aapl "), ("sp500", "mine"))
        self.assertEqual(universe.sources_for("ZZZ"), ())
        self.assertEqual(universe.prioritized_symbols(["mine", "sp500"]), ["AAPL", "SPY", "MSFT"])
        self.assertEqual(universe.size("empty"), 0)
        with self.assertRaises(TypeError):
            universe.by_source["new"] = ["TS-DEMO"]
        return

    def test_invalid_membership_and_priority(self):
        with self.assertRaises(TypeError):
            TickerUniverse({"mine": "AAPL"})
        with self.assertRaises(ValueError):
            TickerUniverse({"mine": ["AAPL"], " mine ": ["SPY"]})
        with self.assertRaises(KeyError):
            TickerUniverse({"mine": ["AAPL"]}).prioritized_symbols(["bad"])
        return


class FileLoaderTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.loader = TickerFileLoader()
        return

    def test_all_four_independent_headers_preserve_membership(self):
        create_sources(self.root)
        sources = self.loader.default_sources(self.root)
        original = {source.path: source.path.read_bytes() for source in sources}
        result = self.loader.load(sources)
        self.assertEqual(result.universe.symbols(),
                         ["00123", "AAPL", "BRK.B", "MSFT", "NA", "NVDA", "SPY"])
        self.assertEqual(result.universe.sources_for("AAPL"),
                         ("sp500", "nasdaq100", "ticker_file", "my_symbols"))
        self.assertEqual(result.universe.sources_for("BRK.B"), ("ticker_file", "my_symbols"))
        self.assertEqual(result.issue_count, 0)
        for path, data in original.items():
            self.assertEqual(path.read_bytes(), data)
        return

    def test_csv_named_column_and_repeated_header(self):
        file = self.root / "test.csv"
        file.write_text("Name,Code\nExample, aapl \nAgain,AAPL\nBlank,\nComment,#ignored\nHeader, SYMBOL\n"
                        "Leading,0002\nNA,NA\nMissing\n", encoding="utf-8")
        source = TickerSource("named", file, column="Code")
        result = self.loader.load([source])
        report = result.reports[0]
        self.assertEqual(report.symbols, ("0002", "AAPL", "NA"))
        self.assertEqual(report.duplicates, 1)
        self.assertEqual(report.ignored, 3)
        self.assertEqual(result.issue_count, 1)
        self.assertEqual(report.rows_read, 8)
        self.assertEqual(report.issues[0].row_number, 9)
        return

    def test_excel_named_sheet_and_nontext_cells(self):
        file = self.root / "example.xlsx"
        write_workbook(file, [["Other", "Ticker"], ["One", "BRK.B"], ["Two", 100],
                              ["Three", "0002"], ["Four", True], ["Five", None]], "Watch")
        source = TickerSource("mine", file, column="Ticker", sheet_name="Watch")
        result = self.loader.load([source])
        self.assertEqual(result.universe.symbols(), ["0002", "BRK.B"])
        self.assertEqual(result.issue_count, 2)
        self.assertEqual(result.reports[0].ignored, 1)
        return

    def test_headerless_config_and_duplicate_named_header(self):
        path = self.root / "headerless.csv"
        path.write_text("aapl\nSPY\n", encoding="utf-8")
        result = self.loader.load([TickerSource("mine", path, has_header=False)])
        self.assertEqual(result.universe.symbols(), ["AAPL", "SPY"])
        path.write_text("Code,Code\nAAPL,MSFT\n", encoding="utf-8")
        with self.assertRaises(TickerFileError):
            self.loader.load([TickerSource("mine", path, column="Code")])
        return

    def test_missing_file_sheet_column_and_invalid_config(self):
        create_sources(self.root)
        missing = self.root / "missing.csv"
        with self.assertRaises(TickerFileError):
            self.loader.load([TickerSource("missing", missing)])
        book = self.root / "MySymbols.xlsx"
        with self.assertRaises(TickerFileError):
            self.loader.load([TickerSource("mine", book, sheet_name="missing")])
        with self.assertRaises(TickerFileError):
            self.loader.load([TickerSource("mine", book, column=99)])
        with self.assertRaises(ValueError):
            self.loader.load([TickerSource("same", book), TickerSource("same", book)])
        with self.assertRaises(ValueError):
            TickerSource("mine", book, column="Symbol", has_header=False)
        return

    def test_empty_source_kept_without_deleting_membership(self):
        path = self.root / "empty.csv"
        path.write_text("Symbol\n", encoding="utf-8")
        result = self.loader.load([TickerSource("empty", path)])
        self.assertEqual(result.universe.source_names(), ["empty"])
        self.assertEqual(result.universe.symbols(), [])
        return


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.client = FakeRedis()
        self.master = RedisTickerRepository(self.client, clock=lambda: NOW)
        self.provider = Mock()
        self.provider.fetch_reference.side_effect = self.reference
        self.service = TickerUniverseService(self.master, self.provider)
        return

    def reference(self, ticker):
        result = TickerReference(Ticker(ticker.symbol, SecurityType.STOCK,
                                        name="Example Company", currency="USD"),
                                 "test-provider", NOW)
        return result

    def test_register_all_unique_preserve_legacy_and_inactive_master(self):
        self.master.save(Ticker("OLD", SecurityType.STOCK, "Old"))
        self.master.save(Ticker("AAPL", SecurityType.STOCK, "Known"))
        self.client.values["mrkt:AAPL"] = "legacy"
        self.client.values["ts:market:quote:AAPL"] = "market"
        before = self.master.get_record("AAPL").to_json()
        universe = TickerUniverse({"sp500": ["aapl", "MSFT"], "mine": ["AAPL", "SPY"]})
        result = self.service.sync_security_master(universe)
        self.assertEqual(result.registered_symbols, ("MSFT", "SPY"))
        self.assertEqual(result.reused_symbols, ("AAPL",))
        self.assertEqual(result.registry.symbols(), ["AAPL", "MSFT", "SPY"])
        self.assertEqual(self.master.symbols(), ["AAPL", "MSFT", "OLD", "SPY"])
        self.assertEqual(self.master.get_record("AAPL").to_json(), before)
        self.assertEqual(result.unknown_symbols(), ["MSFT", "SPY"])
        self.assertEqual(result.reference_attempts, 0)
        self.assertEqual(result.symbols_with_status(ReferenceStatus.KNOWN), ["AAPL"])
        self.assertEqual(result.symbols_with_status(ReferenceStatus.DEFERRED), ["MSFT", "SPY"])
        self.assertEqual(self.client.values["mrkt:AAPL"], "legacy")
        self.assertEqual(self.client.values["ts:market:quote:AAPL"], "market")
        self.assertEqual(self.client.expiry, {})
        self.provider.fetch_reference.assert_not_called()
        return

    def test_removal_from_one_source_and_then_all_still_retains_master(self):
        self.service.sync_security_master(TickerUniverse({"a": ["AAPL"], "b": ["AAPL", "SPY"]}))
        result = self.service.sync_security_master(TickerUniverse({"a": [], "b": ["AAPL"]}))
        self.assertEqual(result.registry.symbols(), ["AAPL"])
        self.assertEqual(result.universe.sources_for("AAPL"), ("b",))
        empty = self.service.sync_security_master(TickerUniverse({"a": [], "b": []}))
        self.assertEqual(empty.registry.size(), 0)
        self.assertEqual(self.master.symbols(), ["AAPL", "SPY"])
        return

    def test_priority_and_bounded_lookup_reuses_known(self):
        self.master.save(Ticker("KNOWN", SecurityType.STOCK))
        universe = TickerUniverse({"sp500": ["AAA", "KNOWN", "BBB"], "mine": ["ZZZ", "YYY"]})
        result = self.service.sync_security_master(universe, reference_limit=2, priority_sources=["mine"])
        self.assertEqual(result.reference_attempts, 2)
        self.assertEqual([call.args[0].symbol for call in self.provider.fetch_reference.call_args_list],
                         ["YYY", "ZZZ"])
        self.assertEqual(result.symbols_with_status(ReferenceStatus.RESOLVED), ["YYY", "ZZZ"])
        self.assertEqual(result.unknown_symbols(), ["AAA", "BBB"])
        record = self.master.get_record("YYY")
        self.assertEqual(record.source, "test-provider")
        self.assertEqual(record.last_verified_at, NOW)
        self.assertEqual(record.ticker.security_type, SecurityType.STOCK)
        self.assertEqual([t.symbol for t in result.eligible_tickers(source="mine")], ["YYY", "ZZZ"])
        self.provider.fetch_reference.reset_mock()
        result = self.service.sync_security_master(universe, reference_limit=2, priority_sources=["mine"])
        self.assertEqual(result.symbols_with_status(ReferenceStatus.RESOLVED), ["AAA", "BBB"])
        self.assertEqual(result.unknown_symbols(), [])
        self.assertEqual(self.provider.fetch_reference.call_count, 2)
        self.assertEqual(result.registered_symbols, ())
        return

    def test_skip_reference_keeps_identity_and_allows_later_lookup(self):
        universe = TickerUniverse({"mine": ["AAA", "BBB"]})
        result = self.service.sync_security_master(universe, reference_limit=1,
                                                  skip_reference_symbols=[" aaa "])
        self.assertEqual(result.unknown_symbols(), ["AAA"])
        self.assertEqual(result.symbols_with_status(ReferenceStatus.RESOLVED), ["BBB"])
        self.assertEqual(self.master.symbols(), ["AAA", "BBB"])
        return

    def test_provider_error_stops_lookup_but_all_identities_registered(self):
        self.provider.fetch_reference.side_effect = MarketDataProviderError("rate limited")
        result = self.service.sync_security_master(
            TickerUniverse({"mine": ["AAPL", "MSFT", "SPY"]}), reference_limit=100)
        self.assertEqual(self.master.symbols(), ["AAPL", "MSFT", "SPY"])
        self.assertEqual(result.reference_attempts, 1)
        self.assertEqual(result.symbols_with_status(ReferenceStatus.PROVIDER_ERROR), ["AAPL"])
        self.assertEqual(result.symbols_with_status(ReferenceStatus.DEFERRED), ["MSFT", "SPY"])
        self.assertEqual(result.unknown_symbols(), ["AAPL", "MSFT", "SPY"])
        return

    def test_no_data_continues_and_does_not_erase_unknown(self):
        self.provider.fetch_reference.side_effect = [None, self.reference(Ticker("MSFT"))]
        result = self.service.sync_security_master(TickerUniverse({"mine": ["AAPL", "MSFT"]}),
                                                  reference_limit=2)
        self.assertEqual(result.symbols_with_status(ReferenceStatus.NO_DATA), ["AAPL"])
        self.assertEqual(result.symbols_with_status(ReferenceStatus.RESOLVED), ["MSFT"])
        self.assertIs(self.master.get("AAPL").security_type, SecurityType.UNKNOWN)
        return

    def test_curated_conflict_requires_manual_review(self):
        ticker = Ticker("AAPL", name="Curated Name")
        self.master.save(ticker)
        before = self.master.get_record("AAPL").to_json()
        result = self.service.sync_security_master(TickerUniverse({"mine": ["AAPL"]}), reference_limit=1)
        self.assertEqual(result.symbols_with_status(ReferenceStatus.METADATA_CONFLICT), ["AAPL"])
        self.assertEqual(self.master.get_record("AAPL").to_json(), before)
        return

    def test_missing_provider_metadata_preserves_curated_fields(self):
        self.master.save(Ticker("AAPL", name="Curated"))
        self.provider.fetch_reference.side_effect = None
        self.provider.fetch_reference.return_value = TickerReference(
            Ticker("AAPL", SecurityType.STOCK, currency="USD"), "provider", NOW)
        result = self.service.sync_security_master(TickerUniverse({"mine": ["AAPL"]}), reference_limit=1)
        self.assertEqual(result.registry.get("AAPL").name, "Curated")
        self.assertEqual(result.registry.get("AAPL").currency, "USD")
        self.assertEqual(result.symbols_with_status(ReferenceStatus.RESOLVED), ["AAPL"])
        return

    def test_eligibility_optional_source_excludes_unknown_and_nonstocks(self):
        self.master.save(Ticker("AAPL", SecurityType.STOCK))
        self.master.save(Ticker("SPY", SecurityType.ETF))
        self.master.save(Ticker("FUND", SecurityType.MUTUAL_FUND))
        result = self.service.sync_security_master(TickerUniverse({"mine": ["AAPL", "FUND"],
                                                                 "all": ["SPY", "UNKNOWN"]}))
        self.assertEqual([t.symbol for t in result.eligible_tickers()], ["AAPL", "SPY"])
        self.assertEqual([t.symbol for t in result.eligible_tickers(source="mine")], ["AAPL"])
        self.assertEqual([t.symbol for t in result.eligible_tickers(TickerPolicy(excluded_symbols={"AAPL"}))],
                         ["SPY"])
        return

    def test_invalid_provider_and_configuration_no_silent_overwrite(self):
        universe = TickerUniverse({"mine": ["AAPL"]})
        for limit in (-1, True, 1.5):
            with self.assertRaises(ValueError):
                self.service.sync_security_master(universe, reference_limit=limit)
        with self.assertRaises(ValueError):
            TickerUniverseService(self.master).sync_security_master(universe, reference_limit=1)
        with self.assertRaises(KeyError):
            self.service.sync_security_master(universe, priority_sources=["bad"])
        self.assertEqual(self.master.symbols(), [])
        self.provider.fetch_reference.side_effect = None
        self.provider.fetch_reference.return_value = self.reference(Ticker("MSFT"))
        with self.assertRaises(ValueError):
            self.service.sync_security_master(universe, reference_limit=1)
        self.assertIs(self.master.get("AAPL").security_type, SecurityType.UNKNOWN)
        return


class DemoTests(unittest.TestCase):
    def test_offline_demos(self):
        for module, expected in (
            ("ticker_file_loader", "Loaded symbols:"),
            ("ticker_universe", "Active symbols:"),
            ("ticker_universe_service", "TS-OLD retained in master: True"),
        ):
            result = subprocess.run([sys.executable, "-m", "ts.reference." + module],
                                    cwd=ROOT, capture_output=True, text=True, timeout=45)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(expected, result.stdout)
        return

    def test_preview_does_not_connect_and_sync_requires_target(self):
        with TemporaryDirectory() as directory:
            create_sources(Path(directory))
            output = io.StringIO()
            with patch("ts.infrastructure.redis_connection.RedisConnection") as connection:
                with redirect_stdout(output):
                    main(["--data-dir", directory])
                self.assertIn("Combined unique symbols: 7", output.getvalue())
                self.assertIn("Preview only", output.getvalue())
                with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    main(["--data-dir", directory, "--sync"])
                connection.assert_not_called()
        return

    def test_cli_explicit_sync_all_four_and_default_zero_yahoo(self):
        with TemporaryDirectory() as directory:
            create_sources(Path(directory))
            client = FakeRedis()
            client.close = Mock()
            with patch("ts.infrastructure.redis_connection.RedisConnection") as connection:
                connection.return_value.connect.return_value = client
                with patch("ts.market.yahoo_finance_provider.YahooFinanceProvider") as provider:
                    with redirect_stdout(io.StringIO()):
                        main(["--data-dir", directory, "--sync", "--redis-host", "localhost",
                              "--redis-port", "6380"])
                    provider.assert_not_called()
            master = RedisTickerRepository(client)
            self.assertEqual(master.symbols(), ["00123", "AAPL", "BRK.B", "MSFT", "NA", "NVDA", "SPY"])
            client.close.assert_called_once_with()
        return

    def test_file_error_or_bad_rows_blocks_sync_before_connect(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            create_sources(root)
            args = ["--data-dir", directory, "--sync", "--redis-host", "localhost", "--redis-port", "6380"]
            with patch("ts.infrastructure.redis_connection.RedisConnection") as connection:
                write_workbook(root / "MySymbols.xlsx", [["Ticker"], [123]])
                with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    main(args)
                (root / "ticker.csv").unlink()
                with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    main(args)
                connection.assert_not_called()
        return


if __name__ == "__main__":
    unittest.main()
