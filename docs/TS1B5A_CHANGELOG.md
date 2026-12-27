# TS1B.5A - Reuse the base_lib ETL framework for ticker files

Requires base_lib Phase 7A and TS1B.5. The four input files, source
configuration, ticker universe and Security Master workflow remain
unchanged. No real ticker files, Redis or Yahoo connections were used.

## Files delivered

- base_lib/etl/base_load.py (updated: optional lossless raw-row mode)
- ts/reference/ticker_file_loader.py (updated: use shared ETL)
- tests/test_ts_ticker_etl_1b5a.py (new)
- TS1B5A_CHANGELOG.md (copy to docs/)

The two changed source files are whole-file replacements. Merge if
you have independent local edits. No existing tests or other TS
modules have been modified. This is one TS1B.5A change with a small
additive base_lib extension; no requirement to revert Phase 7A.

## Why raw-row mode is necessary

pandas.read_csv and pandas.read_excel are excellent general table
readers. But a normal DataFrame can change a raw record by padding
ragged CSV rows, trimming trailing Excel rows, interpreting error cells,
deduplicating column headers, or converting identifiers. TS1B.5's
per-row audit depends on the original CSV records and openpyxl
worksheet cell sequences. Simply changing to pandas would lose this
information in edge cases.

CSVLoad and ExcelLoad now expose a keyword-only PreserveRawRows
option, default False. Normal table behavior is unchanged, and
CSVLoad/ExcelLoad still share BaseLoad.run(). With PreserveRawRows=True,
RawData and PreparedData contain a single column named RawRow whose
values are original record tuples. This includes the header as an
ordinary record, preserves empty/ragged rows and native cell values,
and allows the consumer to apply source-specific validation.
No user file is modified. The generic file I/O implementation now
lives in base_lib rather than TS.

Example:

    loader = CSVLoad(
        Name="symbols",
        FilePath="ticker.csv",
        PreserveRawRows=True,
        ReadCsvKwargs={"encoding": "utf-8-sig", "strict": True},
    )
    result = loader.run()
    if result.IsSuccess:
        rows = result.PreparedData["RawRow"]

    loader = ExcelLoad(
        Name="my_symbols",
        FilePath="MySymbols.xlsx",
        SheetName=0,
        PreserveRawRows=True,
        ReadExcelKwargs={"data_only": True},
    )

Raw mode is for record-level validation, not pandas table options.
It intentionally rejects unsupported/ambiguous options instead of
silently ignoring them. Supported CSV options include encoding,
encoding_errors, sep/delimiter and csv.reader dialect options
(quotechar, escapechar, doublequote, skipinitialspace, quoting,
strict, dialect). CSV strict mode defaults to True for raw reads.
CSV raw mode accepts file paths, not pandas file-like options.
Excel raw mode supports one sheet, openpyxl and data_only
(default True) in read-only mode, using cached formula values;
it is limited to openpyxl-supported formats. Do not pass pandas'
header, dtype, keep_default_na, usecols or multi-sheet options
in raw mode; handle headers and per-row validation in the caller.
Explicit single-sheet selection precedence is retained. This mode
materializes source rows in memory, unlike the old streaming
ticker reader, suitable for the current modest ticker lists.
Use normal table mode when raw shape is not needed.

## How TS uses the ETL framework

TickerFileLoader constructs CSVLoad or ExcelLoad for each TickerSource,
with PreserveRawRows=True. It registers them with BaseETL.add_ref_load
and calls run_loads(), which records the existing load audits and
collects prepared data in ETLContext. All sources must load
successfully before creating TickerUniverse.

Ticker-specific rules remain in TickerFileLoader._collect:
- Select each source's own configured ticker column.
- Reject duplicate or missing named headers and invalid indices.
- Normalize symbols, remove duplicates, preserve source membership.
- Keep leading zeros and NA, reject non-text Excel cells, report missing
  CSV columns, preserve logical record positions and ignore comments.
- No changes to Redis, Yahoo or ticker classification policy.

An error in a required source still raises TickerFileError and returns
no partially loaded universe. Because all source I/O completes before
ticker-specific validation, the first error reported when multiple
different sources fail may differ from the previous implementation.

TickerLoadResult has a new optional etl_report field (compare=False,
keyword-only; existing constructors and fields remain compatible).
It carries BaseETL's loading-stage audit. The audit counts raw rows
including headers; each TickerSourceReport.rows_read counts data rows
after any configured header. Ticker-specific row issues are still
reported in the source report; a successful ETL read audit does not
mean all ticker values are valid.

    loader = TickerFileLoader()
    loaded = loader.load(loader.default_sources(data_directory))
    audit = loaded.etl_report.to_audit_df()
    print(audit)
    print(loaded.universe.symbols())

The existing CLI and Security Master synchronization are unchanged.

## Test with your existing files (read-only)

    python -m ts.reference.ticker_universe_service --data-dir "G:\My Drive\vepar"

Compare the per-source and combined counts against TS1B.5. The preview
does not connect to Redis or Yahoo.

The existing --sync and --resolve-limit options continue to work.
Only explicitly sync after reviewing preview results.

## Offline test commands

    python -m ts.reference.ticker_file_loader
    python -m unittest discover -s tests -p "test_ts_ticker_etl_1b5a.py" -v
    python -m unittest discover -s tests -p "test_ts_*.py" -q
    python -m unittest discover -s tests -p "test_etl*.py" -q
    python -m unittest discover -s tests -p "test_import_management_phase6.py" -q
    python -m unittest discover -s tests -p "test_standard_imports_phase6b.py" -q
    python -m base_lib.common.dependency_check

All 144 TS tests passed (133 previous + 11 new), 78 ETL tests and
17 Phase 6 import tests passed: 239 across these suites. Dependency
checker: zero errors, two pre-existing wildcard warnings.

11 new tests cover exact CSV records, multiline, gaps, duplicate
headers, Excel native types and error cells, malformed inputs,
unsupported raw options, unchanged table defaults, ETL audits,
empty/headerless source behavior and failure isolation.
Original TS1B.5 tests are preserved. No actual source files or
live services were accessed; the earlier whole-repository regression
was not repeated due to a prior environment security review over
potential telemetry.

Next: base_lib Phase 7B - reusable Redis infrastructure/repositories.
