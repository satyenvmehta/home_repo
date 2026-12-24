"""Phase 4C regression tests for ETL coordination and compatibility."""
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import subprocess
import sys
import unittest

import pandas as pd
from pandas.testing import assert_frame_equal

from base_lib.core.base_classes import BaseObject, BaseInt, BaseString
from base_lib.etl.base_etl import (
    TransformResult as FoundationTransformResult,
    ExtractResult as FoundationExtractResult,
)
from base_lib.etl.base_load import (
    DataFrameLoad as FoundationDataFrameLoad,
    CSVLoad as FoundationCSVLoad,
)
from base_lib.etl.prim_etl import (
    BaseETL, BaseTransform, BaseExtract, ETLContext, ETLReport, StepAudit,
    DataFrameLoad, CSVLoad, TransformResult, ExtractResult,
)


@dataclass
class Trade(BaseObject):
    Symbol: BaseString
    Quantity: BaseInt


class JoinTransform(BaseTransform):
    def run(self, context):
        main = context.get_main("trades")
        ref = context.get_ref("prices")
        df = main.merge(ref, on="Symbol")
        df["Value"] = df["Quantity"] * df["Price"]
        result = TransformResult(self.name, df, len(df), True)
        return result


class SummaryExtract(BaseExtract):
    def run(self, context):
        df = context.transformed_data
        summary = pd.DataFrame({"Total": [df["Value"].sum()]})
        result = ExtractResult(self.name, {"Summary": summary}, True)
        return result


class FoundationJoinTransform(BaseTransform):
    def run(self, context):
        main = context.get_main("trades")
        ref = context.get_ref("prices")
        df = main.merge(ref, on="Symbol")
        df["Value"] = df["Quantity"] * df["Price"]
        result = FoundationTransformResult(self.name, df, len(df), True)
        return result


class FoundationSummaryExtract(BaseExtract):
    def run(self, context):
        df = context.transformed_data
        result = FoundationExtractResult(self.name, {"Results": df.copy()}, True)
        return result


class FailTransform(BaseTransform):
    def run(self, context):
        result = TransformResult(self.name)
        result.add_error("invalid_input", "cannot transform")
        return result


class FailExtract(BaseExtract):
    def run(self, context):
        result = FoundationExtractResult(self.name)
        result.add_error("write_error", "cannot extract")
        return result


def configured_pipeline(**kwargs):
    pipeline = BaseETL("trading", **kwargs)
    pipeline.add_ref_load(
        DataFrameLoad("prices", source_df=pd.DataFrame({"Symbol": ["A"], "Price": [4]}))
    )
    pipeline.add_main_load(
        DataFrameLoad("trades", source_df=pd.DataFrame({"Symbol": ["A"], "Quantity": [3]}),
                      target_class=Trade)
    )
    pipeline.set_transformer(JoinTransform("join"))
    pipeline.set_extractor(SummaryExtract("summary"))
    return pipeline


