"""Phase 4B data-loader regression tests."""
from dataclasses import InitVar, dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import ClassVar
import subprocess
import sys
import unittest

import pandas as pd
from pandas.testing import assert_frame_equal

from base_lib.core.base_classes import BaseInt, BaseFloat, BaseObject, BaseString
from base_lib.etl.base_load import BaseLoad, CSVLoad, DataFrameLoad


@dataclass
class Trade(BaseObject):
    Symbol: BaseString
    Quantity: BaseInt
    Price: BaseFloat
    Comment: BaseString = field(default_factory=lambda: BaseString("default"))


@dataclass
class PlainRecord:
    value: int
    label: str = "default"
    calculated: int = field(init=False, default=7)
    category: ClassVar[str] = "record"


@dataclass
class InitRecord:
    value: int
    factor: InitVar[int]
    calculated: int = field(init=False)

    def __post_init__(self, factor):
        self.calculated = self.value * factor
        return


@dataclass
class CustomFactory(BaseObject):
    value: int
    label: str = "default"
    seen: dict = field(init=False, default_factory=dict)

    @classmethod
    def from_dict(cls, d):
        obj = cls(value=d["value"], label=d.get("label", "default"))
        obj.seen = d.copy()
        return obj


@dataclass
class StrictRecord:
    value: int

    def __post_init__(self):
        if not isinstance(self.value, int):
            raise ValueError("integer required")
        return


