"""Canonical ETL coordinator; re-exports the Phase 4A model imports.

Use base_lib.etl for new application imports. Legacy prim_etl subclasses
this coordinator to preserve its original report and context schemas.
"""
from __future__ import annotations

from base_lib.common.std import dataclass, field, Any, ClassVar, Dict, Optional
import pandas as pd
from base_lib.etl.etl_models import (
    BaseETLObject, ETLError, FilePath, LoadResult, CollectionLoadResult,
    TransformResult, ExtractResult, ETLContext, StepAudit, ETLReport,
)
from base_lib.etl.base_load import BaseLoad as FoundationLoad
from base_lib.etl.base_transform import BaseTransform
from base_lib.etl.base_extract import BaseExtract


@dataclass
class BaseETL:
    """Coordinate reference loads, main loads, transformation and extraction."""

    name: str
    ref_loads: Dict[str, Any] = field(default_factory=dict)
    main_loads: Dict[str, Any] = field(default_factory=dict)
    context: ETLContext = field(default_factory=ETLContext)
    report: ETLReport = field(init=False)
    _report_type: ClassVar[type] = ETLReport
    _audit_type: ClassVar[type] = StepAudit

    # Legacy applications may assign these directly or define them on subclasses.
    # ClassVar defaults avoid changing the original dataclass constructor.
    transformer: ClassVar[Optional[BaseTransform]] = None
    extractor: ClassVar[Optional[BaseExtract]] = None

    # Keyword-only run options preserve the existing positional constructor.
    reset_on_run: bool = field(default=False, kw_only=True)
    raise_on_error: bool = field(default=True, kw_only=True)

    def __post_init__(self) -> None:
        self.report = self._report_type(self.name)
        return

    def _add_load(self, load: Any, load_type: str, target: Dict[str, Any]) -> None:
        if isinstance(load, FoundationLoad):
            load.LoadType = load_type
            name = load.Name
        else:
            load.load_type = load_type
            name = load.name
        target[name] = load
        return

    def add_ref_load(self, load: Any) -> None:
        self._add_load(load, "ref", self.ref_loads)
        return

    def add_main_load(self, load: Any) -> None:
        self._add_load(load, "main", self.main_loads)
        return

    def set_transformer(self, transformer: BaseTransform) -> None:
        self.transformer = transformer
        return

    def set_extractor(self, extractor: BaseExtract) -> None:
        self.extractor = extractor
        return

    def reset(self) -> None:
        """Clear run data and report entries, retaining registered components."""
        self.context.reset()
        # Keep the report instance so existing references see the fresh state.
        self.report.audits.clear()
        self.report.errors.clear()
        return

    def run(self) -> ETLContext:
        """Run stages in order; stop on the first failure.

        The legacy default propagates exceptions and retains existing context.
        Set reset_on_run or raise_on_error=False to opt into different behavior.
        """
        step = "reset"
        error_count = len(self.report.errors)

        try:
            if self.reset_on_run:
                self.reset()

            step = "load"
            error_count = len(self.report.errors)
            self.run_loads()

            step = "transform"
            error_count = len(self.report.errors)
            self.run_transform()

            step = "extract"
            error_count = len(self.report.errors)
            self.run_extract()
        except Exception as ex:
            # A subclass may override a stage and skip the built-in auditing.
            if len(self.report.errors) == error_count:
                self.report.add_error(step, f"{type(ex).__name__}: {ex}")
            if self.raise_on_error:
                raise

        result = self.context
        return result

    def run_loads(self) -> None:
        self._run_load_group(
            loads=self.ref_loads, target_dict=self.context.ref_data,
            group_name="reference_loads"
        )
        self._run_load_group(
            loads=self.main_loads, target_dict=self.context.main_data,
            group_name="main_loads"
        )
        return

    def _record_result_errors(self, errors) -> None:
        """Copy errors from either the legacy or the 4A result interface."""
        for error in errors:
            if isinstance(error, ETLError):
                self.report.add_error(error.Step, error.Message)
            else:
                self.report.add_error(error.step, error.message)
        return

    def _run_load_group(
            self,
            loads: Dict[str, Any],
            target_dict: Dict[str, pd.DataFrame],
            group_name: str
    ) -> None:
        for load_name, load_obj in loads.items():
            audit = self._audit_type(f"{group_name}.{load_name}")

            try:
                result = load_obj.run()

                foundation_result = isinstance(result, LoadResult)
                valid = result.IsSuccess if foundation_result else result.is_valid

                if not valid:
                    errors = result.Errors if foundation_result else result.errors
                    self._record_result_errors(errors)
                    raise ValueError(f"Load failed: {load_name}")

                if foundation_result:
                    prepared_data = result.PreparedData
                    row_count = result.RowCount
                    objects = result.ObjectList
                    output_object = result.OutputObject
                else:
                    prepared_data = result.prepared_data
                    row_count = result.row_count
                    objects = None
                    output_object = None
                    if getattr(load_obj, "target_class", None):
                        objects = getattr(load_obj, "object_list", None)

                target_dict[load_name] = prepared_data

                # Use the registered group, rather than a stale load_type,
                # to decide where the typed objects belong.
                # An explicitly allowed empty typed collection is still a result.
                if objects or (foundation_result and objects is not None):
                    target_objects = (
                        self.context.ref_objects if group_name == "reference_loads"
                        else self.context.main_objects
                    )
                    target_objects[load_name] = objects

                # Keep application collections independent from existing list
                # and DataFrame stores. Falsey collections are valid outputs.
                target_outputs = (
                    self.context.ref_output_objects if group_name == "reference_loads"
                    else self.context.main_output_objects
                )
                if output_object is not None:
                    target_outputs[load_name] = output_object
                else:
                    target_outputs.pop(load_name, None)

                audit.complete(status="SUCCESS", row_count=row_count)

            except BaseException as ex:
                audit.complete(status="FAILED")
                self.report.add_error(group_name, f"{load_name}: {ex}")
                raise
            finally:
                # Exactly one audit per attempted load, including failed loads.
                self.report.add_audit(audit)

        return

    def run_transform(self) -> None:
        name = "transform"
        if self.transformer is not None:
            name = f"transform.{self.transformer.name}"
        audit = self._audit_type(name)

        try:
            if self.transformer is None:
                raise ValueError("Transformer is not configured")

            result = self.transformer.run(self.context)

            foundation_result = isinstance(result, TransformResult)
            valid = result.IsSuccess if foundation_result else result.is_valid

            if not valid:
                errors = result.Errors if foundation_result else result.errors
                self._record_result_errors(errors)
                raise ValueError(f"Transform failed: {self.transformer.name}")

            output = result.OutputData if foundation_result else result.output_data
            row_count = result.RowCount if foundation_result else result.row_count

            self.context.transformed_data = output
            audit.complete(status="SUCCESS", row_count=row_count)

        except BaseException as ex:
            audit.complete(status="FAILED")
            self.report.add_error("transform", str(ex))
            raise
        finally:
            self.report.add_audit(audit)

        return

    def run_extract(self) -> None:
        name = "extract"
        if self.extractor is not None:
            name = f"extract.{self.extractor.name}"
        audit = self._audit_type(name)

        try:
            if self.extractor is None:
                raise ValueError("Extractor is not configured")

            result = self.extractor.run(self.context)

            foundation_result = isinstance(result, ExtractResult)
            valid = result.IsSuccess if foundation_result else result.is_valid

            if not valid:
                errors = result.Errors if foundation_result else result.errors
                self._record_result_errors(errors)
                raise ValueError(f"Extract failed: {self.extractor.name}")

            outputs = result.Outputs if foundation_result else result.outputs

            self.context.extract_data.update(outputs)
            audit.complete(status="SUCCESS", row_count=0)

        except BaseException as ex:
            audit.complete(status="FAILED")
            self.report.add_error("extract", str(ex))
            raise
        finally:
            self.report.add_audit(audit)

        return

