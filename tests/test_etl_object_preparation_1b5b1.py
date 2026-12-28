"""Generic object preparation hook, distinct from BaseLoad conversion."""

from dataclasses import dataclass
import unittest

import pandas as pd

from base_lib import etl as E


@dataclass
class Record:
    symbol: str


@dataclass
class FilteredLoad(E.DataFrameLoad):
    def prepare_object_data(self, df):
        records = df.loc[df["enabled"], ["Code"]].rename(columns={"Code": "symbol"})
        return records


@dataclass
class BrokenLoad(E.DataFrameLoad):
    def prepare_object_data(self, df):
        raise ValueError("preparation failed")


class TestObjectPreparation(unittest.TestCase):
    def test_default_hook_preserves_existing_behavior(self):
        df = pd.DataFrame({"symbol": ["A", "B"]})
        loader = E.DataFrameLoad("normal", SourceDf=df, TargetClass=Record)
        self.assertIs(loader.prepare_object_data(df), df)
        result = loader.run()
        self.assertTrue(result.IsSuccess)
        self.assertEqual(result.ObjectList, [Record("A"), Record("B")])
        self.assertEqual(result.RowCount, 2)
        return

    def test_preparation_does_not_replace_diagnostics_or_conversion(self):
        df = pd.DataFrame({"Code": ["A", "B", "C"], "enabled": [True, False, True]})
        loader = FilteredLoad("filtered", SourceDf=df, RequiredColumns=["Code", "enabled"],
                              TargetClass=Record, CollectionFactory=tuple)
        self.assertIs(type(loader).convert_to_objects, E.BaseLoad.convert_to_objects)
        result = loader.run()
        self.assertTrue(result.IsSuccess)
        self.assertEqual(result.ObjectList, [Record("A"), Record("C")])
        self.assertEqual(result.OutputObject, (Record("A"), Record("C")))
        self.assertEqual(result.PreparedData["Code"].tolist(), ["A", "B", "C"])
        self.assertEqual(result.RowCount, 3)
        return

    def test_untyped_load_does_not_call_hook(self):
        result = BrokenLoad("raw", SourceDf=pd.DataFrame({"x": [1]})).run()
        self.assertTrue(result.IsSuccess)
        self.assertIsNone(result.ObjectList)
        return

    def test_hook_error_uses_normal_capture_policy(self):
        loader = BrokenLoad("broken", SourceDf=pd.DataFrame({"symbol": ["A"]}),
                            TargetClass=Record)
        with self.assertRaisesRegex(ValueError, "preparation failed"):
            loader.run()
        loader.CaptureExceptions = True
        result = loader.run()
        self.assertFalse(result.IsSuccess)
        self.assertEqual(result.Errors[0].Step, "prepare_object_data")
        self.assertIsNone(result.ObjectList)
        return

    def test_configure_normal_loader_without_subclass(self):
        df = pd.DataFrame({"Ticker": ["A", "B", "A"]})
        loader = E.DataFrameLoad(
            "normal", SourceDf=df, TargetClass=Record,
            ObjectDataFactory=lambda data: data.rename(columns={"Ticker": "symbol"}),
        )
        result = loader.run()
        self.assertTrue(result.IsSuccess)
        self.assertIs(type(loader), E.DataFrameLoad)
        self.assertEqual(result.ObjectList, [Record("A"), Record("B"), Record("A")])
        self.assertEqual(result.PreparedData.columns.tolist(), ["Ticker"])
        return

    def test_empty_typed_collection_is_explicitly_opt_in_and_published(self):
        df = pd.DataFrame({"symbol": pd.Series(dtype=str)})
        default = E.DataFrameLoad("default", SourceDf=df, TargetClass=Record).run()
        self.assertFalse(default.IsSuccess)
        loader = E.DataFrameLoad("empty", SourceDf=df, TargetClass=Record, AllowEmptyObjects=True)
        pipeline = E.BaseETL("test")
        pipeline.add_ref_load(loader)
        pipeline.run_loads()
        self.assertEqual(loader.ObjectList, [])
        self.assertEqual(pipeline.context.ref_objects["empty"], [])
        return


if __name__ == "__main__":
    unittest.main()
