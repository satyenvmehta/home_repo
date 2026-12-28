"""Reusable ETL loaders for CSV, Excel and in-memory DataFrames.

Business-specific loaders can override the existing preparation, validation
and conversion methods without changing the overall loading workflow.
"""

from __future__ import annotations

from base_lib.common.std import (
    ABC, abstractmethod, MISSING, dataclass, field, fields, Any, Callable, Optional, Path,
)
from inspect import Parameter, signature

import pandas as pd

from base_lib.core.base_classes import BaseObject, BaseString, BaseInt, is_missing
from base_lib.etl.etl_models import BaseETLObject, LoadResult, CollectionLoadResult, FilePath as ETLFilePath


def _prepare_dataframe(raw_data: pd.DataFrame) -> pd.DataFrame:
    """Copy the source and normalize header whitespace for both loader APIs."""
    df = raw_data.copy()
    df.columns = [str(col).strip() for col in df.columns]
    return df


def _get_read_source(source: Any) -> Any:
    """Validate explicit FilePath values; pass existing reader inputs unchanged.

    Pandas also accepts URLs and file-like buffers. Do not reinterpret a
    plain string or other existing input as a local path automatically.
    """
    if isinstance(source, ETLFilePath):
        result = source.require_file()
    else:
        result = source
    return result


