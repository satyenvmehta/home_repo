# base_lib Phase 7A - Reusable ExcelLoad

Requires base_lib Phase 6B (and the existing ETL foundation from
Phase 4A-4C). TS1B.5 remains unchanged. This is an additive change.

## Files

- base_lib/etl/base_load.py (existing file: add ExcelLoad and standalone main)
- base_lib/common/etllib.py (existing file: export ExcelLoad)
- tests/test_etl_excel_load_phase7a.py (new)
- PHASE7A_CHANGELOG.md (copy into docs/)

The ZIP contains complete copies of the two touched source files and
the new test/changelog. If you made independent local changes to these
files after Phase 6B, merge the new class/export rather than overwriting
them. All existing BaseLoad, CSVLoad and DataFrameLoad implementations,
constructors and legacy prim_etl classes are unchanged.

## Purpose

ExcelLoad is a new dataclass derived from the existing foundation
BaseLoad. It only implements load_raw and create_prepared. The existing
BaseLoad.run() still coordinates input validation, normalization,
column mapping, required column validation, optional typed conversion,
error capture and LoadResult. The Phase 4C BaseETL coordinator can
already consume this loader as a reference or main load with audits;
no coordinator changes are needed.

ExcelLoad reads one worksheet through pandas.read_excel and returns
a DataFrame. The existing pandas and openpyxl dependencies are used;
no new package installation or configuration is needed for XLSX
when these are already installed. Other Excel formats require a
compatible engine in the user's environment.

## Usage

    from base_lib.common import etllib as E

    loader = E.ExcelLoad(
        Name="prices",
        FilePath="prices.xlsx",
        SheetName="MarketData",
        RequiredColumns=["Symbol", "Price"],
        ColumnMap={"Ticker": "Symbol", "Last": "Price"},
        CaptureExceptions=True,
    )

    result = loader.run()
    if result.IsSuccess:
        df = result.PreparedData
    else:
        for error in result.Errors:
            print(error.Step, error.Message)

The direct import is also available:

    from base_lib.etl.base_load import ExcelLoad

The existing facade's exports stay intact; ExcelLoad is added.

## Reader configuration

- FilePath is the workbook path (str or pathlib.Path).
- SheetName is a sheet name or zero-based non-negative sheet index.
  Default 0 selects the first sheet.
- ReadExcelKwargs is an independent dict passed to pandas.read_excel.
  It supports normal reader options (header, usecols, dtype,
  keep_default_na, skiprows, nrows, engine, etc.).
- A supplied sheet_name in ReadExcelKwargs takes precedence over
  SheetName, consistent with CSVLoad's read option precedence.
  The original options dict is not mutated.
- sheet_name=None, lists of sheets, invalid indices and booleans are
  rejected; BaseLoad expects a single DataFrame, not a dict of frames.
  Register one ExcelLoad per worksheet in BaseETL if multiple are needed.
- PreparedData is a copy using the existing BaseLoad header stripping
  and ColumnMap behavior. RawData retains the DataFrame returned by
  pandas (not literal unprocessed workbook cells).
- CaptureExceptions, UseDataclassDefaults, ClearObjectListOnRun,
  RejectDuplicateColumns and TargetClass keep their inherited behavior.
  In particular, empty untyped data can succeed; an empty typed loader
  fails the existing validate_objects check.

## Preserve text identifiers for TS1B.5A

When reading tickers or identifiers, avoid pandas' default numeric
inference or NA-string conversion. For raw header validation:

    loader = E.ExcelLoad(
        Name="ticker_source",
        FilePath="MySymbols.xlsx",
        SheetName=0,
        ReadExcelKwargs={
            "header": None,
            "dtype": object,
            "keep_default_na": False,
        },
    )
    result = loader.run()
    if result.IsSuccess:
        raw = result.RawData

This preserves literal NA, text leading zeros, numeric/bool Excel cell
types and the first header row as data in the tested workbooks.
The generic loader deliberately does not apply trading-specific
normalization or assume which column contains a ticker. Pandas can
mangle duplicate column names when parsing a header, trim trailing
blank rows/columns, or convert Excel error cells; header=None is
useful if the application needs to validate literal header cells.
It is not a promise of exact physical worksheet/CSV row preservation.
The upcoming TS1B.5A refactor must compare actual ticker loader
behavior and keep source membership, row reports and validation rules
intact. The TS1B.5 loader remains unchanged for now.

## BaseETL integration

    from base_lib.etl.prim_etl import BaseETL

    pipeline = BaseETL("ticker-import")
    pipeline.add_ref_load(E.ExcelLoad(
        Name="sp500", FilePath="sp_500.xlsx",
        ReadExcelKwargs={"dtype": object, "keep_default_na": False}
    ))
    pipeline.add_main_load(E.CSVLoad(
        Name="ticker_file", FilePath="ticker.csv",
        ReadCsvKwargs={"dtype": str, "keep_default_na": False}
    ))
    pipeline.run_loads()

A complete pipeline.run() also needs its application-specific transformer
and extractor configured as before. The Phase 7A tests cover a complete
reference/main/transform/extract pipeline using ExcelLoad.

## Standalone demonstration and testing

    python -m base_lib.etl.base_load

Expected:
    ExcelLoad success: True
    Loaded symbols: ['0002', 'NA']

This uses a synthetic temporary workbook, not the user's actual files.

    python -m unittest discover -s tests -p "test_etl_excel_load_phase7a.py" -v
    python -m unittest discover -s tests -p "test_etl*.py" -q
    python -m unittest discover -s tests -p "test_import_management_phase6.py" -q
    python -m unittest discover -s tests -p "test_standard_imports_phase6b.py" -q
    python -m base_lib.common.dependency_check
    python -m unittest discover -s tests -p "test_ts_*.py" -q

16 new offline tests cover named/indexed worksheets, read options
and precedence, identifier preservation, raw headers, plain and
BaseObject dataclasses, required/mapped columns, error capture,
empty-sheet handling, facade, a full BaseETL pipeline, offline demo
and dependency isolation.

All 78 ETL tests passed (16 new), 17 phase 6 import tests passed,
and all 133 TS-specific tests passed (228 passing tests across these suites). The dependency
checker reports 55 modules, zero errors and the same two pre-existing
wildcard warnings. No live data, Redis, Yahoo or actual input files
were accessed. The whole-repository regression suite was not repeated
because an earlier environment security review flagged potential
external telemetry in that broader run; only relevant offline suites
are executed.

Next: TS1B.5A - refactor TickerFileLoader to reuse ExcelLoad and CSVLoad
with its current externally visible behavior intact.
