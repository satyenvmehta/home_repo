"""Regression tests for the Phase 4A ETL foundation."""
from dataclasses import fields
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import sys
import unittest

import pandas as pd
from pandas.testing import assert_frame_equal

from base_lib.core.base_classes import BaseObject
from base_lib.etl.base_etl import (
    BaseETLObject, ETLError, FilePath, LoadResult, TransformResult,
    ExtractResult, ETLContext, StepAudit, ETLReport,
)


class TestETLResults(unittest.TestCase):
    def test_base_inheritance_and_error_message(self):
        error = ETLError("load", "missing file")
        self.assertIsInstance(error, BaseETLObject)
        self.assertIsInstance(error, BaseObject)
        self.assertEqual(str(error), "[load] missing file")
        self.assertEqual(error.to_dict(), {"Step": "load", "Message": "missing file"})
        return

    def test_legacy_fields_and_positional_constructors(self):
        df = pd.DataFrame({"a": [1]})
        load = LoadResult("history", "main", df, df, [1], 1, True)
        transform = TransformResult("aggregate", df, 1, True)
        extract = ExtractResult("save", {"Results": df}, True)
        self.assertIs(load.RawData, df)
        self.assertIs(load.PreparedData, df)
        self.assertEqual(load.ObjectList, [1])
        self.assertEqual(load.RowCount, 1)
        self.assertIs(transform.OutputData, df)
        self.assertIs(extract.Outputs["Results"], df)
        self.assertTrue(load.IsValid)
        self.assertTrue(transform.IsValid)
        self.assertTrue(extract.IsValid)
        self.assertEqual(
            [f.name for f in fields(LoadResult)],
            ["Name", "LoadType", "RawData", "PreparedData", "ObjectList",
             "RowCount", "IsValid", "Errors"],
        )
        return

    def test_result_success_and_legacy_error_behavior(self):
        for result in (LoadResult("load", "main"), TransformResult("transform"),
                       ExtractResult("extract")):
            with self.subTest(result=type(result).__name__):
                self.assertFalse(result.IsValid)
                self.assertFalse(result.HasErrors)
                self.assertFalse(result.IsSuccess)
                result.IsValid = True
                self.assertTrue(result.IsSuccess)
                self.assertIsNone(result.add_error("step", "issue"))
                self.assertTrue(result.HasErrors)
                # Legacy IsValid is manually controlled, even after add_error.
                self.assertTrue(result.IsValid)
                self.assertFalse(result.IsSuccess)
                self.assertEqual(str(result.Errors[0]), "[step] issue")
        return

    def test_opt_in_result_invalidation(self):
        for result in (LoadResult("load", "main", IsValid=True),
                       TransformResult("transform", IsValid=True),
                       ExtractResult("extract", IsValid=True)):
            result.add_error("validate", "invalid data", invalidate=True)
            self.assertFalse(result.IsValid)
            self.assertTrue(result.HasErrors)
            self.assertFalse(result.IsSuccess)
        return

    def test_result_mutable_defaults_are_independent(self):
        factories = (lambda: LoadResult("load", "main"), lambda: TransformResult("transform"),
                     lambda: ExtractResult("extract"))
        for factory in factories:
            first = factory()
            second = factory()
            first.add_error("test", "one")
            self.assertFalse(second.HasErrors)
        first = ExtractResult("x")
        second = ExtractResult("y")
        first.Outputs["a"] = 1
        self.assertEqual(second.Outputs, {})
        return