@dataclass
class BaseLoad(BaseETLObject, ABC):
    """Orchestrate source loading, validation and optional object conversion."""

    Name: str
    RequiredColumns: list = field(default_factory=list)
    LoadType: str = "main"
    TargetClass: Optional[type] = None
    ObjectList: Optional[list] = None

    # Keyword-only fields preserve the positional constructors of subclasses.
    ColumnMap: dict = field(default_factory=dict, kw_only=True)
    CaptureExceptions: bool = field(default=False, kw_only=True)
    ClearObjectListOnRun: bool = field(default=False, kw_only=True)
    UseDataclassDefaults: bool = field(default=False, kw_only=True)
    RejectDuplicateColumns: bool = field(default=False, kw_only=True)
    # A class constructor or factory accepting the validated list of records.
    CollectionFactory: Optional[Callable[[list], Any]] = field(default=None, kw_only=True)
    # Optional configuration for irregular input, without subclassing a loader.
    ObjectDataFactory: Optional[Callable[[pd.DataFrame], pd.DataFrame]] = field(default=None, kw_only=True)
    AllowEmptyObjects: bool = field(default=False, kw_only=True)

    def run(self) -> LoadResult:
        """Execute the existing load stages and return their result.

        By default unexpected exceptions propagate, as in the original loader.
        Enable CaptureExceptions to return those errors in LoadResult instead.
        """
        if self.CollectionFactory is not None:
            result = CollectionLoadResult(Name=self.Name, LoadType=self.LoadType)
        else:
            result = LoadResult(Name=self.Name, LoadType=self.LoadType)

        # Some existing callers intentionally keep the last successful objects.
        if self.ClearObjectListOnRun:
            self.ObjectList = None

        step = "load_raw"

        try:
            if self.CollectionFactory is not None:
                step = "validate_configuration"
                if self.TargetClass is None or not callable(self.CollectionFactory):
                    raise ValueError(f"{self.Name}: CollectionFactory requires TargetClass and a callable factory")

            step = "load_raw"
            raw_data = self.load_raw()
            result.RawData = raw_data

            step = "validate_raw"
            self.validate_raw(raw_data=raw_data, result=result)
            if result.HasErrors:
                return result

            step = "create_prepared"
            prepared_df = self.create_prepared(raw_data=raw_data)

            # Map the prepared source names to application/dataclass names
            # before validating the required columns.
            if self.ColumnMap and isinstance(prepared_df, pd.DataFrame):
                step = "column_mapping"
                prepared_df = prepared_df.rename(columns=self.ColumnMap)

            step = "validate_prepared"
            self.validate_prepared(df=prepared_df, result=result)
            if result.HasErrors:
                return result

            if self.TargetClass is not None:
                # Applications may select/clean the object input without changing
                # the prepared diagnostic table or the generic conversion logic.
                step = "prepare_object_data"
                object_df = self.prepare_object_data(df=prepared_df)
                step = "convert_to_objects"
                object_list = self.convert_to_objects(df=object_df, result=result)
                if result.HasErrors:
                    return result

                step = "validate_objects"
                self.validate_objects(object_list=object_list, result=result)
                if result.HasErrors:
                    return result

                # Publish neither a new list nor a collection until both are ready.
                if self.CollectionFactory is not None:
                    step = "create_collection"
                    output_object = self.create_collection(object_list=object_list)
                    if output_object is None:
                        raise ValueError(f"{self.Name}: CollectionFactory returned None")
                    result.OutputObject = output_object

                self.ObjectList = object_list
                result.ObjectList = object_list

            result.PreparedData = prepared_df
            result.RowCount = len(prepared_df)
            result.IsValid = True

        except Exception as ex:
            if not self.CaptureExceptions:
                raise
            # Record the actual failing stage without masking the error type.
            message = f"{self.Name}: {type(ex).__name__}: {ex}"
            result.add_error(step, message, invalidate=True)

        return result

    def create_collection(self, object_list: list) -> Any:
        """Construct the application collection without re-reading the source.

        Pass a shallow copy so sorting/filtering the collection's list does not
        change ObjectList. Individual record objects retain their identity.
        """
        records = list(object_list)
        output_object = self.CollectionFactory(records)
        return output_object

    def prepare_object_data(self, df: pd.DataFrame) -> pd.DataFrame:
        """Supply rows for TargetClass conversion; default to the prepared table.

        Optionally configure ObjectDataFactory for domain-specific row selection
        when PreparedData must remain available for diagnostics and audit counts.
        Object creation itself remains in convert_to_objects().
        """
        if self.ObjectDataFactory is None:
            result = df
        else:
            result = self.ObjectDataFactory(df)
        return result

    @abstractmethod
    def load_raw(self) -> Any:
        """Read the raw source data."""
        raise NotImplementedError

    @abstractmethod
    def create_prepared(self, raw_data: Any) -> pd.DataFrame:
        """Normalize source data into a DataFrame."""
        raise NotImplementedError

    def validate_raw(self, raw_data: Any, result: LoadResult) -> None:
        if raw_data is None:
            result.add_error("validate_raw", f"{self.Name}: raw data is None")
        return

    def validate_prepared(self, df: pd.DataFrame, result: LoadResult) -> None:
        if df is None:
            result.add_error("validate_prepared", f"{self.Name}: prepared data is None")
            return

        if not isinstance(df, pd.DataFrame):
            result.add_error(
                "validate_prepared", f"{self.Name}: prepared data must be pandas DataFrame"
            )
            return

        missing_cols = [col for col in self.RequiredColumns if col not in df.columns]
        if missing_cols:
            result.add_error(
                "validate_prepared",
                f"{self.Name}: missing required columns: {missing_cols}",
            )

        # When mapping is requested, reject name collisions rather than silently
        # dropping or overwriting duplicate columns during record conversion.
        if self.ColumnMap or self.RejectDuplicateColumns:
            duplicates = df.columns[df.columns.duplicated()].unique().tolist()
            if duplicates:
                result.add_error(
                    "validate_prepared",
                    f"{self.Name}: duplicate prepared columns: {duplicates}",
                )

        return

    def convert_to_objects(self, df: pd.DataFrame, result: LoadResult) -> list:
        """Convert records independently and collect errors for rejected rows."""
        object_list = []

        if self.TargetClass is None:
            return object_list

        rows = df.to_dict(orient="records")

        for i, row in enumerate(rows):
            try:
                obj = self.create_object_from_row(row=row)
                object_list.append(obj)
            except Exception as ex:
                # Keep the original zero-based row position and include the
                # DataFrame index to make the failing source row easier to locate.
                message = (
                    f"{self.Name}: row {i} conversion failed: {ex}"
                    f" (source index={df.index[i]!r})"
                )
                result.add_error("convert_to_objects", message)

        return object_list

    def create_object_from_row(self, row: dict) -> Any:
        """Map a row to the target dataclass using its existing factory, if any."""
        if self.TargetClass is None:
            raise ValueError(f"{self.Name}: TargetClass is None")

        target_fields = self.get_target_class_field_names()
        factory = getattr(self.TargetClass, "from_dict", None)

        if not hasattr(self.TargetClass, "from_dict"):
            # Plain dataclasses cannot accept init=False/ClassVar fields as
            # constructor arguments. Respect custom **kwargs constructors.
            parameters = signature(self.TargetClass).parameters
            accepts_kwargs = any(
                p.kind == Parameter.VAR_KEYWORD for p in parameters.values()
            )
            if not accepts_kwargs:
                target_fields = [
                    name for name in target_fields
                    if name in parameters
                    and parameters[name].kind in (
                        Parameter.POSITIONAL_OR_KEYWORD, Parameter.KEYWORD_ONLY
                    )
                ]

        default_fields = set()
        if self.UseDataclassDefaults:
            default_fields = {
                f.name for f in fields(self.TargetClass)
                if f.init and (f.default is not MISSING or f.default_factory is not MISSING)
            }

        mapped_row = {}

        for field_name in target_fields:
            # Omit only genuinely absent fields with defaults. Explicit None
            # and NaN still become None, so callers can distinguish missing keys.
            if field_name not in row and field_name in default_fields:
                continue
            mapped_row[field_name] = self.normalize_row_value(row.get(field_name, None))

        if hasattr(self.TargetClass, "from_dict"):
            obj = factory(mapped_row)
        else:
            obj = self.TargetClass(**mapped_row)

        return obj

    def normalize_row_value(self, value: Any) -> Any:
        """Convert scalar pandas missing values without treating lists as scalars."""
        if pd.api.types.is_scalar(value) and is_missing(value):
            result = None
        else:
            result = value
        return result

    def get_target_class_field_names(self) -> list:
        """Return the original dataclass field-name list for custom factories."""
        if self.TargetClass is None:
            return []

        if not hasattr(self.TargetClass, "__dataclass_fields__"):
            raise ValueError(
                f"{self.Name}: TargetClass {self.TargetClass} is not a dataclass"
            )

        field_names = list(self.TargetClass.__dataclass_fields__.keys())
        return field_names

    def validate_objects(self, object_list: list, result: LoadResult) -> None:
        if object_list is None:
            result.add_error("validate_objects", f"{self.Name}: object_list is None")
            return

        if len(object_list) == 0 and not self.AllowEmptyObjects:
            result.add_error("validate_objects", f"{self.Name}: no objects created")

        return

    def _prepare_dataframe(self, raw_data: pd.DataFrame) -> pd.DataFrame:
        """Copy the source and strip whitespace from column names."""
        df = _prepare_dataframe(raw_data)
        return df