class TestLegacyCompatibility(unittest.TestCase):
    def test_positional_dataframe_constructor(self):
        source = pd.DataFrame({"a": [1]})
        loader = DataFrameLoad("test", ["a"], "ref", None, None, source)
        result = loader.run()
        self.assertTrue(result.IsSuccess)
        self.assertEqual(result.Name, "test")
        self.assertEqual(result.LoadType, "ref")
        self.assertEqual(result.RowCount, 1)
        assert_frame_equal(result.PreparedData, source)
        return

    def test_positional_csv_constructor(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "data.csv"
            path.write_text("a;b\n1;2\n", encoding="utf-8")
            loader = CSVLoad("test", ["a"], "main", None, None, path, ";", {})
            result = loader.run()
            self.assertTrue(result.IsSuccess)
            self.assertEqual(result.PreparedData["b"].tolist(), [2])
        return

    def test_module_has_no_tp_dependency(self):
        command = (
            "import sys; from base_lib.etl.base_load import CSVLoad, DataFrameLoad; "
            "assert 'common_include' not in sys.modules; assert 'tp' not in sys.modules"
        )
        result = subprocess.run([sys.executable, "-c", command], capture_output=True,
                                text=True, timeout=30, check=True)
        self.assertEqual(result.stdout, "")
        return

    def test_default_mutable_fields_independent(self):
        first = DataFrameLoad("first")
        second = DataFrameLoad("second")
        first.RequiredColumns.append("a")
        first.ColumnMap["a"] = "A"
        self.assertEqual(second.RequiredColumns, [])
        self.assertEqual(second.ColumnMap, {})
        return

    def test_empty_source_legacy_policy(self):
        source = pd.DataFrame({"value": []})
        plain = DataFrameLoad("empty", SourceDf=source)
        result = plain.run()
        self.assertTrue(result.IsSuccess)
        self.assertEqual(result.RowCount, 0)
        typed = DataFrameLoad("empty", TargetClass=PlainRecord, SourceDf=source)
        failed = typed.run()
        self.assertTrue(failed.HasErrors)
        self.assertEqual(failed.Errors[0].Step, "validate_objects")
        return


class TestMappingAndValidation(unittest.TestCase):
    def test_mapping_after_trimming_before_validation(self):
        source = pd.DataFrame({" Ticker ": ["A"], " Qty ": [0], " Price ": [2.5]})
        loader = DataFrameLoad(
            Name="trade", SourceDf=source, TargetClass=Trade,
            RequiredColumns=["Symbol", "Quantity", "Price"],
            ColumnMap={"Ticker": "Symbol", "Qty": "Quantity"},
        )
        result = loader.run()
        self.assertTrue(result.IsSuccess)
        self.assertEqual(result.PreparedData.columns.tolist(), ["Symbol", "Quantity", "Price"])
        self.assertEqual(result.ObjectList[0].Symbol.getBase(), "A")
        self.assertEqual(result.ObjectList[0].Quantity.getBase(), 0)
        self.assertEqual(result.ObjectList[0].Price.getBase(), 2.5)
        self.assertEqual(source.columns.tolist(), [" Ticker ", " Qty ", " Price "])
        self.assertEqual(result.RawData.columns.tolist(), source.columns.tolist())
        return

    def test_missing_required_mapped_column(self):
        loader = DataFrameLoad(
            "missing", RequiredColumns=["Symbol", "Price"],
            SourceDf=pd.DataFrame({"Ticker": ["A"]}), ColumnMap={"Ticker": "Symbol"},
        )
        result = loader.run()
        self.assertFalse(result.IsValid)
        self.assertTrue(result.HasErrors)
        self.assertEqual(result.Errors[0].Step, "validate_prepared")
        self.assertIn("Price", result.Errors[0].Message)
        self.assertIsNone(result.PreparedData)
        return

    def test_mapping_collision_rejected(self):
        source = pd.DataFrame({"Ticker": ["A"], "Symbol": ["B"]})
        result = DataFrameLoad("collision", SourceDf=source,
                               ColumnMap={"Ticker": "Symbol"}).run()
        self.assertFalse(result.IsSuccess)
        self.assertIn("duplicate prepared columns", result.Errors[0].Message)
        return

    def test_duplicate_headers_opt_in_without_mapping(self):
        source = pd.DataFrame([[1, 2]], columns=["a ", "a"])
        legacy = DataFrameLoad("legacy", SourceDf=source).run()
        strict = DataFrameLoad("strict", SourceDf=source,
                               RejectDuplicateColumns=True).run()
        self.assertTrue(legacy.IsSuccess)
        self.assertFalse(strict.IsSuccess)
        self.assertIn("duplicate prepared columns", strict.Errors[0].Message)
        return

    def test_missing_source_and_bad_prepared_type(self):
        result = DataFrameLoad("missing").run()
        self.assertTrue(result.HasErrors)
        self.assertEqual(result.Errors[0].Step, "validate_raw")

        @dataclass
        class InvalidPrepared(DataFrameLoad):
            def create_prepared(self, raw_data):
                return ["not", "a", "frame"]

        result = InvalidPrepared("bad", SourceDf=pd.DataFrame({"a": [1]})).run()
        self.assertTrue(result.HasErrors)
        self.assertEqual(result.Errors[0].Step, "validate_prepared")
        return

    def test_custom_loader_mapping_is_supported(self):
        @dataclass
        class CustomLoader(BaseLoad):
            def load_raw(self):
                result = pd.DataFrame({"raw": [4]})
                return result

            def create_prepared(self, raw_data):
                return raw_data

        result = CustomLoader("custom", RequiredColumns=["value"],
                              ColumnMap={"raw": "value"}).run()
        self.assertTrue(result.IsSuccess)
        self.assertEqual(result.PreparedData["value"].tolist(), [4])
        return


class TestDataclassConversion(unittest.TestCase):
    def test_default_behavior_and_opt_in_defaults(self):
        source = pd.DataFrame({"Symbol": ["A"], "Quantity": [0], "Price": [2.5]})
        legacy = DataFrameLoad("legacy", TargetClass=Trade, SourceDf=source).run()
        using_defaults = DataFrameLoad("defaults", TargetClass=Trade, SourceDf=source,
                                      UseDataclassDefaults=True).run()
        self.assertIsNone(legacy.ObjectList[0].Comment)
        self.assertEqual(using_defaults.ObjectList[0].Comment.getBase(), "default")
        return

    def test_explicit_missing_value_does_not_use_default(self):
        source = pd.DataFrame({
            "Symbol": ["A"], "Quantity": [0], "Price": [2.5], "Comment": [pd.NA]
        })
        result = DataFrameLoad("defaults", TargetClass=Trade, SourceDf=source,
                               UseDataclassDefaults=True).run()
        self.assertTrue(result.IsSuccess)
        self.assertIsNone(result.ObjectList[0].Comment)
        return

    def test_plain_dataclass_excludes_non_init_and_class_variables(self):
        result = DataFrameLoad(
            "plain", TargetClass=PlainRecord, UseDataclassDefaults=True,
            SourceDf=pd.DataFrame({"value": [1], "calculated": [99], "category": ["oops"]}),
        ).run()
        self.assertTrue(result.IsSuccess)
        obj = result.ObjectList[0]
        self.assertEqual(obj.value, 1)
        self.assertEqual(obj.label, "default")
        self.assertEqual(obj.calculated, 7)
        self.assertEqual(obj.category, "record")
        return

    def test_plain_dataclass_initvar_preserved(self):
        result = DataFrameLoad(
            "plain", TargetClass=InitRecord,
            SourceDf=pd.DataFrame({"value": [3], "factor": [2]}),
        ).run()
        self.assertTrue(result.IsSuccess)
        self.assertEqual(result.ObjectList[0].calculated, 6)
        return

    def test_custom_factory_receives_original_keys_and_values(self):
        source = pd.DataFrame({"value": [10]})
        result = DataFrameLoad("custom", TargetClass=CustomFactory, SourceDf=source).run()
        self.assertTrue(result.IsSuccess)
        self.assertEqual(result.ObjectList[0].seen, {"value": 10, "label": None, "seen": None})
        return

    def test_row_errors_include_original_dataframe_index(self):
        source = pd.DataFrame({"value": [1, "invalid", "bad"]}, index=["ok", "rowA", "rowB"])
        result = DataFrameLoad("strict", TargetClass=StrictRecord, SourceDf=source).run()
        self.assertFalse(result.IsValid)
        self.assertEqual(len(result.Errors), 2)
        self.assertIn("row 1 conversion failed", result.Errors[0].Message)
        self.assertIn("source index='rowA'", result.Errors[0].Message)
        self.assertIn("source index='rowB'", result.Errors[1].Message)
        # Preserve the original all-or-nothing result contract.
        self.assertIsNone(result.ObjectList)
        self.assertIsNone(result.PreparedData)
        return

    def test_nonscalar_values_and_falsy_values_preserved(self):
        loader = DataFrameLoad("normalize")
        for value in (0, False, "", [1, 2], {"a": 1}, [float("nan")]):
            self.assertIs(loader.normalize_row_value(value), value)
        for value in (None, pd.NA, pd.NaT, float("nan")):
            self.assertIsNone(loader.normalize_row_value(value))
        return


class TestCSVAndReruns(unittest.TestCase):
    def test_csv_sep_options_take_precedence_and_do_not_mutate(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "data.csv"
            path.write_text("Ticker;Qty\nA;0\nB;2\n", encoding="utf-8")
            for kwargs in ({"sep": ";"}, {"delimiter": ";"}):
                loader = CSVLoad("csv", FilePath=path, fld_sep=",",
                                 ReadCsvKwargs=kwargs, ColumnMap={"Ticker": "Symbol"})
                result = loader.run()
                self.assertTrue(result.IsSuccess)
                self.assertEqual(result.PreparedData["Qty"].tolist(), [0, 2])
                self.assertEqual(result.PreparedData["Symbol"].tolist(), ["A", "B"])
                self.assertEqual(len(kwargs), 1)
        return

    def test_csv_default_separator_does_not_mutate_caller_options(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "data.csv"
            path.write_text("a;b\n1;2\n", encoding="utf-8")
            kwargs = {"dtype": {"a": "string"}}
            loader = CSVLoad("csv", FilePath=path, fld_sep=";", ReadCsvKwargs=kwargs)
            result = loader.run()
            self.assertEqual(result.PreparedData["a"].tolist(), ["1"])
            self.assertNotIn("sep", kwargs)
        return

    def test_missing_file_default_raises_and_opt_in_captures(self):
        with TemporaryDirectory() as d:
            missing = Path(d) / "missing.csv"
            loader = CSVLoad("csv", FilePath=missing)
            with self.assertRaises(FileNotFoundError):
                loader.run()
            loader.CaptureExceptions = True
            result = loader.run()
            self.assertFalse(result.IsSuccess)
            self.assertEqual(result.Errors[0].Step, "load_raw")
            self.assertIn("FileNotFoundError", result.Errors[0].Message)
        return

    def test_capture_custom_prepare_failure(self):
        @dataclass
        class BadPrepare(DataFrameLoad):
            def create_prepared(self, raw_data):
                raise ValueError("bad preparation")

        loader = BadPrepare("bad", SourceDf=pd.DataFrame({"a": [1]}))
        with self.assertRaisesRegex(ValueError, "bad preparation"):
            loader.run()
        loader.CaptureExceptions = True
        result = loader.run()
        self.assertFalse(result.IsValid)
        self.assertEqual(result.Errors[0].Step, "create_prepared")
        self.assertIn("ValueError", result.Errors[0].Message)
        return

    def test_capture_does_not_swallow_control_flow(self):
        @dataclass
        class Interrupted(DataFrameLoad):
            def load_raw(self):
                raise KeyboardInterrupt()

        loader = Interrupted("interrupt", CaptureExceptions=True)
        with self.assertRaises(KeyboardInterrupt):
            loader.run()
        return

    def test_rerun_legacy_previous_objects_and_opt_in_clear(self):
        for clear in (False, True):
            loader = DataFrameLoad(
                "rerun", RequiredColumns=["value"], TargetClass=PlainRecord,
                SourceDf=pd.DataFrame({"value": [2]}), ClearObjectListOnRun=clear,
            )
            first = loader.run()
            self.assertTrue(first.IsSuccess)
            previous = loader.ObjectList
            loader.SourceDf = pd.DataFrame({"wrong": [3]})
            failed = loader.run()
            self.assertFalse(failed.IsSuccess)
            self.assertIsNone(failed.ObjectList)
            if clear:
                self.assertIsNone(loader.ObjectList)
            else:
                self.assertIs(loader.ObjectList, previous)
            loader.SourceDf = pd.DataFrame({"value": [4]})
            third = loader.run()
            self.assertTrue(third.IsSuccess)
            self.assertEqual(third.ObjectList[0].value, 4)
        return


if __name__ == "__main__":
    unittest.main()
