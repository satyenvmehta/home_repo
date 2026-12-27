"""ETL coordination with the original snake_case API and Phase 4A/4B support."""

from __future__ import annotations

from base_lib.common.std import (
    ABC, abstractmethod, dataclass, field, datetime, Any, ClassVar, Dict, List, Optional,
    Union,
)

import pandas as pd

from base_lib.etl.base_etl import (
    ETLError as FoundationETLError,
    LoadResult as FoundationLoadResult,
    TransformResult as FoundationTransformResult,
    ExtractResult as FoundationExtractResult,
)
from base_lib.etl.base_load import BaseLoad as FoundationLoad


# ============================================================
# Common Models
# ============================================================

@dataclass
class ETLError:
    """Legacy snake_case ETL error record."""

    step: str
    message: str

    def __str__(self) -> str:
        result = f"[{self.step}] {self.message}"
        return result


@dataclass
class StepAudit:
    """Timing and status for one pipeline step."""

    step_name: str
    start_ts: datetime = field(default_factory=datetime.now)
    end_ts: Optional[datetime] = None
    status: str = "STARTED"
    row_count: int = 0
    details: Dict[str, Any] = field(default_factory=dict)

    def complete(self, status: str = "SUCCESS", row_count: int = 0, **kwargs) -> None:
        self.end_ts = datetime.now(self.start_ts.tzinfo)
        self.status = status
        self.row_count = row_count
        self.details.update(kwargs)
        return

    @property
    def duration_seconds(self) -> Optional[float]:
        result = None
        if self.end_ts is not None:
            elapsed = self.end_ts - self.start_ts
            result = elapsed.total_seconds()
        return result


@dataclass
class LoadResult:
    """Legacy load result; the coordinator also accepts the 4A result."""

    name: str
    load_type: str
    raw_data: Any = None
    prepared_data: Optional[pd.DataFrame] = None
    row_count: int = 0
    is_valid: bool = False
    errors: List[ETLError] = field(default_factory=list)

    def add_error(self, step: str, message: str) -> None:
        error = ETLError(step=step, message=message)
        self.errors.append(error)
        return

    @property
    def has_errors(self) -> bool:
        result = len(self.errors) > 0
        return result


@dataclass
class TransformResult:
    """Legacy transform result; the coordinator also accepts the 4A result."""

    name: str
    output_data: Optional[pd.DataFrame] = None
    row_count: int = 0
    is_valid: bool = False
    errors: List[ETLError] = field(default_factory=list)

    def add_error(self, step: str, message: str) -> None:
        error = ETLError(step=step, message=message)
        self.errors.append(error)
        return

    @property
    def has_errors(self) -> bool:
        result = len(self.errors) > 0
        return result


@dataclass
class ExtractResult:
    """Legacy extract result; the coordinator also accepts the 4A result."""

    name: str
    outputs: Dict[str, Any] = field(default_factory=dict)
    is_valid: bool = False
    errors: List[ETLError] = field(default_factory=list)

    def add_error(self, step: str, message: str) -> None:
        error = ETLError(step=step, message=message)
        self.errors.append(error)
        return

    @property
    def has_errors(self) -> bool:
        result = len(self.errors) > 0
        return result


@dataclass
class ETLContext:
    """Shared pipeline state with the original snake_case interface."""

    ref_data: Dict[str, pd.DataFrame] = field(default_factory=dict)
    main_data: Dict[str, pd.DataFrame] = field(default_factory=dict)

    ref_objects: Dict[str, List[Any]] = field(default_factory=dict)
    main_objects: Dict[str, List[Any]] = field(default_factory=dict)

    derived_data: Dict[str, pd.DataFrame] = field(default_factory=dict)
    transformed_data: Optional[pd.DataFrame] = None
    extract_data: Dict[str, Any] = field(default_factory=dict)
    ref_output_objects: Dict[str, Any] = field(default_factory=dict, kw_only=True)
    main_output_objects: Dict[str, Any] = field(default_factory=dict, kw_only=True)

    def get_ref(self, name: str) -> pd.DataFrame:
        if name not in self.ref_data:
            raise KeyError(f"Reference data '{name}' not found")
        df = self.ref_data[name]
        return df

    def get_main(self, name: str) -> pd.DataFrame:
        if name not in self.main_data:
            raise KeyError(f"Main data '{name}' not found")
        df = self.main_data[name]
        return df

    def get_derived(self, name: str) -> pd.DataFrame:
        if name not in self.derived_data:
            raise KeyError(f"Derived data '{name}' not found")
        df = self.derived_data[name]
        return df

    def get_ref_output(self, name: str) -> Any:
        output = self.ref_output_objects[name]
        return output

    def get_main_output(self, name: str) -> Any:
        output = self.main_output_objects[name]
        return output

    def reset(self) -> None:
        """Explicitly clear the shared context before a fresh pipeline run."""
        self.ref_data.clear()
        self.main_data.clear()
        self.ref_objects.clear()
        self.main_objects.clear()
        self.ref_output_objects.clear()
        self.main_output_objects.clear()
        self.derived_data.clear()
        self.extract_data.clear()
        self.transformed_data = None
        return


