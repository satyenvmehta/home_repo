"""TS1B.5B: typed ticker records and source collections through modern ETL."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

from base_lib import etl as E
from ts.core.ticker import SecurityType, Ticker
from ts.reference.ticker_file_loader import (
    TickerFileError, TickerFileLoader, TickerLoadResult, TickerSource, TickerSourceReport,
)
from ts.reference.ticker_universe import TickerUniverse
from test_ts_ticker_universe_1b5 import create_sources, write_workbook


class TestTypedTickerLoading(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.loader = TickerFileLoader()
        return

    def test_clean_file_needs_only_standard_typed_loader(self):
        path = self.root / "normal.csv"
        path.write_text("Symbol\nAAPL\nMSFT\nAAPL\n", encoding="utf-8")
        loader = E.LoadFile(
            FilePath=path, TargetClass=Ticker, ColumnMap={"Symbol": "symbol"},
        )
        result = loader.run()
        self.assertTrue(result.IsSuccess)
        self.assertEqual([ticker.symbol for ticker in result.ObjectList], ["AAPL", "MSFT", "AAPL"])
        self.assertIsNone(loader.ObjectDataFactory)
        self.assertIsNone(loader.CollectionFactory)
        return

    def test_csv_and_excel_use_standard_loader_and_process_collection(self):
        csv_path = self.root / "input.csv"
        csv_path.write_text("Name,Code\nAlpha, aapl \nBeta,MSFT\nRepeat,AAPL\n", encoding="utf-8")
        excel_path = self.root / "input.xlsx"
        write_workbook(excel_path, [["Name", "Code"], ["Alpha", " aapl "],
                                    ["Beta", "MSFT"], ["Repeat", "AAPL"]])
        original_factory = E.BaseLoad.create_object_from_row
        calls = []
        registered = []

        def observe(load, row):
            calls.append(row.copy())
            result = original_factory(load, row)
            return result

        original_run = E.LoadFile.run

        def observe_run(load):
            registered.append(load)
            result = original_run(load)
            return result

        for path in (csv_path, excel_path):
            with self.subTest(path=path.name):
                original = path.read_bytes()
                source = TickerSource("demo", path, column="Code")
                with patch.object(E.LoadFile, "run", new=observe_run):
                    with patch.object(E.BaseLoad, "create_object_from_row", new=observe):
                        result = self.loader.load([source])
                load = registered[-1]
                self.assertIs(type(load), E.LoadFile)
                self.assertIsInstance(load.FilePath, E.FilePath)
                self.assertEqual(load.FilePath.path, path)
                self.assertIs(load.TargetClass, Ticker)
                # The domain loader must not override generic conversion.
                self.assertIs(type(load).convert_to_objects, E.BaseLoad.convert_to_objects)
                self.assertIsNone(load.CollectionFactory)
                self.assertTrue(result.etl_report.is_successful(strict=True))
                self.assertEqual(result.etl_report.Audits[0].RowCount, 4)
                report = result.reports[0]
                self.assertIsInstance(report, TickerSourceReport)
                self.assertEqual(report.symbols, ("AAPL", "MSFT"))
                self.assertEqual(report.rows_read, 3)
                self.assertEqual(report.duplicates, 1)
                # Generic loading preserves duplicates; TS processes the list later.
                self.assertEqual([t.symbol for t in load.ObjectList], ["AAPL", "MSFT", "AAPL"])
                self.assertIs(load.ObjectList[0], report.tickers[0])
                self.assertTrue(all(ticker.security_type is SecurityType.UNKNOWN for ticker in report.tickers))
                self.assertEqual(path.read_bytes(), original)
        self.assertEqual(calls, [{"symbol": "AAPL"}, {"symbol": "MSFT"}, {"symbol": "AAPL"}] * 2)
        return

    def test_combined_typed_universe_reuses_objects_and_memberships(self):
        create_sources(self.root)
        sources = self.loader.default_sources(self.root)
        result = self.loader.load(sources)
        self.assertEqual(result.universe.size(), 7)
        self.assertIs(type(result.etl_report), E.ETLReport)
        self.assertTrue(result.etl_report.is_successful(strict=True))
        self.assertEqual([a.RowCount for a in result.etl_report.Audits], [3, 3, 5, 4])
        self.assertIn("StepName", result.etl_report.to_audit_df().columns)
        records = result.tickers()
        self.assertEqual([t.symbol for t in records], result.universe.symbols())
        self.assertTrue(all(t.security_type is SecurityType.UNKNOWN for t in records))
        first_per_symbol = {}
        for report in result.reports:
            self.assertEqual([t.symbol for t in report.tickers], list(report.symbols))
            per_source = result.tickers(report.source.name)
            for loaded, original in zip(per_source, report.tickers):
                self.assertIs(loaded, original)
                first_per_symbol.setdefault(original.symbol, original)
        for ticker in records:
            self.assertIs(ticker, first_per_symbol[ticker.symbol])
        with self.assertRaises(KeyError):
            result.tickers("not-a-source")
        return

    def test_valid_empty_input_produces_empty_typed_collection(self):
        path = self.root / "empty.csv"
        for content, has_header in (("Symbol\n", True), ("", False), ("Symbol\n#comment\n", True)):
            path.write_text(content, encoding="utf-8")
            source = TickerSource("empty", path, has_header=has_header)
            loaded = self.loader.load([source])
            self.assertEqual(loaded.tickers(), [])
            self.assertEqual(loaded.reports[0].tickers, ())
            self.assertTrue(loaded.etl_report.is_successful(strict=True))
        return

    def test_invalid_rows_never_reach_ticker_constructor(self):
        path = self.root / "invalid.xlsx"
        write_workbook(path, [["Symbol"], [123], [True], ["#comment"], ["AAPL"], ["AAPL"]])
        source = TickerSource("invalid", path)
        result = self.loader.load([source])
        self.assertTrue(result.etl_report.is_successful(strict=True))
        report = result.reports[0]
        self.assertEqual([t.symbol for t in report.tickers], ["AAPL"])
        self.assertEqual([issue.row_number for issue in report.issues], [2, 3])
        self.assertEqual(report.ignored, 1)
        self.assertEqual(report.duplicates, 1)
        return

    def test_failed_reload_does_not_reuse_previous_source_report(self):
        path = self.root / "data.csv"
        path.write_text("Symbol\nAAPL\n", encoding="utf-8")
        source = TickerSource("data", path)
        good = self.loader.load([source])
        self.assertTrue(good.etl_report.is_successful(strict=True))
        path.write_text("", encoding="utf-8")
        with self.assertRaisesRegex(TickerFileError, "missing expected header"):
            self.loader.load([source])
        self.assertEqual(good.reports[0].tickers[0].symbol, "AAPL")
        path.write_text("Symbol\nMSFT\n", encoding="utf-8")
        updated = self.loader.load([source])
        self.assertEqual(updated.universe.symbols(), ["MSFT"])
        return

    def test_missing_file_fails_entire_load(self):
        path = self.root / "good.csv"
        path.write_text("Symbol\nAAPL\n", encoding="utf-8")
        sources = [TickerSource("good", path), TickerSource("missing", self.root / "missing.csv")]
        with self.assertRaisesRegex(TickerFileError, "missing: could not read"):
            self.loader.load(sources)
        return

    def test_manual_legacy_result_can_still_expose_tickers(self):
        source = TickerSource("legacy", self.root / "unused.csv")
        report = TickerSourceReport(source, 1, ("AAPL",), 0, 0, ())
        result = TickerLoadResult(TickerUniverse({"legacy": ["AAPL"]}), (report,))
        self.assertEqual(result.tickers(), [Ticker("AAPL")])
        return


if __name__ == "__main__":
    unittest.main()