class TestFilePath(unittest.TestCase):
    def test_file_validation_read_and_metadata(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "data.csv"
            path.write_text("Symbol;Quantity\nA;0\nB;2\n", encoding="utf-8")
            file = FilePath(str(path))
            self.assertIsInstance(file.path, Path)
            self.assertTrue(file.isValid())
            self.assertFalse(file.getDebug())
            actual = file.read_file(sep=";")
            expected = pd.DataFrame({"Symbol": ["A", "B"], "Quantity": [0, 2]})
            assert_frame_equal(actual, expected)
            self.assertEqual(file.get_file_mod_time(), datetime.fromtimestamp(path.stat().st_mtime))
        return

    def test_invalid_paths_and_error_propagation(self):
        with TemporaryDirectory() as directory:
            missing = FilePath(Path(directory) / "missing.csv")
            self.assertFalse(missing.isValid())
            self.assertFalse(FilePath(directory).isValid())
            with self.assertRaises(FileNotFoundError):
                missing.read_file()
            with self.assertRaises(FileNotFoundError):
                missing.get_file_mod_time()
        return


class TestETLContext(unittest.TestCase):
    def test_named_access_returns_original_value(self):
        df = pd.DataFrame({"a": [1]})
        objects = []
        context = ETLContext(
            RefData={"r": df}, MainData={"m": df}, RefObjects={"r": objects},
            MainObjects={"m": objects}, DerivedData={"d": df}, ExtractData={"x": 0},
        )
        self.assertIs(context.get_ref_data("r"), df)
        self.assertIs(context.get_main_data("m"), df)
        self.assertIs(context.get_ref_objects("r"), objects)
        self.assertIs(context.get_main_objects("m"), objects)
        self.assertIs(context.get_derived_data("d"), df)
        self.assertEqual(context.get_extract_data("x"), 0)
        return

    def test_missing_keys_are_not_silently_ignored(self):
        context = ETLContext()
        for reader in (context.get_ref_data, context.get_main_data,
                       context.get_ref_objects, context.get_main_objects,
                       context.get_derived_data, context.get_extract_data):
            with self.assertRaisesRegex(KeyError, "missing"):
                reader("missing")
        return

    def test_context_data_is_independent_and_reset_is_explicit(self):
        first = ETLContext()
        second = ETLContext()
        for name in ("RefData", "MainData", "RefObjects", "MainObjects",
                     "DerivedData", "ExtractData"):
            getattr(first, name)["test"] = "value"
            self.assertEqual(getattr(second, name), {})
        original = first.MainData
        first.TransformedData = pd.DataFrame({"a": [1]})
        self.assertIsNone(first.reset())
        self.assertIs(first.MainData, original)
        for name in ("RefData", "MainData", "RefObjects", "MainObjects",
                     "DerivedData", "ExtractData"):
            self.assertEqual(getattr(first, name), {})
        self.assertIsNone(first.TransformedData)
        return


class TestStepAuditAndReport(unittest.TestCase):
    def test_audit_running_and_completed(self):
        audit = StepAudit("load", StartTs=datetime.now() - timedelta(seconds=1))
        self.assertEqual(audit.Status, "STARTED")
        self.assertIsNone(audit.duration_seconds)
        self.assertIsNone(audit.complete(row_count=10, source="input.csv"))
        self.assertEqual(audit.Status, "SUCCESS")
        self.assertEqual(audit.RowCount, 10)
        self.assertEqual(audit.Details, {"source": "input.csv"})
        self.assertGreaterEqual(audit.duration_seconds, 0)
        return

    def test_audit_aware_timestamps(self):
        audit = StepAudit("load", StartTs=datetime.now(timezone.utc))
        audit.complete("FAILED", 0, reason="bad input")
        self.assertEqual(audit.EndTs.tzinfo, timezone.utc)
        self.assertGreaterEqual(audit.duration_seconds, 0)
        self.assertEqual(audit.Status, "FAILED")
        return

    def test_duration_exact_and_independent_details(self):
        start = datetime(2026, 12, 24, 12, 0)
        audit = StepAudit("load", StartTs=start, EndTs=start + timedelta(seconds=2.5))
        other = StepAudit("other")
        audit.Details["source"] = "data.csv"
        self.assertEqual(audit.duration_seconds, 2.5)
        self.assertEqual(other.Details, {})
        return

    def test_legacy_report_success_preserved(self):
        report = ETLReport("history")
        self.assertTrue(report.IsSuccess)
        self.assertTrue(report.is_success())
        self.assertFalse(report.is_success(strict=True))
        audit = StepAudit("load")
        report.add_audit(audit)
        self.assertTrue(report.IsSuccess)
        self.assertFalse(report.is_success(strict=True))
        audit.complete("FAILED")
        self.assertTrue(report.IsSuccess)
        self.assertFalse(report.is_success(strict=True))
        report.add_error("load", "bad data")
        self.assertTrue(report.HasErrors)
        self.assertFalse(report.IsSuccess)
        return

    def test_strict_success_requires_completed_successful_audits(self):
        report = ETLReport("history")
        first = StepAudit("load")
        second = StepAudit("transform")
        first.complete(row_count=3)
        second.complete(row_count=3)
        report.add_audit(first)
        report.add_audit(second)
        self.assertTrue(report.is_success(strict=True))
        report.add_error("test", "error")
        self.assertFalse(report.is_success(strict=True))
        return

    def test_report_mutable_defaults_and_audit_export(self):
        report = ETLReport("history")
        other = ETLReport("other")
        empty = report.to_audit_df()
        self.assertEqual(
            list(empty.columns),
            ["StepName", "StartTs", "EndTs", "Status", "RowCount", "DurationSeconds", "Details"],
        )
        self.assertTrue(empty.empty)
        audit = StepAudit("load")
        audit.complete(row_count=5, source="input.csv")
        report.add_audit(audit)
        df = report.to_audit_df()
        self.assertEqual(df.loc[0, "StepName"], "load")
        self.assertEqual(df.loc[0, "RowCount"], 5)
        self.assertEqual(df.loc[0, "Details"], {"source": "input.csv"})
        df.loc[0, "Details"]["source"] = "changed"
        self.assertEqual(audit.Details["source"], "input.csv")
        self.assertEqual(other.Audits, [])
        report.add_error("step", "error")
        self.assertEqual(other.Errors, [])
        return


class TestETLCompatibility(unittest.TestCase):
    def test_foundation_imports_without_common_include_or_tp(self):
        command = (
            "import sys; from base_lib.etl.base_etl import LoadResult; "
            "assert 'common_include' not in sys.modules; "
            "assert 'tp' not in sys.modules; "
            "assert LoadResult('x', 'main').Name == 'x'"
        )
        result = subprocess.run([sys.executable, "-c", command], capture_output=True,
                                text=True, timeout=30, check=True)
        self.assertEqual(result.stdout, "")
        return

    def test_original_loader_contract_with_isolated_import_adapter(self):
        # The original base_load.py still imports common_include. Use a minimal
        # adapter in a child process to isolate its dataclass imports until 4B.
        command = """
import sys, types
from dataclasses import dataclass, field
import pandas as pd
adapter = types.ModuleType("common_include")
adapter.dataclass = dataclass
adapter.field = field
sys.modules["common_include"] = adapter
from base_lib.etl.base_load import DataFrameLoad
from base_lib.core.base_classes import BaseObject, BaseInt
@dataclass
class Trade(BaseObject):
    Quantity: BaseInt
loader = DataFrameLoad(Name="trades", RequiredColumns=["Quantity"],
                       TargetClass=Trade, SourceDf=pd.DataFrame({"Quantity": [0, 2]}))
result = loader.run()
assert result.IsValid and result.IsSuccess
assert [row.Quantity.getBase() for row in result.ObjectList] == [0, 2]
assert result.RowCount == 2
failed = DataFrameLoad(Name="bad", RequiredColumns=["Quantity"],
                       SourceDf=pd.DataFrame({"Wrong": [1]})).run()
assert failed.HasErrors and not failed.IsSuccess
"""
        result = subprocess.run([sys.executable, "-c", command], capture_output=True,
                                text=True, timeout=30, check=True)
        self.assertEqual(result.stdout, "")
        return


if __name__ == "__main__":
    unittest.main()