@dataclass
class ETLReport:
    """Execution report with optional strict completion checks."""

    etl_name: str
    audits: List[StepAudit] = field(default_factory=list)
    errors: List[ETLError] = field(default_factory=list)

    def add_audit(self, audit: StepAudit) -> None:
        self.audits.append(audit)
        return

    def add_error(self, step: str, message: str) -> None:
        error = ETLError(step=step, message=message)
        self.errors.append(error)
        return

    @property
    def is_success(self) -> bool:
        """Preserve the original no-errors success check."""
        result = len(self.errors) == 0
        return result

    def is_successful(self, strict: bool = False) -> bool:
        """Optionally require completed, successful audits in addition to no errors."""
        result = self.is_success
        if strict:
            result = result and bool(self.audits) and all(
                audit.status == "SUCCESS" and audit.end_ts is not None
                for audit in self.audits
            )
        return result

    def to_audit_df(self) -> pd.DataFrame:
        """Return a tabular audit report using the original snake_case names."""
        columns = ["step_name", "start_ts", "end_ts", "status",
                   "row_count", "duration_seconds", "details"]
        rows = []
        for audit in self.audits:
            row = {
                "step_name": audit.step_name,
                "start_ts": audit.start_ts,
                "end_ts": audit.end_ts,
                "status": audit.status,
                "row_count": audit.row_count,
                "duration_seconds": audit.duration_seconds,
                "details": audit.details.copy(),
            }
            rows.append(row)
        df = pd.DataFrame.from_records(rows, columns=columns)
        return df


# ============================================================
# BaseLoad
# ============================================================

@dataclass
class BaseLoad(ABC):
    """Legacy snake_case loader, retained for existing applications."""

    name: str
    required_columns: List[str] = field(default_factory=list)
    load_type: str = "main"   # ref or main

    target_class: Optional[type] = None
    object_list: Optional[List[Any]] = field(default=None, init=False)

    def run(self) -> LoadResult:
        result = LoadResult(name=self.name, load_type=self.load_type)

        raw_data = self.load_raw()
        result.raw_data = raw_data

        self.validate_raw(raw_data, result)
        if result.has_errors:
            return result

        prepared_df = self.create_prepared(raw_data)
        self.validate_prepared(prepared_df, result)
        if result.has_errors:
            return result

        if self.target_class:
            obj_list = self.convert_to_objects(prepared_df, result)
            if result.has_errors:
                return result

            self.object_list = obj_list
            self.validate_objects(obj_list, result)
            if result.has_errors:
                return result

        result.prepared_data = prepared_df
        result.row_count = len(prepared_df)
        result.is_valid = True
        return result

    def convert_to_objects(
            self,
            df: pd.DataFrame,
            result: LoadResult
    ) -> List[Any]:
        objects = []

        try:
            records = df.to_dict(orient="records")

            for idx, rec in enumerate(records):
                try:
                    # if isinstance(self.target_class, type):
                    obj = self.target_class.from_dict(rec)
                    objects.append(obj)
                except Exception as ex:
                    result.add_error(
                        "convert_to_objects",
                        f"{self.name}: row {idx} failed: {str(ex)}"
                    )

        except Exception as ex:
            result.add_error("convert_to_objects", str(ex))

        return objects

    def validate_objects(self, objects: List[Any], result: LoadResult) -> None:
        if not objects:
            result.add_error("validate_objects", f"{self.name}: no objects created")
        return

    @abstractmethod
    def load_raw(self) -> Any:
        raise NotImplementedError

    @abstractmethod
    def create_prepared(self, raw_data: Any) -> pd.DataFrame:
        raise NotImplementedError

    def validate_raw(self, raw_data: Any, result: LoadResult) -> None:
        if raw_data is None:
            result.add_error("validate_raw", f"{self.name}: raw data is None")
        return

    def validate_prepared(self, df: pd.DataFrame, result: LoadResult) -> None:
        if df is None:
            result.add_error("validate_prepared", f"{self.name}: prepared data is None")
            return

        if not isinstance(df, pd.DataFrame):
            result.add_error("validate_prepared", f"{self.name}: prepared data must be DataFrame")
            return

        missing_cols = [col for col in self.required_columns if col not in df.columns]
        if missing_cols:
            result.add_error(
                "validate_prepared", f"{self.name}: missing required columns {missing_cols}"
            )
        return


