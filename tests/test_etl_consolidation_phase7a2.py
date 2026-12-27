"""Offline regression tests for the unified ETL facade and legacy adapters."""

from dataclasses import dataclass, fields
from datetime import datetime, timezone
import unittest

import pandas as pd

from base_lib import etl as E
from base_lib.common import etllib as OldFacade
from base_lib.etl import base_etl, etl_models, base_load, prim_etl as P


@dataclass
class Trade:
    Symbol: str
    Quantity: int

    @classmethod
    def from_dict(cls, row):
        result = cls(row["Symbol"], row["Quantity"])
        return result


@dataclass
class Trades:
    records: list


class Join(E.BaseTransform):
    def run(self, context):
        ref = context.get_ref("prices")
        main = context.get_main_data("trades")
        df = main.merge(ref, on="Symbol")
        df["Value"] = df["Quantity"] * df["Price"]
        result = E.TransformResult(self.name, df, len(df), True)
        return result


class Summary(E.BaseExtract):
    def run(self, context):
        output = {"total": context.TransformedData["Value"].sum()}
        result = E.ExtractResult(self.name, output, True)
        return result


def configured_pipeline(pipeline_class):
    pipeline = pipeline_class("demo", reset_on_run=True)
    pipeline.add_ref_load(P.DataFrameLoad("prices", source_df=pd.DataFrame(
        {"Symbol": ["A"], "Price": [10]})))
    pipeline.add_main_load(E.DataFrameLoad("trades", SourceDf=pd.DataFrame(
        {"Symbol": ["A"], "Quantity": [2]}), TargetClass=Trade,
        CollectionFactory=Trades))
    pipeline.set_transformer(Join("join"))
    pipeline.set_extractor(Summary("summary"))
    return pipeline


class TestPublicFacade(unittest.TestCase):
    def test_same_classes_from_new_and_previous_modern_imports(self):
        self.assertIs(E.BaseETL, base_etl.BaseETL)
        self.assertIs(E.BaseETL, OldFacade.BaseETL)
        self.assertIs(E.CSVLoad, base_load.CSVLoad)
        self.assertIs(E.ExcelLoad, OldFacade.ExcelLoad)
        for name in ("LoadResult", "CollectionLoadResult", "ETLContext", "StepAudit", "ETLReport"):
            self.assertIs(getattr(E, name), getattr(etl_models, name))
            self.assertIs(getattr(E, name), getattr(base_etl, name))
            self.assertIs(getattr(E, name), getattr(OldFacade, name))
        self.assertIs(E.BaseTransform, P.BaseTransform)
        self.assertIs(E.BaseExtract, P.BaseExtract)
        self.assertIn("FilePath", E.__all__)
        self.assertIs(E.FilePath, etl_models.FilePath)
        self.assertIs(base_etl.FilePath, OldFacade.FilePath)
        self.assertTrue(set(E.__all__) <= set(dir(E)))
        with self.assertRaises(AttributeError):
            getattr(E, "not_an_export")
        return

    def test_legacy_coordinator_has_no_second_run_implementation(self):
        self.assertTrue(issubclass(P.BaseETL, E.BaseETL))
        for name in ("run", "run_loads", "run_transform", "run_extract", "reset"):
            self.assertIs(getattr(P.BaseETL, name), getattr(E.BaseETL, name))
        return

    def test_legacy_dataclass_field_order_and_positional_context(self):
        self.assertEqual([f.name for f in fields(P.LoadResult)], [
            "name", "load_type", "raw_data", "prepared_data", "row_count", "is_valid", "errors"])
        self.assertEqual([f.name for f in fields(P.ETLContext)], [
            "ref_data", "main_data", "ref_objects", "main_objects", "derived_data",
            "transformed_data", "extract_data", "ref_output_objects", "main_output_objects"])
        source = pd.DataFrame({"a": [1]})
        context = P.ETLContext({}, {}, {}, {}, {}, source, {"x": 1})
        pipeline = P.BaseETL("legacy", {}, {}, context)
        self.assertIs(pipeline.context, context)
        self.assertIs(context.transformed_data, source)
        self.assertEqual(context.extract_data, {"x": 1})
        self.assertIs(type(pipeline.report), P.ETLReport)
        old = P.LoadResult("legacy", "ref", source, source, 1, True, [])
        self.assertTrue(old.is_valid)
        self.assertEqual(old.row_count, 1)
        return


