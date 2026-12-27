"""Canonical ETL data models and shared operations.

The snake_case compatibility dataclasses in prim_etl reuse these operations
while keeping their original constructor and field schemas.
"""

import pathlib
from base_lib.common.std import dataclass, field, datetime, Any, ClassVar, Optional

import pandas as pd

from base_lib.core.base_classes import BaseObject


def _alias(attribute):
    """Expose a second attribute spelling without duplicating stored state."""
    def get_value(instance):
        value = getattr(instance, attribute)
        return value

    def set_value(instance, value):
        setattr(instance, attribute, value)
        return

    result = property(get_value, set_value)
    return result


@dataclass
class BaseETLObject(BaseObject):
    """Common base for ETL records, retaining BaseObject functionality."""
    pass


class _ErrorBehavior:
    def __str__(self) -> str:
        result = f"[{self.Step}] {self.Message}"
        return result


@dataclass
class ETLError(BaseETLObject, _ErrorBehavior):
    """Record a processing step and its error message."""

    Step: str
    Message: str
    step = _alias("Step")
    message = _alias("Message")


@dataclass
class FilePath(BaseObject):
    """A local file path with validation and file metadata.

    CSVLoad and ExcelLoad accept this object directly. Reading formats stays
    with the loaders; read_file() is retained for older CSV callers.
    """

    path: pathlib.Path

    def __post_init__(self):
        super().__post_init__()
        self.path = pathlib.Path(self.path)
        return

    def isValid(self) -> bool:
        result = self.path.exists() and self.path.is_file()
        return result

    def __fspath__(self) -> str:
        """Support native Python APIs that accept os.PathLike objects."""
        result = str(self.path)
        return result

    def require_file(self) -> pathlib.Path:
        """Return the native path, rejecting missing/non-file inputs."""
        if not self.path.exists():
            raise FileNotFoundError(self.path)
        if self.path.is_dir():
            raise IsADirectoryError(self.path)
        if not self.path.is_file():
            raise ValueError(f"Not a regular file: {self.path}")
        result = self.path
        return result

    def get_file_size(self) -> int:
        """Return the current size in bytes (no cached metadata)."""
        path = self.require_file()
        result = path.stat().st_size
        return result

    def read_file(self, **kwargs) -> pd.DataFrame:
        df = pd.read_csv(self.path, **kwargs)
        return df

    def get_file_mod_time(self) -> datetime:
        stat = self.path.stat()
        result = datetime.fromtimestamp(stat.st_mtime)
        return result


class _ResultBehavior:
    _error_type = ETLError

    def add_error(self, step: str, message: str, invalidate: bool = False) -> None:
        """Record an error; optionally mark the result invalid immediately."""
        error = self._error_type(step, message)
        self.Errors.append(error)
        # Existing callers manage IsValid themselves; invalidation is opt-in.
        if invalidate:
            self.IsValid = False
        return

    @property
    def HasErrors(self) -> bool:
        result = len(self.Errors) > 0
        return result

    @property
    def IsSuccess(self) -> bool:
        """Success requires valid data and no recorded errors."""
        result = self.IsValid and not self.HasErrors
        return result

    @property
    def has_errors(self) -> bool:
        result = self.HasErrors
        return result


@dataclass
class LoadResult(BaseETLObject, _ResultBehavior):
    """Carry the source data, prepared rows, typed objects and load status."""

    Name: str
    LoadType: str
    RawData: Any = None
    PreparedData: Optional[pd.DataFrame] = None
    ObjectList: Optional[list] = None
    RowCount: int = 0
    IsValid: bool = False
    Errors: list = field(default_factory=list)
    # Keep the original dataclass field schema unchanged for legacy consumers.
    OutputObject: ClassVar[Any] = None


@dataclass
class CollectionLoadResult(LoadResult):
    """Opt-in result carrying a domain collection as a real dataclass field."""

    OutputObject: Any = field(default=None, kw_only=True)


@dataclass
class TransformResult(BaseETLObject, _ResultBehavior):
    """Carry transformed data and its validation status."""

    Name: str
    OutputData: Optional[pd.DataFrame] = None
    RowCount: int = 0
    IsValid: bool = False
    Errors: list = field(default_factory=list)


@dataclass
class ExtractResult(BaseETLObject, _ResultBehavior):
    """Carry named outputs and the status of the delivery stage."""

    Name: str
    Outputs: dict = field(default_factory=dict)
    IsValid: bool = False
    Errors: list = field(default_factory=list)


class _ContextBehavior:
    def get_ref_data(self, name: str) -> pd.DataFrame:
        if name not in self.RefData:
            raise KeyError(f"Reference data not found: {name}")
        df = self.RefData[name]
        return df

    def get_main_data(self, name: str) -> pd.DataFrame:
        if name not in self.MainData:
            raise KeyError(f"Main data not found: {name}")
        df = self.MainData[name]
        return df

    def get_ref_objects(self, name: str) -> list:
        if name not in self.RefObjects:
            raise KeyError(f"Reference objects not found: {name}")
        objects = self.RefObjects[name]
        return objects

    def get_main_objects(self, name: str) -> list:
        if name not in self.MainObjects:
            raise KeyError(f"Main objects not found: {name}")
        objects = self.MainObjects[name]
        return objects

    def get_derived_data(self, name: str) -> pd.DataFrame:
        if name not in self.DerivedData:
            raise KeyError(f"Derived data not found: {name}")
        df = self.DerivedData[name]
        return df

    def get_extract_data(self, name: str) -> Any:
        if name not in self.ExtractData:
            raise KeyError(f"Extract data not found: {name}")
        result = self.ExtractData[name]
        return result

    def get_ref_output(self, name: str) -> Any:
        output = self.RefOutputObjects[name]
        return output

    def get_main_output(self, name: str) -> Any:
        output = self.MainOutputObjects[name]
        return output

    def reset(self) -> None:
        """Explicitly clear all data before a fresh run."""
        # Clear in place to preserve the identity of each existing dictionary.
        self.RefData.clear()
        self.MainData.clear()
        self.RefObjects.clear()
        self.MainObjects.clear()
        self.RefOutputObjects.clear()
        self.MainOutputObjects.clear()
        self.DerivedData.clear()
        self.ExtractData.clear()
        self.TransformedData = None
        return

    # Existing transform/extract code uses these shorter accessors.
    get_ref = get_ref_data
    get_main = get_main_data
    get_derived = get_derived_data