@dataclass
class DataFrameLoad(BaseLoad):
    """Read and prepare a DataFrame without altering the caller's source."""

    SourceDf: Optional[pd.DataFrame] = None

    def load_raw(self) -> Any:
        if self.SourceDf is None:
            return None

        df = self.SourceDf.copy()
        return df

    def create_prepared(self, raw_data: Any) -> pd.DataFrame:
        df = self._prepare_dataframe(raw_data)
        return df


def _raw_rows_frame(rows) -> pd.DataFrame:
    """Keep each original record as one tuple, including empty/ragged rows."""
    values = [tuple(row) for row in rows]
    df = pd.DataFrame({"RawRow": pd.Series(values, dtype=object)})
    return df


@dataclass
class CSVLoad(BaseLoad):
    """Read a CSV using the existing separator and pandas read options."""

    FilePath: str | Path | ETLFilePath = ""
    fld_sep: str = ","
    ReadCsvKwargs: dict = field(default_factory=dict)
    PreserveRawRows: bool = field(default=False, kw_only=True)

    def _read_original_rows(self, read_kwargs: dict) -> pd.DataFrame:
        """Use Python's CSV parser when exact record shape matters."""
        import csv

        options = read_kwargs.copy()
        if "sep" in options and "delimiter" in options:
            raise ValueError(f"{self.Name}: specify sep or delimiter, not both")
        if "sep" in options:
            options["delimiter"] = options.pop("sep")
        encoding = options.pop("encoding", "utf-8-sig")
        encoding_errors = options.pop("encoding_errors", "strict")
        # Raw-row mode is intentional, not silently translating pandas options.
        supported = {"delimiter", "quotechar", "escapechar", "doublequote",
                     "skipinitialspace", "quoting", "strict", "dialect"}
        unknown = set(options) - supported
        if unknown:
            raise ValueError(f"{self.Name}: unsupported raw CSV options: {sorted(unknown)}")
        options.setdefault("strict", True)
        source = _get_read_source(self.FilePath)
        with open(source, "r", encoding=encoding, errors=encoding_errors, newline="") as handle:
            rows = csv.reader(handle, **options)
            df = _raw_rows_frame(rows)
        return df

    def load_raw(self) -> Any:
        # Do not modify the caller's dictionary. An explicit sep or delimiter
        # in ReadCsvKwargs takes precedence over the fallback fld_sep.
        read_kwargs = self.ReadCsvKwargs.copy()
        if "sep" not in read_kwargs and "delimiter" not in read_kwargs:
            read_kwargs["sep"] = self.fld_sep

        if self.PreserveRawRows:
            df = self._read_original_rows(read_kwargs)
        else:
            source = _get_read_source(self.FilePath)
            df = pd.read_csv(source, **read_kwargs)
        return df

    def create_prepared(self, raw_data: Any) -> pd.DataFrame:
        df = self._prepare_dataframe(raw_data)
        return df


