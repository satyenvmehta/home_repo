"""Shared ETL result, context and audit objects.

Keep this module independent of application-specific imports. CSV and
DataFrame loaders build on these dataclasses in base_load.py.
"""

import pathlib
from base_lib.common.std import dataclass, field, datetime, Any, ClassVar, Optional

import pandas as pd

from base_lib.core.base_classes import BaseObject


@dataclass
class BaseETLObject(BaseObject):
    """Common base for ETL records, retaining BaseObject functionality."""
    pass


@dataclass
class ETLError(BaseETLObject):
    """Record a processing step and its error message."""

    Step: str
    Message: str

    def __str__(self) -> str:
        result = f"[{self.Step}] {self.Message}"
        return result


@dataclass
class FilePath(BaseObject):
    """Provide file validation, CSV reading and modification timestamps."""

    path: pathlib.Path

    def __post_init__(self):
        super().__post_init__()
        self.path = pathlib.Path(self.path)
        return

    def isValid(self) -> bool:
        result = self.path.exists() and self.path.is_file()
        return result

    def read_file(self, **kwargs) -> pd.DataFrame:
        df = pd.read_csv(self.path, **kwargs)
        return df

    def get_file_mod_time(self) -> datetime:
        stat = self.path.stat()
        result = datetime.fromtimestamp(stat.st_mtime)
        return result


@dataclass
class LoadResult(BaseETLObject):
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

    def add_error(self, step: str, message: str, invalidate: bool = False) -> None:
        """Record an error; optionally mark the result invalid immediately."""
        error = ETLError(Step=step, Message=message)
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


@dataclass
class CollectionLoadResult(LoadResult):
    """Opt-in result carrying a domain collection as a real dataclass field."""

    OutputObject: Any = field(default=None, kw_only=True)


@dataclass
class TransformResult(BaseETLObject):
    """Carry transformed data and its validation status."""

    Name: str
    OutputData: Optional[pd.DataFrame] = None
    RowCount: int = 0
    IsValid: bool = False
    Errors: list = field(default_factory=list)

    def add_error(self, step: str, message: str, invalidate: bool = False) -> None:
        """Record an error; optionally mark the result invalid immediately."""
        error = ETLError(Step=step, Message=message)
        self.Errors.append(error)
        if invalidate:
            self.IsValid = False
        return

    @property
    def HasErrors(self) -> bool:
        result = len(self.Errors) > 0
        return result

    @property
    def IsSuccess(self) -> bool:
        result = self.IsValid and not self.HasErrors
        return result


@dataclass
class ExtractResult(BaseETLObject):
    """Carry named outputs and the status of the delivery stage."""

    Name: str
    Outputs: dict = field(default_factory=dict)
    IsValid: bool = False
    Errors: list = field(default_factory=list)

    def add_error(self, step: str, message: str, invalidate: bool = False) -> None:
        """Record an error; optionally mark the result invalid immediately."""
        error = ETLError(Step=step, Message=message)
        self.Errors.append(error)
        if invalidate:
            self.IsValid = False
        return

    @property
    def HasErrors(self) -> bool:
        result = len(self.Errors) > 0
        return result

    @property
    def IsSuccess(self) -> bool:
        result = self.IsValid and not self.HasErrors
        return result


@dataclass
class ETLContext(BaseETLObject):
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


@dataclass
class StepAudit(BaseETLObject):
    """Track the start, end, status, row count and details for one step."""

    StepName: str
    StartTs: datetime = field(default_factory=datetime.now)
    EndTs: Optional[datetime] = None
    Status: str = "STARTED"
    RowCount: int = 0
    Details: dict = field(default_factory=dict)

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
class ETLReport(BaseETLObject):
    """Collect audits and errors for a single pipeline execution."""

    EtlName: str
    Audits: list = field(default_factory=list)
    Errors: list = field(default_factory=list)

    def add_audit(self, audit: StepAudit) -> None:
        self.Audits.append(audit)
        return

    def add_error(self, step: str, message: str) -> None:
        error = ETLError(Step=step, Message=message)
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

    def is_success(self, strict: bool = False) -> bool:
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
