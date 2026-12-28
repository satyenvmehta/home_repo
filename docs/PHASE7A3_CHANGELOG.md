# base_lib Phase 7A.3 - Unified LoadFile

This package is cumulative with the uncommitted TS1B.5B/B1/simplified
changes. It requires committed base_lib Phase 7A.2A and TS1B.5A.

## Public interface

    from base_lib import etl as E

    records = []
    for file in files:
        loader = E.LoadFile(FilePath=file, TargetClass=Record)
        result = loader.run()
        if not result.IsSuccess:
            raise ValueError(result.Errors)
        records.extend(result.ObjectList)

Record is the application's dataclass. FilePath may be a string,
pathlib.Path or E.FilePath. The loader Name defaults to the file stem.
UseDataclassDefaults defaults to True for this new class only. ColumnMap
is optional when the source headings and dataclass field names match.

LoadFile is a dataclass subclass of BaseLoad. The local file extension
determines which existing reader handles load_raw. BaseLoad performs
validation, column mapping, typed conversion and collection construction
once. The original CSVLoad, ExcelLoad, DataFrameLoad and BaseETL APIs
remain unchanged. LoadFile also works inside an existing BaseETL.

Optional parameters include SheetName (Excel only), ReadOptions (passed
to the selected reader), ColumnMap, RequiredColumns, PreserveRawRows,
ObjectDataFactory, AllowEmptyObjects, CollectionFactory, and
CaptureExceptions. A successful or failed run records loader.Audit.

Supported formats:
- CSV (including uppercase extensions)
- XLSX and XLSM, using the existing Excel reader
- XLS in normal table mode, when the optional pandas-compatible xlrd
  engine is installed. The engine is not installed in the test environment.
  Raw-row mode for XLS is explicitly unsupported.
- Unsupported extensions raise a clear error (or populate LoadResult.Errors
  when CaptureExceptions=True).

No new mandatory dependencies. No JSON or Parquet support in this phase.

## Included foundation changes from uncommitted TS1B.5B

BaseLoad supports optional ObjectDataFactory and AllowEmptyObjects.
BaseETL publishes explicitly empty successful typed collections.
Existing loaders retain their defaults and constructor compatibility.

## Demo

    python -m base_lib.etl.file_load

The demo uses temporary CSV and XLSX files with a shared target dataclass.

## Validation

127 ETL tests and 63 ticker tests passed (190 distinct tests).
The mixed file demo and TS loader demo passed. Legacy XLS dispatch was
tested with a mock, not a real workbook. Actual TP/TS source files, live
Redis/Yahoo and the full repository suite were not run.
