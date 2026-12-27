"""Phase 7A regression tests for the new generic ExcelLoad."""

from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import sys
import unittest

from openpyxl import Workbook
from pandas.testing import assert_frame_equal

from base_lib.common import etllib as E
from base_lib.core.base_classes import BaseObject, BaseString, BaseInt
from base_lib.etl.base_load import BaseLoad, CSVLoad, DataFrameLoad, ExcelLoad
from base_lib.etl.prim_etl import BaseETL, BaseTransform, BaseExtract, TransformResult, ExtractResult


ROOT = Path(__file__).resolve().parent.parent


@dataclass
class PlainRow:
    symbol: str
    quantity: int
    comment: str = "default"


@dataclass
class WrappedRow(BaseObject):
    Symbol: BaseString
    Quantity: BaseInt


class ExcelJoin(BaseTransform):
    def run(self, context):
        df = context.get_main("main").merge(context.get_ref("reference"), on="Symbol")
        result = TransformResult(self.name, df, len(df), True)
        return result


class ExcelSummary(BaseExtract):
    def run(self, context):
        result = ExtractResult(self.name, {"Summary": context.transformed_data.copy()}, True)
        return result


class ExcelLoadTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "test.xlsx"
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "First"
        for row in ([" Ticker ", " Qty "], ["0002", 0], ["NA", 3],
                    [100, 5], [True, 7], [None, 9]):
            sheet.append(row)
        second = workbook.create_sheet("Second")
        for row in (["Symbol", "Quantity"], ["AAPL", 5], ["SPY", 7]):
            second.append(row)
        empty = workbook.create_sheet("Empty")
        empty.append(["Symbol", "Quantity"])
        duplicate = workbook.create_sheet("Duplicate")
        duplicate.append(["Symbol", "Symbol"])
        duplicate.append(["AAPL", "MSFT"])
        workbook.save(self.path)
        workbook.close()
        return

    def test_facade_and_base_class(self):
        self.assertIs(E.ExcelLoad, ExcelLoad)
        self.assertIn("ExcelLoad", E.__all__)
        self.assertIs(E.CSVLoad, CSVLoad)
        self.assertIs(E.DataFrameLoad, DataFrameLoad)
        self.assertTrue(issubclass(ExcelLoad, BaseLoad))
        return

    def test_default_first_sheet_and_preparation_preserves_raw(self):
        original = self.path.read_bytes()
        loader = ExcelLoad("first", FilePath=self.path,
                           ReadExcelKwargs={"dtype": object, "keep_default_na": False})
        result = loader.run()
        self.assertTrue(result.IsSuccess)
        self.assertEqual(result.Name, "first")
        self.assertEqual(result.RowCount, 5)
        self.assertEqual(result.RawData.columns.tolist(), [" Ticker ", " Qty "])
        self.assertEqual(result.PreparedData.columns.tolist(), ["Ticker", "Qty"])
        self.assertEqual(result.PreparedData["Ticker"].tolist(), ["0002", "NA", 100, True, ""])
        self.assertIs(type(result.PreparedData["Ticker"].iloc[2]), int)
        self.assertIs(type(result.PreparedData["Ticker"].iloc[3]), bool)
        self.assertEqual(self.path.read_bytes(), original)
        return

    def test_named_and_indexed_sheet(self):
        by_name = ExcelLoad("named", FilePath=self.path, SheetName="Second").run()
        by_index = ExcelLoad("index", FilePath=self.path, SheetName=1).run()
        self.assertTrue(by_name.IsSuccess)
        self.assertTrue(by_index.IsSuccess)
        assert_frame_equal(by_name.PreparedData, by_index.PreparedData)
        self.assertEqual(by_name.PreparedData["Symbol"].tolist(), ["AAPL", "SPY"])
        return

    def test_read_kwargs_precedence_and_unchanged(self):
        kwargs = {"sheet_name": "Second", "usecols": ["Symbol"], "keep_default_na": False}
        before = kwargs.copy()
        loader = ExcelLoad("override", FilePath=self.path, SheetName=0, ReadExcelKwargs=kwargs)
        result = loader.run()
        self.assertTrue(result.IsSuccess)
        self.assertEqual(result.PreparedData.columns.tolist(), ["Symbol"])
        self.assertEqual(result.PreparedData["Symbol"].tolist(), ["AAPL", "SPY"])
        self.assertEqual(kwargs, before)
        return

    def test_independent_kwargs_defaults(self):
        first = ExcelLoad("first")
        second = ExcelLoad("second")
        first.ReadExcelKwargs["header"] = None
        self.assertEqual(second.ReadExcelKwargs, {})
        return

    def test_headerless_raw_read_for_ticker_loader(self):
        loader = ExcelLoad("raw", FilePath=self.path,
                           ReadExcelKwargs={"header": None, "dtype": object, "keep_default_na": False})
        result = loader.run()
        self.assertTrue(result.IsSuccess)
        self.assertEqual(result.RawData.columns.tolist(), [0, 1])
        self.assertEqual(result.RawData.iloc[0, 0], " Ticker ")
        self.assertEqual(result.RawData.iloc[:, 0].tolist(),
                         [" Ticker ", "0002", "NA", 100, True, ""])
        self.assertEqual(result.PreparedData.columns.tolist(), ["0", "1"])
        return

    def test_raw_duplicate_headers_are_available_for_validation(self):
        loader = ExcelLoad("raw", FilePath=self.path, SheetName="Duplicate",
                           ReadExcelKwargs={"header": None, "dtype": object, "keep_default_na": False})
        result = loader.run()
        self.assertTrue(result.IsSuccess)
        self.assertEqual(result.RawData.iloc[0].tolist(), ["Symbol", "Symbol"])
        return

    def test_mapping_and_plain_dataclass_conversion(self):
        loader = ExcelLoad(
            "plain", FilePath=self.path, SheetName="Second",
            ColumnMap={"Symbol": "symbol", "Quantity": "quantity"},
            RequiredColumns=["symbol", "quantity"], TargetClass=PlainRow,
            UseDataclassDefaults=True,
        )
        result = loader.run()
        self.assertTrue(result.IsSuccess)
        self.assertEqual(result.ObjectList, [PlainRow("AAPL", 5), PlainRow("SPY", 7)])
        self.assertIs(loader.ObjectList, result.ObjectList)
        return

    def test_wrapped_dataclass_conversion(self):
        loader = ExcelLoad("wrapped", FilePath=self.path, SheetName="Second",
                           TargetClass=WrappedRow, RequiredColumns=["Symbol", "Quantity"])
        result = loader.run()
        self.assertTrue(result.IsSuccess)
        self.assertEqual(result.ObjectList[0].Symbol.getBase(), "AAPL")
        self.assertEqual(result.ObjectList[0].Quantity.getBase(), 5)
        return

    def test_required_column_and_mapping_collision(self):
        missing = ExcelLoad("missing", FilePath=self.path, SheetName="Second",
                            RequiredColumns=["Price"]).run()
        self.assertFalse(missing.IsSuccess)
        self.assertEqual(missing.Errors[0].Step, "validate_prepared")
        self.assertIn("Price", missing.Errors[0].Message)
        collision = ExcelLoad("collision", FilePath=self.path, SheetName="Second",
                              ColumnMap={"Quantity": "Symbol"}).run()
        self.assertFalse(collision.IsSuccess)
        self.assertIn("duplicate prepared columns", collision.Errors[0].Message)
        return

    def test_invalid_multi_sheet_options_rejected_and_captured(self):
        for sheet in (None, ["First"], ["First", "Second"], -1, True, ""):
            with self.subTest(sheet=sheet):
                loader = ExcelLoad("one", FilePath=self.path, SheetName=sheet,
                                   CaptureExceptions=True)
                result = loader.run()
                self.assertFalse(result.IsSuccess)
                self.assertEqual(result.Errors[0].Step, "load_raw")
                self.assertIn("select one Excel sheet", result.Errors[0].Message)
        # The override is validated too; it is not silently ignored.
        result = ExcelLoad("override", FilePath=self.path, ReadExcelKwargs={"sheet_name": None},
                           CaptureExceptions=True).run()
        self.assertFalse(result.IsSuccess)
        return

    def test_missing_file_and_missing_sheet_error_capture(self):
        missing_file = ExcelLoad("missing_file", FilePath=self.path.parent / "missing.xlsx",
                                 CaptureExceptions=True).run()
        missing_sheet = ExcelLoad("missing_sheet", FilePath=self.path, SheetName="Missing",
                                  CaptureExceptions=True).run()
        for result in (missing_file, missing_sheet):
            self.assertFalse(result.IsSuccess)
            self.assertEqual(result.Errors[0].Step, "load_raw")
        with self.assertRaises(FileNotFoundError):
            ExcelLoad("missing", FilePath=self.path.parent / "missing.xlsx").run()
        return

    def test_empty_sheet_behavior_unchanged(self):
        plain = ExcelLoad("empty", FilePath=self.path, SheetName="Empty").run()
        typed = ExcelLoad("empty_typed", FilePath=self.path, SheetName="Empty",
                          TargetClass=WrappedRow).run()
        self.assertTrue(plain.IsSuccess)
        self.assertEqual(plain.RowCount, 0)
        self.assertFalse(typed.IsSuccess)
        self.assertEqual(typed.Errors[0].Step, "validate_objects")
        return

    def test_base_etl_ref_and_main_loads_with_audits(self):
        pipeline = BaseETL("excel-pipeline")
        ref = ExcelLoad("reference", FilePath=self.path, SheetName="Second",
                        RequiredColumns=["Symbol", "Quantity"])
        main = ExcelLoad("main", FilePath=self.path, SheetName="Second",
                         TargetClass=WrappedRow)
        pipeline.add_ref_load(ref)
        pipeline.add_main_load(main)
        pipeline.set_transformer(ExcelJoin("join"))
        pipeline.set_extractor(ExcelSummary("summary"))
        context = pipeline.run()
        self.assertTrue(pipeline.report.is_successful(strict=True))
        self.assertEqual(context.get_ref("reference")["Symbol"].tolist(), ["AAPL", "SPY"])
        self.assertEqual(context.main_objects["main"][0].Symbol.getBase(), "AAPL")
        self.assertEqual([audit.row_count for audit in pipeline.report.audits], [2, 2, 2, 0])
        self.assertEqual(context.extract_data["Summary"]["Symbol"].tolist(), ["AAPL", "SPY"])
        return


class DemoTests(unittest.TestCase):
    def test_module_main_offline(self):
        result = subprocess.run([sys.executable, "-m", "base_lib.etl.base_load"], cwd=ROOT,
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("ExcelLoad success: True", result.stdout)
        self.assertIn("Loaded symbols: ['0002', 'NA']", result.stdout)
        return

    def test_import_no_tp_legacy_or_excel_writer(self):
        code = """
import sys
from base_lib.common import etllib
from base_lib.etl.base_load import ExcelLoad
assert etllib.ExcelLoad is ExcelLoad
assert 'tp' not in sys.modules
assert 'common_include' not in sys.modules
assert 'base_lib.core.files_include' not in sys.modules
assert 'base_lib.excel_utils.excel_creator' not in sys.modules
"""
        result = subprocess.run([sys.executable, "-c", code], cwd=ROOT,
                                capture_output=True, text=True, timeout=45)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        return


if __name__ == "__main__":
    unittest.main()