@dataclass
class ETLContext(BaseETLObject, _ContextBehavior):
    """Share named DataFrames, typed records and outputs between ETL stages."""

    RefData: dict = field(default_factory=dict)
    MainData: dict = field(default_factory=dict)

    RefObjects: dict = field(default_factory=dict)
    MainObjects: dict = field(default_factory=dict)

    DerivedData: dict = field(default_factory=dict)
    ExtractData: dict = field(default_factory=dict)

    TransformedData: Optional[pd.DataFrame] = None
    RefOutputObjects: dict = field(default_factory=dict, kw_only=True)
    MainOutputObjects: dict = field(default_factory=dict, kw_only=True)
    ref_data = _alias("RefData")
    main_data = _alias("MainData")
    ref_objects = _alias("RefObjects")
    main_objects = _alias("MainObjects")
    derived_data = _alias("DerivedData")
    extract_data = _alias("ExtractData")
    transformed_data = _alias("TransformedData")
    ref_output_objects = _alias("RefOutputObjects")
    main_output_objects = _alias("MainOutputObjects")


class _AuditBehavior:
    def complete(self, status: str = "SUCCESS", row_count: int = 0, **kwargs) -> None:
        """Complete the step and retain any supplied audit details."""
        # Match the start timestamp's timezone, if it has one.
        self.EndTs = datetime.now(self.StartTs.tzinfo)
        self.Status = status
        self.RowCount = row_count
        self.Details.update(kwargs)
        return

    @property
    def duration_seconds(self) -> Optional[float]:
        """Elapsed seconds, or None if the step is still running."""
        result = None

        if self.EndTs is not None:
            elapsed = self.EndTs - self.StartTs
            result = elapsed.total_seconds()

        return result


@dataclass
class StepAudit(BaseETLObject, _AuditBehavior):
    """Track the start, end, status, row count and details for one step."""

    StepName: str
    StartTs: datetime = field(default_factory=datetime.now)
    EndTs: Optional[datetime] = None
    Status: str = "STARTED"
    RowCount: int = 0
    Details: dict = field(default_factory=dict)
    step_name = _alias("StepName")
    start_ts = _alias("StartTs")
    end_ts = _alias("EndTs")
    status = _alias("Status")
    row_count = _alias("RowCount")
    details = _alias("Details")


class _ReportBehavior:
    _error_type = ETLError

    def add_audit(self, audit: StepAudit) -> None:
        self.Audits.append(audit)
        return

    def add_error(self, step: str, message: str) -> None:
        error = self._error_type(step, message)
        self.Errors.append(error)
        return

    @property
    def HasErrors(self) -> bool:
        result = len(self.Errors) > 0
        return result

    @property
    def IsSuccess(self) -> bool:
        """Preserve the original error-list-only success check."""
        result = not self.HasErrors
        return result

    def is_successful(self, strict: bool = False) -> bool:
        """Optionally require at least one audit and all recorded steps to succeed."""
        result = self.IsSuccess

        if strict:
            # A new, unfinished or failed audit must not count as strict success.
            result = result and bool(self.Audits) and all(
                audit.Status == "SUCCESS" and audit.EndTs is not None
                for audit in self.Audits
            )

        return result

    def to_audit_df(self) -> pd.DataFrame:
        """Create a tabular audit report with stable column names."""
        columns = [
            "StepName", "StartTs", "EndTs", "Status",
            "RowCount", "DurationSeconds", "Details",
        ]
        rows = []

        for audit in self.Audits:
            row = {
                "StepName": audit.StepName,
                "StartTs": audit.StartTs,
                "EndTs": audit.EndTs,
                "Status": audit.Status,
                "RowCount": audit.RowCount,
                "DurationSeconds": audit.duration_seconds,
                "Details": audit.Details.copy(),
            }
            rows.append(row)

        df = pd.DataFrame.from_records(rows, columns=columns)
        return df


@dataclass
class ETLReport(BaseETLObject, _ReportBehavior):
    """Collect audits and errors for a single pipeline execution."""

    EtlName: str
    Audits: list = field(default_factory=list)
    Errors: list = field(default_factory=list)
    etl_name = _alias("EtlName")
    audits = _alias("Audits")
    errors = _alias("Errors")

    def is_success(self, strict: bool = False) -> bool:
        result = self.is_successful(strict=strict)
        return result


def main():
    """Offline example of file metadata, context and audit models."""
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as directory:
        path = pathlib.Path(directory) / "example.csv"
        path.write_text("Symbol,Quantity\nAAPL,2\n", encoding="utf-8")
        file = FilePath(path)
        print("Valid file:", file.isValid())
        print("Size (bytes):", file.get_file_size())
        print("Modified:", file.get_file_mod_time())

        context = ETLContext()
        context.MainData["trades"] = pd.read_csv(file.require_file())
        audit = StepAudit("load.trades")
        audit.complete(row_count=len(context.get_main("trades")))
        report = ETLReport("demo")
        report.add_audit(audit)
        print("Audit success:", report.is_successful(strict=True))
        print(report.to_audit_df())
    return


if __name__ == "__main__":
    main()
