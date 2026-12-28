"""TS1B.5A regression: shared ETL raw-row mode preserves ticker reports."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from openpyxl import Workbook
from base_lib import etl as E
from base_lib.etl.base_load import CSVLoad, ExcelLoad
from ts.reference.ticker_file_loader import TickerFileError, TickerFileLoader, TickerSource
from test_ts_ticker_universe_1b5 import create_sources, write_workbook


class RawETLTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        return

    def test_csv_raw_exact_shape_blanks_multiline_and_text(self):
        file = self.root / "raw.csv"
        file.write_bytes('Code,Notes\n00123,a\nNA,b\n\n"MSFT","line one\nline two"\nmissing\n,\n'.encode('utf-8-sig'))
        options = {"encoding": "utf-8-sig", "strict": True}
        result = CSVLoad("raw", FilePath=file, PreserveRawRows=True,
                         ReadCsvKwargs=options).run()
        expected = [("Code", "Notes"), ("00123", "a"), ("NA", "b"), (),
                    ("MSFT", "line one\nline two"), ("missing",), ("", "")]
        self.assertTrue(result.IsSuccess)
        self.assertEqual(result.RawData["RawRow"].tolist(), expected)
        self.assertEqual(result.PreparedData["RawRow"].tolist(), expected)
        self.assertEqual(result.RowCount, len(expected))
        self.assertEqual(options, {"encoding": "utf-8-sig", "strict": True})
        return

    def test_excel_raw_keeps_headers_cell_types_error_and_trailing_rows(self):
        file = self.root / "raw.xlsx"
        workbook = Workbook()
        sheet = workbook.active
        for row in (["Symbol", "Symbol"], ["0002", "NA"], [100, True],
                    ["#N/A", "x"], [None, None]):
            sheet.append(row)
        # A formatted empty cell is included in openpyxl's worksheet extent.
        sheet.cell(row=6, column=2).number_format = "0"
        workbook.save(file)
        workbook.close()
        original = file.read_bytes()
        result = ExcelLoad("raw", FilePath=file, PreserveRawRows=True).run()
        self.assertTrue(result.IsSuccess)
        self.assertEqual(result.RawData["RawRow"].tolist(),
                         [("Symbol", "Symbol"), ("0002", "NA"), (100, True),
                          ("#N/A", "x"), (None, None), (None, None)])
        self.assertIs(type(result.RawData["RawRow"].iloc[2][0]), int)
        self.assertIs(type(result.RawData["RawRow"].iloc[2][1]), bool)
        self.assertEqual(file.read_bytes(), original)
        return

    def test_raw_mode_rejects_table_only_options(self):
        csv = self.root / "data.csv"
        csv.write_text("Symbol\nNA\n")
        xlsx = self.root / "data.xlsx"
        write_workbook(xlsx, [["Symbol"], ["NA"]])
        for load in (CSVLoad("csv", FilePath=csv, PreserveRawRows=True,
                             ReadCsvKwargs={"dtype": str}, CaptureExceptions=True),
                     ExcelLoad("excel", FilePath=xlsx, PreserveRawRows=True,
                               ReadExcelKwargs={"header": None}, CaptureExceptions=True)):
            result = load.run()
            self.assertFalse(result.IsSuccess)
            self.assertEqual(result.Errors[0].Step, "load_raw")
        return

    def test_default_table_mode_unaffected(self):
        csv = self.root / "normal.csv"
        csv.write_text("Symbol,Quantity\nAAPL,2\n")
        xlsx = self.root / "normal.xlsx"
        write_workbook(xlsx, [["Symbol", "Quantity"], ["AAPL", 2]])
        for load in (CSVLoad("csv", FilePath=csv), ExcelLoad("excel", FilePath=xlsx)):
            result = load.run()
            self.assertTrue(result.IsSuccess)
            self.assertEqual(result.PreparedData.columns.tolist(), ["Symbol", "Quantity"])
            self.assertEqual(result.PreparedData["Quantity"].tolist(), [2])
        return

    def test_raw_csv_malformed_quotes_and_empty_record_shapes(self):
        file = self.root / "bad.csv"
        file.write_text('Code\n"AAPL\n')
        result = CSVLoad("bad", FilePath=file, PreserveRawRows=True,
                         CaptureExceptions=True).run()
        self.assertFalse(result.IsSuccess)
        self.assertEqual(result.Errors[0].Step, "load_raw")
        file.write_text("")
        result = CSVLoad("empty", FilePath=file, PreserveRawRows=True).run()
        self.assertTrue(result.IsSuccess)
        self.assertEqual(result.RowCount, 0)
        self.assertEqual(result.PreparedData.columns.tolist(), ["RawRow"])
        return


class TickerETLTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.loader = TickerFileLoader()
        return

    def test_four_sources_use_load_file_with_audits(self):
        create_sources(self.root)
        sources = self.loader.default_sources(self.root)
        registered = []
        original = E.LoadFile.run

        def observe(load):
            registered.append(load)
            result = original(load)
            return result

        with patch.object(E.BaseETL, "run_loads", side_effect=AssertionError("No pipeline needed")), \
                patch.object(E.LoadFile, "run", new=observe):
            result = self.loader.load(sources)
        self.assertEqual(result.universe.size(), 7)
        self.assertTrue(result.etl_report.is_successful(strict=True))
        self.assertEqual([audit.step_name for audit in result.etl_report.audits],
                         ["reference_loads.sp500", "reference_loads.nasdaq100",
                          "reference_loads.ticker_file", "reference_loads.my_symbols"])
        self.assertEqual([audit.row_count for audit in result.etl_report.audits], [3, 3, 5, 4])
        self.assertEqual([report.rows_read for report in result.reports], [2, 2, 4, 3])
        for source, load in zip(sources, registered):
            self.assertTrue(load.PreserveRawRows)
            self.assertIs(type(load), E.LoadFile)
            self.assertEqual(load.FilePath.path, source.path)
        return

    def test_load_source_uses_same_loader_and_ragged_reports(self):
        file = self.root / "ragged.csv"
        file.write_text('Note,Code\nOne,0002\nTwo,NA\nThree\n\nFour,\nFive,NA\n'
                        '"line one\nline two",AAPL\n', encoding="utf-8")
        source = TickerSource("ragged", file, column="Code")
        direct = self.loader.load_source(source)
        combined = self.loader.load([source]).reports[0]
        self.assertEqual(direct, combined)
        self.assertEqual(direct.symbols, ("0002", "AAPL", "NA"))
        self.assertEqual(direct.rows_read, 7)
        self.assertEqual(direct.duplicates, 1)
        self.assertEqual(direct.ignored, 2)
        self.assertEqual(direct.issues[0].row_number, 4)
        self.assertEqual(direct.issues[0].reason, "Missing ticker column")
        return

    def test_excel_invalid_values_and_blank_extent_preserved(self):
        file = self.root / "raw.xlsx"
        workbook = Workbook()
        sheet = workbook.active
        for row in (["Ticker"], ["0002"], ["NA"], [100], [True], ["#N/A"]):
            sheet.append(row)
        sheet.cell(row=7, column=1).number_format = "0"
        workbook.save(file)
        workbook.close()
        result = self.loader.load([TickerSource("raw", file)])
        report = result.reports[0]
        self.assertEqual(report.symbols, ("0002", "NA"))
        self.assertEqual(report.rows_read, 6)
        self.assertEqual(report.ignored, 2)
        self.assertEqual([issue.row_number for issue in report.issues], [4, 5])
        return

    def test_duplicate_worksheet_header_rejected(self):
        file = self.root / "duplicate.xlsx"
        write_workbook(file, [["Symbol", "Symbol"], ["AAPL", "MSFT"]])
        with self.assertRaisesRegex(TickerFileError, "missing or ambiguous"):
            self.loader.load([TickerSource("duplicate", file, column="Symbol")])
        return

    def test_failure_reports_source_instead_of_partial_universe(self):
        good = self.root / "good.csv"
        good.write_text("Symbol\nAAPL\n")
        bad = self.root / "bad.csv"
        bad.write_text('Symbol\n"unclosed\n')
        with self.assertRaisesRegex(TickerFileError, "bad: could not read"):
            self.loader.load([TickerSource("good", good), TickerSource("bad", bad)])
        return

    def test_empty_header_and_headerless_rules_unchanged(self):
        file = self.root / "empty.csv"
        file.write_text("")
        with self.assertRaisesRegex(TickerFileError, "missing expected header"):
            self.loader.load([TickerSource("empty", file)])
        result = self.loader.load([TickerSource("empty", file, has_header=False)])
        self.assertEqual(result.universe.symbols(), [])
        self.assertEqual(result.reports[0].rows_read, 0)
        return


if __name__ == "__main__":
    unittest.main()