# ============================================================
# Concrete Loads
# ============================================================

@dataclass
class DataFrameLoad(BaseLoad):
    """Legacy in-memory DataFrame loader."""

    source_df: pd.DataFrame = field(default_factory=pd.DataFrame)

    def load_raw(self) -> Any:
        df = self.source_df.copy()
        return df

    def create_prepared(self, raw_data: Any) -> pd.DataFrame:
        df = raw_data.copy()
        df.columns = [str(col).strip() for col in df.columns]
        return df


@dataclass
class CSVLoad(BaseLoad):
    """Legacy CSV loader."""

    file_path: str = ""
    read_csv_kwargs: Dict[str, Any] = field(default_factory=dict)

    def load_raw(self) -> Any:
        df = pd.read_csv(self.file_path, **self.read_csv_kwargs)
        return df

    def create_prepared(self, raw_data: Any) -> pd.DataFrame:
        df = raw_data.copy()
        df.columns = [str(col).strip() for col in df.columns]
        return df



# ============================================================
# BaseETL
# ============================================================

@dataclass
class BaseTransform(ABC):
    """Contract for application-specific transformations."""

    name: str

    @abstractmethod
    def run(self, context: ETLContext) -> Union[TransformResult, FoundationTransformResult]:
        raise NotImplementedError


@dataclass
class BaseExtract(ABC):
    """Contract for application-specific output delivery."""

    name: str

    @abstractmethod
    def run(self, context: ETLContext) -> Union[ExtractResult, FoundationExtractResult]:
        raise NotImplementedError


@dataclass
class BaseETL:
    """Coordinate reference loads, main loads, transformation and extraction."""

    name: str
    ref_loads: Dict[str, Union[BaseLoad, FoundationLoad]] = field(default_factory=dict)
    main_loads: Dict[str, Union[BaseLoad, FoundationLoad]] = field(default_factory=dict)
    context: ETLContext = field(default_factory=ETLContext)
    report: ETLReport = field(init=False)

    # Legacy applications may assign these directly or define them on subclasses.
    # ClassVar defaults avoid changing the original dataclass constructor.
    transformer: ClassVar[Optional[BaseTransform]] = None
    extractor: ClassVar[Optional[BaseExtract]] = None

    # Keyword-only run options preserve the existing positional constructor.
    reset_on_run: bool = field(default=False, kw_only=True)
    raise_on_error: bool = field(default=True, kw_only=True)

    def __post_init__(self) -> None:
        self.report = ETLReport(etl_name=self.name)
        return

    def add_ref_load(self, load: Union[BaseLoad, FoundationLoad]) -> None:
        if isinstance(load, FoundationLoad):
            load.LoadType = "ref"
            name = load.Name
        else:
            load.load_type = "ref"
            name = load.name
        self.ref_loads[name] = load
        return

    def add_main_load(self, load: Union[BaseLoad, FoundationLoad]) -> None:
        if isinstance(load, FoundationLoad):
            load.LoadType = "main"
            name = load.Name
        else:
            load.load_type = "main"
            name = load.name
        self.main_loads[name] = load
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
            if isinstance(error, FoundationETLError):
                self.report.add_error(error.Step, error.Message)
            else:
                self.report.add_error(error.step, error.message)
        return

    def _run_load_group(
            self,
            loads: Dict[str, Union[BaseLoad, FoundationLoad]],
            target_dict: Dict[str, pd.DataFrame],
            group_name: str
    ) -> None:
        for load_name, load_obj in loads.items():
            audit = StepAudit(step_name=f"{group_name}.{load_name}")

            try:
                result = load_obj.run()

                foundation_result = isinstance(result, FoundationLoadResult)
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
                if objects:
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
        audit = StepAudit(step_name=name)

        try:
            if self.transformer is None:
                raise ValueError("Transformer is not configured")

            result = self.transformer.run(self.context)

            foundation_result = isinstance(result, FoundationTransformResult)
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
        audit = StepAudit(step_name=name)

        try:
            if self.extractor is None:
                raise ValueError("Extractor is not configured")

            result = self.extractor.run(self.context)

            foundation_result = isinstance(result, FoundationExtractResult)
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