class TestLegacyPipeline(unittest.TestCase):
    def test_full_legacy_workflow_and_audit_order(self):
        pipeline = configured_pipeline()
        context = pipeline.run()
        self.assertIs(context, pipeline.context)
        self.assertEqual(context.extract_data["Summary"]["Total"].tolist(), [12])
        self.assertEqual(context.main_objects["trades"][0].Quantity.getBase(), 3)
        self.assertEqual([a.step_name for a in pipeline.report.audits],
                         ["reference_loads.prices", "main_loads.trades",
                          "transform.join", "extract.summary"])
        self.assertEqual([a.status for a in pipeline.report.audits], ["SUCCESS"] * 4)
        self.assertEqual([a.row_count for a in pipeline.report.audits], [1, 1, 1, 0])
        self.assertTrue(pipeline.report.is_success)
        self.assertTrue(pipeline.report.is_successful(strict=True))
        df = pipeline.report.to_audit_df()
        self.assertEqual(df["step_name"].tolist(), [a.step_name for a in pipeline.report.audits])
        self.assertTrue((df["duration_seconds"] >= 0).all())
        return

    def test_legacy_positional_constructor_and_class_config(self):
        ref_loads = {"prices": DataFrameLoad("prices", source_df=pd.DataFrame(
            {"Symbol": ["A"], "Price": [2]}))}
        main_loads = {"trades": DataFrameLoad("trades", source_df=pd.DataFrame(
            {"Symbol": ["A"], "Quantity": [5]}))}
        context = ETLContext()

        class ConfiguredETL(BaseETL):
            transformer = JoinTransform("join")
            extractor = SummaryExtract("summary")

        pipeline = ConfiguredETL("test", ref_loads, main_loads, context)
        result = pipeline.run()
        self.assertIs(result, context)
        self.assertEqual(result.extract_data["Summary"]["Total"].tolist(), [10])
        return

    def test_legacy_subclass_read_only_stage_properties(self):
        class ConfiguredETL(BaseETL):
            @property
            def transformer(self):
                return JoinTransform("join")

            @property
            def extractor(self):
                return SummaryExtract("summary")

        pipeline = ConfiguredETL("test")
        pipeline.add_ref_load(DataFrameLoad("prices", source_df=pd.DataFrame(
            {"Symbol": ["A"], "Price": [2]})))
        pipeline.add_main_load(DataFrameLoad("trades", source_df=pd.DataFrame(
            {"Symbol": ["A"], "Quantity": [5]})))
        self.assertEqual(pipeline.run().extract_data["Summary"]["Total"].tolist(), [10])
        return

    def test_default_run_retains_existing_data_and_report(self):
        pipeline = configured_pipeline()
        pipeline.context.derived_data["retained"] = pd.DataFrame({"x": [1]})
        pipeline.run()
        pipeline.run()
        self.assertIn("retained", pipeline.context.derived_data)
        self.assertEqual(len(pipeline.report.audits), 8)
        return

    def test_direct_reference_group_routes_typed_objects(self):
        load = DataFrameLoad("trades", target_class=Trade,
                             source_df=pd.DataFrame({"Symbol": ["A"], "Quantity": [3]}))
        # Direct registration bypasses add_ref_load; the group determines routing.
        pipeline = BaseETL("test", ref_loads={"trades": load})
        pipeline.run_loads()
        self.assertIn("trades", pipeline.context.ref_objects)
        self.assertNotIn("trades", pipeline.context.main_objects)
        return


