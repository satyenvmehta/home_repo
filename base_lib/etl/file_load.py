"""Read a local file without requiring callers to select a format-specific loader."""

from __future__ import annotations

import pandas as pd

from base_lib.common.std import dataclass, field, Path, Optional
from base_lib.etl.base_load import BaseLoad, CSVLoad, ExcelLoad
from base_lib.etl.etl_models import FilePath as ETLFilePath, LoadResult, StepAudit


@dataclass
class LoadFile(BaseLoad):
    """Select the reader by file extension and run the common BaseLoad workflow.

    FilePath accepts a string, pathlib.Path or ETL FilePath. Name defaults to
    the file stem. Dataclass defaults are respected when a column is absent.
    ReadOptions is passed to the selected reader; SheetName applies to Excel.
    """

    Name: str = ""
    FilePath: str | Path | ETLFilePath = field(kw_only=True)
    UseDataclassDefaults: bool = field(default=True, kw_only=True)
    SheetName: str | int = field(default=0, kw_only=True)
    fld_sep: str = field(default=",", kw_only=True)
    ReadOptions: dict = field(default_factory=dict, kw_only=True)
    PreserveRawRows: bool = field(default=False, kw_only=True)
    Audit: Optional[StepAudit] = field(default=None, init=False, repr=False, compare=False)

    def __post_init__(self):
        super().__post_init__()
        if not isinstance(self.FilePath, ETLFilePath):
            self.FilePath = ETLFilePath(self.FilePath)
        if not self.Name:
            self.Name = self.FilePath.path.stem
        return

    def load_raw(self) -> pd.DataFrame:
        """Delegate only the reading step; BaseLoad handles object conversion."""
        suffix = self.FilePath.path.suffix.lower()
        if suffix == ".csv":
            reader = CSVLoad(
                Name=self.Name, FilePath=self.FilePath, fld_sep=self.fld_sep,
                PreserveRawRows=self.PreserveRawRows, ReadCsvKwargs=self.ReadOptions,
            )
        elif suffix in (".xls", ".xlsx", ".xlsm"):
            if suffix == ".xls" and self.PreserveRawRows:
                raise ValueError("Raw-row Excel mode requires .xlsx or .xlsm")
            reader = ExcelLoad(
                Name=self.Name, FilePath=self.FilePath, SheetName=self.SheetName,
                PreserveRawRows=self.PreserveRawRows, ReadExcelKwargs=self.ReadOptions,
            )
        else:
            raise ValueError(f"Unsupported file extension: {suffix or '(none)'}")
        df = reader.load_raw()
        return df

    def create_prepared(self, raw_data: pd.DataFrame) -> pd.DataFrame:
        df = self._prepare_dataframe(raw_data)
        return df

    def run(self) -> LoadResult:
        """Load one file and retain its audit, without requiring a BaseETL."""
        group = "reference_loads" if self.LoadType == "ref" else "main_loads"
        self.Audit = StepAudit(f"{group}.{self.Name}")
        try:
            result = super().run()
            status = "SUCCESS" if result.IsSuccess else "FAILED"
            self.Audit.complete(status=status, row_count=result.RowCount)
        except BaseException:
            self.Audit.complete(status="FAILED")
            raise
        return result


def main():
    """Read a CSV and an Excel file into the same typed collection."""
    from tempfile import TemporaryDirectory

    @dataclass
    class Example:
        symbol: str
        quantity: int = 1

    with TemporaryDirectory() as directory:
        root = Path(directory)
        csv_file = root / "example.csv"
        excel_file = root / "example.xlsx"
        data = pd.DataFrame({"symbol": ["AAPL", "MSFT"]})
        data.to_csv(csv_file, index=False)
        data.to_excel(excel_file, index=False)

        records = []
        for file in (csv_file, excel_file):
            loader = LoadFile(FilePath=file, TargetClass=Example)
            result = loader.run()
            if not result.IsSuccess:
                raise ValueError(result.Errors)
            records.extend(result.ObjectList)
        print(records)
    return


if __name__ == "__main__":
    main()