def main():
    """Offline demonstration of the entire canonical ETL pipeline."""
    from base_lib.etl.base_load import DataFrameLoad

    class DemoTransform(BaseTransform):
        def run(self, context):
            prices = context.get_ref("prices")
            trades = context.get_main("trades")
            df = trades.merge(prices, on="Symbol")
            df["Value"] = df["Price"] * df["Quantity"]
            result = TransformResult(self.name, df, len(df), True)
            return result

    class DemoExtract(BaseExtract):
        def run(self, context):
            total = context.TransformedData["Value"].sum()
            result = ExtractResult(self.name, {"total": total}, True)
            return result

    pipeline = BaseETL("demo")
    pipeline.add_ref_load(DataFrameLoad("prices", SourceDf=pd.DataFrame({"Symbol": ["A"], "Price": [10]})))
    pipeline.add_main_load(DataFrameLoad("trades", SourceDf=pd.DataFrame({"Symbol": ["A"], "Quantity": [2]})))
    pipeline.set_transformer(DemoTransform("join"))
    pipeline.set_extractor(DemoExtract("summary"))
    context = pipeline.run()
    print("ETL success:", pipeline.report.is_successful(strict=True))
    print("Total:", context.get_extract_data("total"))
    print(pipeline.report.to_audit_df())
    return


if __name__ == "__main__":
    main()