class TestFoundationBridge(unittest.TestCase):
    def test_mixed_legacy_and_4b_real_csv(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "trades.csv"
            path.write_text("Ticker,Qty\nA,3\n", encoding="utf-8")
            pipeline = BaseETL("mixed")
            pipeline.add_ref_load(
                DataFrameLoad("prices", source_df=pd.DataFrame({"Symbol": ["A"], "Price": [4]}))
            )
            load = FoundationCSVLoad(
                Name="trades", FilePath=path, RequiredColumns=["Symbol", "Quantity"],
                ColumnMap={"Ticker": "Symbol", "Qty": "Quantity"}, TargetClass=Trade,
            )
            pipeline.add_main_load(load)
            pipeline.set_transformer(FoundationJoinTransform("join"))
            pipeline.set_extractor(FoundationSummaryExtract("results"))
            context = pipeline.run()
            self.assertEqual(load.LoadType, "main")
            self.assertEqual(context.main_objects["trades"][0].Quantity.getBase(), 3)
            self.assertEqual(context.extract_data["Results"]["Value"].tolist(), [12])
            self.assertTrue(pipeline.report.is_successful(strict=True))
        return

    def test_foundation_reference_registration(self):
        pipeline = BaseETL("test")
        loader = FoundationDataFrameLoad("refs", TargetClass=Trade,
                                          SourceDf=pd.DataFrame({"Symbol": ["A"], "Quantity": [2]}))
        pipeline.add_ref_load(loader)
        self.assertEqual(loader.LoadType, "ref")
        pipeline.run_loads()
        self.assertEqual(pipeline.context.ref_objects["refs"][0].Quantity.getBase(), 2)
        return

    def test_foundation_valid_flag_with_errors_is_not_success(self):
        class AmbiguousTransform(BaseTransform):
            def run(self, context):
                result = FoundationTransformResult(self.name, IsValid=True)
                result.add_error("validate", "recorded failure")
                return result

        pipeline = configured_pipeline()
        pipeline.set_transformer(AmbiguousTransform("ambiguous"))
        with self.assertRaisesRegex(ValueError, "Transform failed"):
            pipeline.run()
        self.assertEqual(pipeline.report.audits[-1].status, "FAILED")
        self.assertEqual(pipeline.report.errors[0].message, "recorded failure")
        return

    def test_imports_remain_independent_of_tp(self):
        command = ("import sys; from base_lib.etl.prim_etl import BaseETL; "
                   "assert 'common_include' not in sys.modules; assert 'tp' not in sys.modules")
        result = subprocess.run([sys.executable, "-c", command], capture_output=True,
                                text=True, timeout=30, check=True)
        self.assertEqual(result.stdout, "")
        return


class TestFailureAndReset(unittest.TestCase):
    def test_invalid_load_audited_once_and_stops_pipeline(self):
        pipeline = configured_pipeline()
        pipeline.add_main_load(FoundationDataFrameLoad(
            "bad", RequiredColumns=["Missing"], SourceDf=pd.DataFrame({"x": [1]})
        ))
        with self.assertRaisesRegex(ValueError, "Load failed: bad"):
            pipeline.run()
        self.assertEqual([a.step_name for a in pipeline.report.audits],
                         ["reference_loads.prices", "main_loads.trades", "main_loads.bad"])
        self.assertEqual(pipeline.report.audits[-1].status, "FAILED")
        self.assertFalse(pipeline.report.is_success)
        self.assertEqual(pipeline.report.errors[0].step, "validate_prepared")
        self.assertNotIn("bad", pipeline.context.main_data)
        self.assertIsNone(pipeline.context.transformed_data)
        return

    def test_transform_failure_audited_once(self):
        pipeline = configured_pipeline()
        pipeline.set_transformer(FailTransform("fail"))
        with self.assertRaisesRegex(ValueError, "Transform failed: fail"):
            pipeline.run()
        self.assertEqual(len(pipeline.report.audits), 3)
        self.assertEqual(pipeline.report.audits[-1].step_name, "transform.fail")
        self.assertEqual(pipeline.report.errors[0].step, "invalid_input")
        self.assertEqual(pipeline.context.extract_data, {})
        return

    def test_extract_failure_audited_once(self):
        pipeline = configured_pipeline()
        pipeline.set_extractor(FailExtract("fail"))
        with self.assertRaisesRegex(ValueError, "Extract failed: fail"):
            pipeline.run()
        self.assertEqual(len(pipeline.report.audits), 4)
        self.assertEqual(pipeline.report.audits[-1].status, "FAILED")
        self.assertEqual(pipeline.report.errors[0].step, "write_error")
        self.assertIsNotNone(pipeline.context.transformed_data)
        self.assertEqual(pipeline.context.extract_data, {})
        return

    def test_missing_stage_reports_clear_error(self):
        pipeline = BaseETL("missing")
        with self.assertRaisesRegex(ValueError, "Transformer is not configured"):
            pipeline.run()
        self.assertEqual(len(pipeline.report.audits), 1)
        self.assertEqual(pipeline.report.audits[0].status, "FAILED")
        configured = configured_pipeline()
        configured.set_extractor(None)
        with self.assertRaisesRegex(ValueError, "Extractor is not configured"):
            configured.run()
        self.assertEqual(len(configured.report.audits), 4)
        self.assertEqual(configured.report.audits[-1].status, "FAILED")
        return

    def test_opt_in_error_capture_returns_context(self):
        pipeline = configured_pipeline(raise_on_error=False)
        pipeline.set_transformer(FailTransform("no"))
        result = pipeline.run()
        self.assertIs(result, pipeline.context)
        self.assertEqual(len(pipeline.report.audits), 3)
        self.assertFalse(pipeline.report.is_success)
        self.assertEqual(result.extract_data, {})
        return

    def test_legacy_duck_typed_failure_with_minimal_result(self):
        class LegacyLoader:
            name = "bad"
            load_type = "main"

            def run(self):
                result = SimpleNamespace(is_valid=False, errors=[])
                return result

        pipeline = BaseETL("test")
        pipeline.add_main_load(LegacyLoader())
        with self.assertRaisesRegex(ValueError, "Load failed: bad"):
            pipeline.run_loads()
        self.assertEqual(len(pipeline.report.audits), 1)
        self.assertFalse(pipeline.report.is_success)
        return

    def test_control_flow_exception_not_swallowed(self):
        class InterruptedTransform(BaseTransform):
            def run(self, context):
                raise KeyboardInterrupt()

        pipeline = configured_pipeline(raise_on_error=False)
        pipeline.set_transformer(InterruptedTransform("interrupt"))
        with self.assertRaises(KeyboardInterrupt):
            pipeline.run()
        self.assertEqual(pipeline.report.audits[-1].status, "FAILED")
        self.assertFalse(pipeline.report.is_success)
        return

    def test_reset_on_run_removes_stale_data_after_failure(self):
        pipeline = configured_pipeline(reset_on_run=True, raise_on_error=False)
        report = pipeline.report
        pipeline.run()
        self.assertTrue(report.is_success)
        self.assertIn("Summary", pipeline.context.extract_data)
        pipeline.set_transformer(FailTransform("next"))
        context = pipeline.run()
        self.assertIs(report, pipeline.report)
        self.assertEqual(len(report.audits), 3)
        self.assertFalse(report.is_success)
        self.assertIsNone(context.transformed_data)
        self.assertEqual(context.extract_data, {})
        pipeline.set_transformer(JoinTransform("join"))
        pipeline.run()
        self.assertTrue(report.is_successful(strict=True))
        self.assertEqual(len(report.audits), 4)
        return

    def test_override_exception_still_reported(self):
        class CustomPipeline(BaseETL):
            def run_loads(self):
                self.report.add_error("prior", "previous nonfatal error")
                return

            def run_transform(self):
                raise RuntimeError("custom transform")

        pipeline = CustomPipeline("custom", raise_on_error=False)
        pipeline.run()
        self.assertEqual([error.step for error in pipeline.report.errors], ["prior", "transform"])
        self.assertIn("custom transform", pipeline.report.errors[-1].message)
        return


class TestReportAndContext(unittest.TestCase):
    def test_strict_report_semantics_and_empty_table(self):
        report = ETLReport("test")
        self.assertTrue(report.is_success)
        self.assertFalse(report.is_successful(strict=True))
        empty = report.to_audit_df()
        self.assertEqual(empty.columns.tolist(),
                         ["step_name", "start_ts", "end_ts", "status", "row_count",
                          "duration_seconds", "details"])
        audit = StepAudit("running", start_ts=datetime.now(timezone.utc))
        report.add_audit(audit)
        self.assertFalse(report.is_successful(strict=True))
        audit.complete(row_count=5)
        self.assertTrue(report.is_successful(strict=True))
        self.assertEqual(audit.end_ts.tzinfo, timezone.utc)
        self.assertGreaterEqual(audit.duration_seconds, 0)
        return

    def test_context_reset_and_independent_defaults(self):
        a = ETLContext()
        b = ETLContext()
        original = a.main_data
        for key in ("ref_data", "main_data", "ref_objects", "main_objects", "derived_data", "extract_data"):
            getattr(a, key)["x"] = 1
            self.assertEqual(getattr(b, key), {})
        a.transformed_data = pd.DataFrame({"a": [1]})
        a.reset()
        self.assertIs(a.main_data, original)
        self.assertIsNone(a.transformed_data)
        for key in ("ref_data", "main_data", "ref_objects", "main_objects", "derived_data", "extract_data"):
            self.assertEqual(getattr(a, key), {})
        return


if __name__ == "__main__":
    unittest.main()
