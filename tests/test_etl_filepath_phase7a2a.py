"""Offline FilePath and standalone ETL demo regression tests."""

from contextlib import redirect_stdout
from io import BytesIO, StringIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import pandas as pd
from pandas.testing import assert_frame_equal

from base_lib import etl as E
from base_lib.etl import base_extract, base_transform, etl_models


class TestFilePath(unittest.TestCase):
    def test_path_protocol_and_file_metadata(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "input.csv"
            path.write_bytes(b"Symbol,Quantity\nAAPL,2\n")
            file = E.FilePath(str(path))
            self.assertTrue(file.isValid())
            self.assertEqual(file.require_file(), path)
            self.assertEqual(os.fspath(file), str(path))
            self.assertEqual(file.get_file_size(), path.stat().st_size)
            with open(file, "rb") as handle:
                self.assertEqual(handle.read(), path.read_bytes())
            assert_frame_equal(file.read_file(), pd.read_csv(path))
        return

    def test_csv_wrapper_normal_and_raw_modes(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "input.csv"
            path.write_bytes(b"Symbol,Quantity\nAAPL,2\n")
            file = E.FilePath(path)
            loader = E.CSVLoad("trades", FilePath=file)
            result = loader.run()
            self.assertTrue(result.IsSuccess)
            assert_frame_equal(result.PreparedData, pd.read_csv(path))
            self.assertIs(loader.FilePath, file)
            raw = E.CSVLoad("raw", FilePath=file, PreserveRawRows=True).run()
            self.assertTrue(raw.IsSuccess)
            self.assertEqual(raw.PreparedData["RawRow"].tolist(), [("Symbol", "Quantity"), ("AAPL", "2")])
        return

    def test_excel_wrapper_normal_and_raw_modes(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "input.xlsx"
            df = pd.DataFrame({"Symbol": ["AAPL"], "Quantity": [2]})
            df.to_excel(path, sheet_name="Trades", index=False)
            file = E.FilePath(path)
            loader = E.ExcelLoad("trades", FilePath=file, SheetName="Trades")
            result = loader.run()
            self.assertTrue(result.IsSuccess)
            assert_frame_equal(result.PreparedData, df)
            raw = E.ExcelLoad("raw", FilePath=file, SheetName="Trades", PreserveRawRows=True).run()
            self.assertTrue(raw.IsSuccess)
            self.assertEqual(raw.PreparedData["RawRow"].tolist(), [("Symbol", "Quantity"), ("AAPL", 2)])
        return

    def test_missing_wrapper_respects_capture_policy(self):
        with TemporaryDirectory() as directory:
            for load_type, suffix in ((E.CSVLoad, ".csv"), (E.ExcelLoad, ".xlsx")):
                file = E.FilePath(Path(directory) / ("missing" + suffix))
                self.assertFalse(file.isValid())
                with self.assertRaises(FileNotFoundError):
                    load_type("missing", FilePath=file).run()
                for preserve in (False, True):
                    result = load_type("missing", FilePath=file, CaptureExceptions=True,
                                       PreserveRawRows=preserve).run()
                    self.assertFalse(result.IsSuccess)
                    self.assertEqual(result.Errors[0].Step, "load_raw")
                    self.assertIn("FileNotFoundError", result.Errors[0].Message)
        return

    def test_directory_wrapper_is_rejected(self):
        with TemporaryDirectory() as directory:
            file = E.FilePath(directory)
            self.assertFalse(file.isValid())
            with self.assertRaises(IsADirectoryError):
                file.require_file()
            with self.assertRaises(IsADirectoryError):
                E.CSVLoad("directory", FilePath=file).run()
        return

    def test_existing_native_paths_and_buffers_are_unchanged(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "trades.csv"
            source = "Symbol,Quantity\nAAPL,2\n"
            path.write_text(source, encoding="utf-8")
            expected = pd.read_csv(path)
            for value in (str(path), path, StringIO(source)):
                result = E.CSVLoad("trades", FilePath=value).run()
                assert_frame_equal(result.PreparedData, expected)
            stream = BytesIO()
            expected.to_excel(stream, index=False)
            stream.seek(0)
            result = E.ExcelLoad("trades", FilePath=stream).run()
            assert_frame_equal(result.PreparedData, expected)
        return


class TestStandaloneExamples(unittest.TestCase):
    def test_each_new_module_demo(self):
        for module, expected in ((etl_models, "Audit success: True"),
                                 (base_transform, "Transform success: True"),
                                 (base_extract, "Extract success: True")):
            with self.subTest(module=module.__name__):
                output = StringIO()
                with redirect_stdout(output):
                    module.main()
                self.assertIn(expected, output.getvalue())
        return


if __name__ == "__main__":
    unittest.main()
