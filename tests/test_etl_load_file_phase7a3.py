"""Phase 7A.3: one typed file loading interface for multiple formats."""

from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pandas as pd
from openpyxl import Workbook

from base_lib import etl as E


@dataclass
class Record:
    symbol: str
    quantity: int = 1


class LoadFileTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.csv = self.root / "records.CSV"
        self.csv.write_text("symbol\nAAPL\nMSFT\n", encoding="utf-8")
        self.excel = self.root / "records.xlsx"
        workbook = Workbook()
        workbook.active.title = "Other"
        sheet = workbook.create_sheet("Records")
        sheet.append(["symbol"])
        sheet.append(["AAPL"])
        sheet.append(["MSFT"])
        workbook.save(self.excel)
        workbook.close()
        return

    def test_mixed_files_use_same_interface(self):
        records = []
        for path in (self.csv, self.excel):
            loader = E.LoadFile(FilePath=path, TargetClass=Record,
                                SheetName="Records")
            result = loader.run()
            self.assertTrue(result.IsSuccess)
            self.assertIs(loader.ObjectList, result.ObjectList)
            self.assertEqual(loader.Name, path.stem)
            self.assertEqual(loader.Audit.Status, "SUCCESS")
            self.assertEqual(loader.Audit.RowCount, 2)
            records.extend(result.ObjectList)
        self.assertEqual(records, [Record("AAPL"), Record("MSFT")] * 2)
        return

    def test_reader_dispatch_and_options(self):
        for path, cls in ((self.csv, E.CSVLoad), (self.excel, E.ExcelLoad)):
            data = pd.DataFrame({"Symbol": ["0002"]})
            options = {"dtype": str}
            with patch.object(cls, "load_raw", autospec=True, return_value=data) as read:
                loader = E.LoadFile(FilePath=E.FilePath(path), Name="demo",
                                    TargetClass=Record, ColumnMap={"Symbol": "symbol"},
                                    ReadOptions=options)
                result = loader.run()
            reader = read.call_args.args[0]
            self.assertEqual(reader.FilePath.path, path)
            self.assertEqual(result.ObjectList, [Record("0002")])
            self.assertEqual(options, {"dtype": str})
        return

    def test_legacy_xls_dispatch_to_excel(self):
        path = self.root / "legacy.xls"
        with patch.object(E.ExcelLoad, "load_raw", return_value=pd.DataFrame({"symbol": ["MSFT"]})):
            result = E.LoadFile(FilePath=path, TargetClass=Record).run()
        self.assertEqual(result.ObjectList, [Record("MSFT")])
        with self.assertRaisesRegex(ValueError, "Raw-row Excel mode"):
            E.LoadFile(FilePath=path, PreserveRawRows=True).run()
        return

    def test_csv_options_and_source_string(self):
        path = self.root / "mapped.csv"
        path.write_text("Symbol;Quantity\nNA;5\n")
        loader = E.LoadFile(FilePath=str(path), TargetClass=Record,
                            ColumnMap={"Symbol": "symbol", "Quantity": "quantity"},
                            ReadOptions={"sep": ";", "keep_default_na": False})
        result = loader.run()
        self.assertEqual(result.ObjectList, [Record("NA", 5)])
        return

    def test_capture_errors_and_audit(self):
        loader = E.LoadFile(FilePath=self.root / "unknown.json", CaptureExceptions=True)
        result = loader.run()
        self.assertFalse(result.IsSuccess)
        self.assertEqual(result.Errors[0].Step, "load_raw")
        self.assertIn("Unsupported file extension", result.Errors[0].Message)
        self.assertEqual(loader.Audit.Status, "FAILED")
        return

    def test_missing_file_raises(self):
        loader = E.LoadFile(FilePath=self.root / "missing.csv")
        with self.assertRaises(FileNotFoundError):
            loader.run()
        self.assertEqual(loader.Audit.Status, "FAILED")
        return

    def test_validation_error_audit(self):
        loader = E.LoadFile(FilePath=self.csv, RequiredColumns=["missing"])
        result = loader.run()
        self.assertFalse(result.IsSuccess)
        self.assertEqual(loader.Audit.Status, "FAILED")
        return

    def test_compatible_with_pipeline(self):
        pipeline = E.BaseETL("compatibility")
        loader = E.LoadFile(FilePath=self.csv, TargetClass=Record)
        pipeline.add_ref_load(loader)
        pipeline.run_loads()
        self.assertEqual(pipeline.context.ref_objects["records"],
                         [Record("AAPL"), Record("MSFT")])
        self.assertEqual(loader.Audit.StepName, "reference_loads.records")
        return

    def test_collection_factory_still_available(self):
        loader = E.LoadFile(FilePath=self.csv, TargetClass=Record, CollectionFactory=tuple)
        result = loader.run()
        self.assertTrue(result.IsSuccess)
        self.assertEqual(result.OutputObject, (Record("AAPL"), Record("MSFT")))
        return

    def test_no_target_class_returns_dataframe(self):
        result = E.LoadFile(FilePath=self.csv).run()
        self.assertTrue(result.IsSuccess)
        self.assertIsNone(result.ObjectList)
        self.assertEqual(result.PreparedData["symbol"].tolist(), ["AAPL", "MSFT"])
        return


if __name__ == "__main__":
    unittest.main()