class TestSharedModels(unittest.TestCase):
    def test_context_aliases_are_read_write_views_of_same_state(self):
        for context in (E.ETLContext(), P.ETLContext()):
            with self.subTest(context=type(context)):
                source = {"prices": pd.DataFrame({"Price": [10]})}
                context.ref_data = source
                self.assertIs(context.RefData, source)
                self.assertIs(context.get_ref("prices"), context.get_ref_data("prices"))
                context.MainOutputObjects = {"trades": []}
                self.assertIs(context.main_output_objects, context.MainOutputObjects)
                self.assertEqual(context.get_main_output("trades"), [])
                context.reset()
                self.assertIs(context.ref_data, source)
                self.assertEqual(source, {})
                self.assertEqual(context.MainOutputObjects, {})
        return

    def test_shared_error_and_audit_methods_preserve_types(self):
        for model, error_class in ((E, E.ETLError), (P, P.ETLError)):
            result = model.LoadResult("trades", "main")
            result.add_error("load", "bad data")
            error = result.Errors[0]
            self.assertIs(type(error), error_class)
            self.assertEqual(str(error), "[load] bad data")
            self.assertEqual(error.step, error.Step)
            audit = model.StepAudit("load")
            audit.start_ts = datetime.now(timezone.utc)
            audit.complete(row_count=3, source="demo")
            self.assertEqual(audit.RowCount, 3)
            self.assertEqual(audit.EndTs.tzinfo, timezone.utc)
            self.assertGreaterEqual(audit.duration_seconds, 0)
        return

    def test_report_success_and_output_schema_remain_distinct(self):
        modern = E.ETLReport("test")
        legacy = P.ETLReport("test")
        self.assertTrue(modern.is_success())
        self.assertIs(legacy.is_success, True)
        self.assertFalse(modern.is_successful(strict=True))
        self.assertFalse(legacy.is_successful(strict=True))
        # Both report formats accept both built-in audit dataclasses.
        audit = P.StepAudit("load")
        audit.complete(row_count=2, source="demo")
        for report in (modern, legacy):
            report.add_audit(audit)
            self.assertTrue(report.is_successful(strict=True))
        modern_df = modern.to_audit_df()
        legacy_df = legacy.to_audit_df()
        self.assertEqual(modern_df["StepName"].tolist(), ["load"])
        self.assertEqual(legacy_df["step_name"].tolist(), ["load"])
        legacy_df.loc[0, "details"]["source"] = "changed"
        self.assertEqual(audit.details, {"source": "demo"})
        return


class TestMixedPipelines(unittest.TestCase):
    def test_modern_and_legacy_pipeline_mix_loaders_and_share_all_stages(self):
        for pipeline_class, context_class, report_class in (
            (E.BaseETL, E.ETLContext, E.ETLReport),
            (P.BaseETL, P.ETLContext, P.ETLReport),
        ):
            with self.subTest(pipeline=pipeline_class):
                pipeline = configured_pipeline(pipeline_class)
                context = pipeline.run()
                self.assertIs(type(context), context_class)
                self.assertIs(type(pipeline.report), report_class)
                self.assertEqual(context.get_extract_data("total"), 20)
                self.assertIsInstance(context.get_main_output("trades"), Trades)
                self.assertIs(context.get_main_output("trades").records[0], context.main_objects["trades"][0])
                self.assertTrue(pipeline.report.is_successful(strict=True))
                self.assertEqual(len(pipeline.report.Audits), 4)
                pipeline.reset()
                self.assertEqual(context.main_output_objects, {})
                self.assertEqual(pipeline.report.audits, [])
        return

    def test_legacy_transform_result_validity_contract_is_preserved(self):
        class LegacyTransform(E.BaseTransform):
            def run(self, context):
                result = P.TransformResult(self.name, pd.DataFrame({"x": [1]}), 1, True)
                result.add_error("warning", "legacy valid result")
                return result

        pipeline = E.BaseETL("legacy_result")
        pipeline.set_transformer(LegacyTransform("transform"))
        pipeline.run_transform()
        self.assertEqual(pipeline.report.audits[-1].status, "SUCCESS")
        return

    def test_modern_transform_result_with_errors_is_rejected(self):
        class Invalid(E.BaseTransform):
            def run(self, context):
                result = E.TransformResult(self.name, IsValid=True)
                result.add_error("validate", "invalid")
                return result

        pipeline = E.BaseETL("modern_result")
        pipeline.set_transformer(Invalid("transform"))
        with self.assertRaisesRegex(ValueError, "Transform failed"):
            pipeline.run_transform()
        self.assertEqual(pipeline.report.errors[0].step, "validate")
        self.assertEqual(pipeline.report.audits[-1].status, "FAILED")
        return


if __name__ == "__main__":
    unittest.main()