@dataclass
class ExcelLoad(BaseLoad):
    """Read one Excel worksheet using the shared ETL load workflow.

    Use ReadExcelKwargs for pandas options such as header, usecols, dtype,
    keep_default_na and engine. Like CSVLoad, explicit reader options
    override the convenience setting without mutating the caller's dict.
    """

    FilePath: str | Path | ETLFilePath = ""
    SheetName: str | int = 0
    ReadExcelKwargs: dict = field(default_factory=dict)
    PreserveRawRows: bool = field(default=False, kw_only=True)

    def _read_original_rows(self, read_kwargs: dict) -> pd.DataFrame:
        """Read original worksheet tuples rather than pandas' padded table."""
        from openpyxl import load_workbook

        options = read_kwargs.copy()
        sheet = options.pop("sheet_name")
        data_only = options.pop("data_only", True)
        engine = options.pop("engine", "openpyxl")
        if engine != "openpyxl" or type(data_only) is not bool or options:
            raise ValueError(
                f"{self.Name}: raw Excel mode supports one sheet, openpyxl and data_only only"
            )
        source = _get_read_source(self.FilePath)
        workbook = load_workbook(source, read_only=True, data_only=data_only)
        try:
            names = workbook.sheetnames
            if type(sheet) is int:
                if sheet >= len(names):
                    raise ValueError(f"{self.Name}: Excel sheet index out of range")
                sheet = names[sheet]
            if sheet not in names:
                raise ValueError(f"{self.Name}: Excel sheet not found")
            rows = workbook[sheet].iter_rows(values_only=True)
            df = _raw_rows_frame(rows)
        finally:
            workbook.close()
        return df

    def load_raw(self) -> pd.DataFrame:
        read_kwargs = self.ReadExcelKwargs.copy()
        if "sheet_name" not in read_kwargs:
            read_kwargs["sheet_name"] = self.SheetName

        # BaseLoad expects one DataFrame, not pandas' dict of worksheets.
        sheet = read_kwargs["sheet_name"]
        if not ((type(sheet) is int and sheet >= 0)
                or (isinstance(sheet, str) and bool(sheet.strip()))):
            raise ValueError(
                f"{self.Name}: select one Excel sheet by name or non-negative index"
            )

        if self.PreserveRawRows:
            df = self._read_original_rows(read_kwargs)
        else:
            source = _get_read_source(self.FilePath)
            df = pd.read_excel(source, **read_kwargs)
        return df

    def create_prepared(self, raw_data: Any) -> pd.DataFrame:
        df = self._prepare_dataframe(raw_data)
        return df


def main():
    """Offline typed ExcelLoad example using a temporary synthetic workbook."""
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from base_lib.core.base_container_classes import BaseList

    @dataclass
    class Trade(BaseObject):
        Symbol: BaseString
        Quantity: BaseInt

    class Trades(BaseList):
        @classmethod
        def from_records(cls, records):
            result = cls()
            result.setBase(records)
            return result

    with TemporaryDirectory() as directory:
        path = Path(directory) / "example.xlsx"
        data = pd.DataFrame({" Symbol ": ["0002", "NA"], "Quantity": [2, 3]})
        data.to_excel(path, index=False, engine="openpyxl", sheet_name="Examples")

        file = ETLFilePath(path)
        loader = ExcelLoad(
            Name="example",
            FilePath=file,
            SheetName="Examples",
            RequiredColumns=["Symbol", "Quantity"],
            ReadExcelKwargs={"dtype": object, "keep_default_na": False},
            TargetClass=Trade,
            CollectionFactory=Trades.from_records,
        )
        result = loader.run()
        print("ExcelLoad success:", result.IsSuccess)
        print("File size (bytes):", file.get_file_size())
        print("Loaded symbols:", result.PreparedData["Symbol"].tolist())
        trades = result.OutputObject
        print("Trade collection size:", trades.size())
    return


if __name__ == "__main__":
    main()
