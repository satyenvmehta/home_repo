"""Compatibility layer for the original snake_case ETL API.

New code should import from base_lib.etl. Legacy dataclass field names,
constructor order, result validity behavior and audit columns are preserved.
The old loading hooks stay here for subclasses relying on their exact contract.
"""
from __future__ import annotations

from base_lib.common.std import (
    ABC, abstractmethod, dataclass, field, datetime, Any, ClassVar, Dict, List, Optional,
)
import pandas as pd
from base_lib.etl.etl_models import (
    ETLError as FoundationETLError, LoadResult as FoundationLoadResult,
    TransformResult as FoundationTransformResult, ExtractResult as FoundationExtractResult,
    _alias, _ErrorBehavior, _ResultBehavior, _ContextBehavior, _AuditBehavior, _ReportBehavior,
)
from base_lib.etl.base_load import BaseLoad as FoundationLoad, _prepare_dataframe
from base_lib.etl.base_transform import BaseTransform
from base_lib.etl.base_extract import BaseExtract
from base_lib.etl.base_etl import BaseETL as CanonicalBaseETL


@dataclass
class ETLError(_ErrorBehavior):
    """Legacy snake_case ETL error record."""

    step: str
    message: str

    Step = _alias("step")
    Message = _alias("message")


@dataclass
class StepAudit(_AuditBehavior):
    """Timing and status for one pipeline step."""

    step_name: str
    start_ts: datetime = field(default_factory=datetime.now)
    end_ts: Optional[datetime] = None
    status: str = "STARTED"
    row_count: int = 0
    details: Dict[str, Any] = field(default_factory=dict)

    StepName = _alias("step_name")
    StartTs = _alias("start_ts")
    EndTs = _alias("end_ts")
    Status = _alias("status")
    RowCount = _alias("row_count")
    Details = _alias("details")


@dataclass
class LoadResult(_ResultBehavior):
    """Legacy load result; the coordinator also accepts the 4A result."""

    name: str
    load_type: str
    raw_data: Any = None
    prepared_data: Optional[pd.DataFrame] = None
    row_count: int = 0
    is_valid: bool = False
    errors: List[ETLError] = field(default_factory=list)

    Errors = _alias("errors")
    IsValid = _alias("is_valid")
    _error_type = ETLError


@dataclass
class TransformResult(_ResultBehavior):
    """Legacy transform result; the coordinator also accepts the 4A result."""

    name: str
    output_data: Optional[pd.DataFrame] = None
    row_count: int = 0
    is_valid: bool = False
    errors: List[ETLError] = field(default_factory=list)

    Errors = _alias("errors")
    IsValid = _alias("is_valid")
    _error_type = ETLError


@dataclass
class ExtractResult(_ResultBehavior):
    """Legacy extract result; the coordinator also accepts the 4A result."""

    name: str
    outputs: Dict[str, Any] = field(default_factory=dict)
    is_valid: bool = False
    errors: List[ETLError] = field(default_factory=list)

    Errors = _alias("errors")
    IsValid = _alias("is_valid")
    _error_type = ETLError


@dataclass
class ETLContext(_ContextBehavior):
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

    RefData = _alias("ref_data")
    MainData = _alias("main_data")
    RefObjects = _alias("ref_objects")
    MainObjects = _alias("main_objects")
    DerivedData = _alias("derived_data")
    ExtractData = _alias("extract_data")
    TransformedData = _alias("transformed_data")
    RefOutputObjects = _alias("ref_output_objects")
    MainOutputObjects = _alias("main_output_objects")


@dataclass
class ETLReport(_ReportBehavior):
    """Execution report with optional strict completion checks."""

    etl_name: str
    audits: List[StepAudit] = field(default_factory=list)
    errors: List[ETLError] = field(default_factory=list)

    EtlName = _alias("etl_name")
    Audits = _alias("audits")
    Errors = _alias("errors")
    _error_type = ETLError

    @property
    def is_success(self) -> bool:
        result = self.IsSuccess
        return result

    def to_audit_df(self) -> pd.DataFrame:
        df = super().to_audit_df()
        df = df.rename(columns={"StepName": "step_name", "StartTs": "start_ts",
                                "EndTs": "end_ts", "Status": "status",
                                "RowCount": "row_count", "DurationSeconds": "duration_seconds",
                                "Details": "details"})
        return df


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
        df = _prepare_dataframe(raw_data)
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
        df = _prepare_dataframe(raw_data)
        return df


@dataclass
class BaseETL(CanonicalBaseETL):
    """Use the one coordinator with legacy context/report/audit field names."""

    context: ETLContext = field(default_factory=ETLContext)
    report: ETLReport = field(init=False)
    _report_type: ClassVar[type] = ETLReport
    _audit_type: ClassVar[type] = StepAudit


__all__ = [
    "ETLError", "StepAudit", "LoadResult", "TransformResult", "ExtractResult",
    "ETLContext", "ETLReport", "BaseLoad", "DataFrameLoad", "CSVLoad",
    "BaseTransform", "BaseExtract", "BaseETL",
]
