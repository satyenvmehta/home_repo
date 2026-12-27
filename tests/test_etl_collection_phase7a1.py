"""Phase 7A.1: typed records and application collections during Load."""

from dataclasses import dataclass, fields
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import pandas as pd

from base_lib.core.base_classes import BaseObject, BaseString, BaseInt
from base_lib.core.base_container_classes import BaseList
from base_lib.etl.base_etl import LoadResult, CollectionLoadResult, ETLContext as FoundationContext
from base_lib.etl.base_load import CSVLoad, ExcelLoad, DataFrameLoad
from base_lib.etl.prim_etl import BaseETL, ETLContext, DataFrameLoad as LegacyLoad


@dataclass
class Trade(BaseObject):
    Symbol: BaseString
    Quantity: BaseInt


class Trades(BaseList):
    @classmethod
    def from_records(cls, records):
        collection = cls()
        collection.setBase(records)
        return collection

    def total_quantity(self):
        total = sum(row.Quantity.getBase() for row in self)
        return total


@dataclass
class PlainTrade:
    Symbol: str
    Quantity: int

    def __post_init__(self):
        if not isinstance(self.Quantity, int):
            raise ValueError("Quantity must be an integer")
        return


@dataclass
class PlainTrades:
    records: list


def source_data():
    source = pd.DataFrame({"Symbol": ["B", "A"], "Quantity": [2, 3]})
    return source


class TestTypedCollection(unittest.TestCase):
    def check_trade_result(self, result):
        self.assertTrue(result.IsSuccess)
        self.assertIsInstance(result, CollectionLoadResult)
        self.assertIsInstance(result, LoadResult)
        self.assertIn("OutputObject", [item.name for item in fields(result)])
        self.assertEqual(result.RowCount, 2)
        self.assertIsInstance(result.OutputObject, Trades)
        self.assertEqual(result.OutputObject.total_quantity(), 5)
        self.assertEqual([row.Symbol.getBase() for row in result.ObjectList], ["B", "A"])
        self.assertIs(result.ObjectList[0], result.OutputObject.getFirst())
        self.assertIsNot(result.ObjectList, result.OutputObject.getBase())
        self.assertEqual(result.PreparedData["Quantity"].tolist(), [2, 3])
        return

    def test_csv_legacy_header_footer_and_column_mapping(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "history.csv"
            path.write_text("Account history\nTicker,Qty\nB,2\nA,3\nEnd report\n", encoding="utf-8")
            loader = CSVLoad(
                Name="history", FilePath=path, TargetClass=Trade,
                ColumnMap={"Ticker": "Symbol", "Qty": "Quantity"},
                RequiredColumns=["Symbol", "Quantity"],
                ReadCsvKwargs={"skiprows": 1, "skipfooter": 1, "engine": "python"},
                CollectionFactory=Trades.from_records,
            )
            result = loader.run()
            self.check_trade_result(result)
            self.assertIs(loader.ObjectList, result.ObjectList)
        return

    def test_excel_typed_collection(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "trades.xlsx"
            source_data().to_excel(path, sheet_name="Trades", index=False)
            loader = ExcelLoad("trades", FilePath=path, SheetName="Trades",
                               TargetClass=Trade, CollectionFactory=Trades.from_records)
            result = loader.run()
            self.check_trade_result(result)
        return

    def test_dataframe_typed_collection(self):
        loader = DataFrameLoad("trades", SourceDf=source_data(), TargetClass=Trade,
                               CollectionFactory=Trades.from_records)
        result = loader.run()
        self.check_trade_result(result)
        return

    def test_plain_dataclass_constructor(self):
        loader = DataFrameLoad("plain", SourceDf=source_data(), TargetClass=PlainTrade,
                               CollectionFactory=PlainTrades)
        result = loader.run()
        self.assertTrue(result.IsSuccess)
        self.assertIsInstance(result.OutputObject, PlainTrades)
        self.assertEqual(result.OutputObject.records, result.ObjectList)
        self.assertIsInstance(result.ObjectList[0], PlainTrade)
        return

    def test_factory_called_once_and_reordering_does_not_change_object_list(self):
        calls = []

        def factory(records):
            calls.append(records)
            records.reverse()
            collection = Trades.from_records(records)
            return collection

        loader = DataFrameLoad("trades", SourceDf=source_data(), TargetClass=Trade,
                               CollectionFactory=factory)
        result = loader.run()
        self.assertEqual(len(calls), 1)
        self.assertEqual([row.Symbol.getBase() for row in result.ObjectList], ["B", "A"])
        self.assertEqual([row.Symbol.getBase() for row in result.OutputObject], ["A", "B"])
        self.assertIs(result.ObjectList[1], result.OutputObject.getFirst())
        return

    def test_no_factory_preserves_legacy_positional_loader_and_result(self):
        source = source_data()
        typed = DataFrameLoad("trades", [], "main", Trade, None, source).run()
        self.assertTrue(typed.IsSuccess)
        self.assertIs(type(typed), LoadResult)
        self.assertEqual(len(typed.ObjectList), 2)
        self.assertIsNone(typed.OutputObject)
        untyped = DataFrameLoad("raw", SourceDf=source).run()
        self.assertTrue(untyped.IsSuccess)
        self.assertIsNone(untyped.ObjectList)
        self.assertIsNone(untyped.OutputObject)
        old = LoadResult("old", "ref", source, source, [], 2, True, [])
        self.assertTrue(old.IsSuccess)
        self.assertIsNone(old.OutputObject)
        self.assertNotIn("OutputObject", [item.name for item in fields(old)])
        return


class TestCollectionErrors(unittest.TestCase):
    def test_factory_requires_target_class_and_callable(self):
        for target, factory in [(None, list), (PlainTrade, "not callable")]:
            with self.subTest(target=target, factory=factory):
                loader = DataFrameLoad("bad", SourceDf=source_data(), TargetClass=target,
                                       CollectionFactory=factory, CaptureExceptions=True)
                result = loader.run()
                self.assertFalse(result.IsSuccess)
                self.assertEqual(result.Errors[0].Step, "validate_configuration")
                self.assertIsNone(result.RawData)
                self.assertIsNone(result.OutputObject)
        return

    def test_factory_not_called_for_invalid_data(self):
        calls = []

        def factory(records):
            calls.append(records)
            return records

        for source, required, step in [
            (source_data(), ["Missing"], "validate_prepared"),
            (pd.DataFrame({"Symbol": ["A"], "Quantity": ["bad"]}), [], "convert_to_objects"),
            (source_data().iloc[:0], [], "validate_objects"),
        ]:
            with self.subTest(step=step):
                result = DataFrameLoad("bad", SourceDf=source, RequiredColumns=required,
                                       TargetClass=PlainTrade, CollectionFactory=factory).run()
                self.assertFalse(result.IsSuccess)
                self.assertEqual(result.Errors[0].Step, step)
                self.assertIsNone(result.OutputObject)
                self.assertIsNone(result.ObjectList)
        self.assertEqual(calls, [])
        return

    def test_factory_exception_obeys_capture_policy(self):
        def broken(records):
            raise RuntimeError("factory failed")

        loader = DataFrameLoad("bad", SourceDf=source_data(), TargetClass=Trade,
                               CollectionFactory=broken)
        with self.assertRaisesRegex(RuntimeError, "factory failed"):
            loader.run()
        loader.CaptureExceptions = True
        result = loader.run()
        self.assertFalse(result.IsSuccess)
        self.assertEqual(result.Errors[0].Step, "create_collection")
        self.assertIn("factory failed", result.Errors[0].Message)
        self.assertIsNone(result.ObjectList)
        self.assertIsNone(result.OutputObject)
        self.assertIsNone(loader.ObjectList)
        return

    def test_factory_none_is_failure_not_empty_collection(self):
        loader = DataFrameLoad("bad", SourceDf=source_data(), TargetClass=Trade,
                               CollectionFactory=lambda records: None, CaptureExceptions=True)
        result = loader.run()
        self.assertFalse(result.IsSuccess)
        self.assertIn("returned None", result.Errors[0].Message)
        self.assertIsNone(result.OutputObject)
        return

    def test_failed_rerun_obeys_existing_object_list_retention(self):
        loader = DataFrameLoad("test", SourceDf=source_data(), TargetClass=Trade,
                               CollectionFactory=Trades.from_records, CaptureExceptions=True)
        first = loader.run()
        previous = loader.ObjectList
        loader.CollectionFactory = lambda records: None
        second = loader.run()
        self.assertFalse(second.IsSuccess)
        self.assertIs(loader.ObjectList, previous)
        self.assertIsNone(second.OutputObject)
        self.assertEqual(first.OutputObject.total_quantity(), 5)
        loader.ClearObjectListOnRun = True
        third = loader.run()
        self.assertFalse(third.IsSuccess)
        self.assertIsNone(loader.ObjectList)
        return


class TestPipelineCollection(unittest.TestCase):
    def test_reference_and_main_collections_preserve_all_three_outputs(self):
        pipeline = BaseETL("trades")
        for register in (pipeline.add_ref_load, pipeline.add_main_load):
            load = DataFrameLoad("same", SourceDf=source_data(), TargetClass=Trade,
                                 CollectionFactory=Trades.from_records)
            register(load)
        pipeline.run_loads()
        context = pipeline.context
        self.assertIsInstance(context.get_ref_output("same"), Trades)
        self.assertIsInstance(context.get_main_output("same"), Trades)
        self.assertIsNot(context.get_main_output("same"), context.get_ref_output("same"))
        self.assertIs(context.ref_objects["same"][0], context.get_ref_output("same").getFirst())
        self.assertIs(context.main_objects["same"][0], context.get_main_output("same").getFirst())
        self.assertEqual(context.get_main("same")["Quantity"].tolist(), [2, 3])
        self.assertEqual(context.get_ref("same")["Quantity"].tolist(), [2, 3])
        self.assertEqual([audit.status for audit in pipeline.report.audits], ["SUCCESS", "SUCCESS"])
        return

    def test_falsey_and_dataframe_outputs_are_not_truth_tested(self):
        pipeline = BaseETL("test")
        pipeline.add_ref_load(DataFrameLoad("empty", SourceDf=source_data(), TargetClass=Trade,
                                            CollectionFactory=lambda records: []))
        pipeline.add_main_load(DataFrameLoad("frame", SourceDf=source_data(), TargetClass=Trade,
                                             CollectionFactory=lambda records: source_data()))
        pipeline.run_loads()
        self.assertEqual(pipeline.context.get_ref_output("empty"), [])
        self.assertIsInstance(pipeline.context.get_main_output("frame"), pd.DataFrame)
        return

    def test_no_factory_removes_previous_collection_for_successful_reload(self):
        pipeline = BaseETL("test")
        load = DataFrameLoad("trades", SourceDf=source_data(), TargetClass=Trade,
                             CollectionFactory=Trades.from_records)
        pipeline.add_main_load(load)
        pipeline.run_loads()
        load.CollectionFactory = None
        pipeline.run_loads()
        with self.assertRaises(KeyError):
            pipeline.context.get_main_output("trades")
        self.assertEqual(len(pipeline.context.main_objects["trades"]), 2)
        return

    def test_failed_factory_audited_without_publishing_new_data(self):
        pipeline = BaseETL("test")
        loader = DataFrameLoad("bad", SourceDf=source_data(), TargetClass=Trade,
                               CollectionFactory=lambda records: None, CaptureExceptions=True)
        pipeline.add_ref_load(loader)
        with self.assertRaisesRegex(ValueError, "Load failed: bad"):
            pipeline.run_loads()
        self.assertEqual(pipeline.context.ref_data, {})
        self.assertEqual(pipeline.context.ref_objects, {})
        self.assertEqual(pipeline.context.ref_output_objects, {})
        self.assertEqual(len(pipeline.report.audits), 1)
        self.assertEqual(pipeline.report.audits[0].status, "FAILED")
        self.assertEqual(pipeline.report.errors[0].step, "create_collection")
        return

    def test_legacy_loader_has_no_collection_but_retains_typed_list(self):
        pipeline = BaseETL("test")
        pipeline.add_main_load(LegacyLoad("legacy", source_df=source_data(), target_class=Trade))
        pipeline.run_loads()
        self.assertEqual(len(pipeline.context.main_objects["legacy"]), 2)
        self.assertEqual(pipeline.context.main_output_objects, {})
        return

    def test_context_reset_and_defaults(self):
        for context_class, ref_name, main_name in (
            (ETLContext, "ref_output_objects", "main_output_objects"),
            (FoundationContext, "RefOutputObjects", "MainOutputObjects"),
        ):
            context = context_class()
            second = context_class()
            ref = getattr(context, ref_name)
            main = getattr(context, main_name)
            ref["ref"] = []
            main["main"] = "output"
            self.assertEqual(context.get_ref_output("ref"), [])
            self.assertEqual(context.get_main_output("main"), "output")
            self.assertEqual(getattr(second, ref_name), {})
            context.reset()
            self.assertIs(getattr(context, ref_name), ref)
            self.assertEqual(ref, {})
            self.assertEqual(main, {})
            with self.assertRaises(KeyError):
                context.get_main_output("main")
        return


if __name__ == "__main__":
    unittest.main()
