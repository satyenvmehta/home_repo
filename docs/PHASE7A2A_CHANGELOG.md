# base_lib Phase 7A.2A — FilePath and standalone ETL examples

This small follow-up requires Phase 7A.2; overlay it after applying the
Phase 7A.2 ZIP. It supersedes the statement in the earlier changelog that
FilePath should be omitted from the new public API. No new package dependencies.

## Files

- `base_lib/etl/etl_models.py` — FilePath validation, path protocol, size and demo.
- `base_lib/etl/base_load.py` — both file loaders accept FilePath, demo uses it.
- `base_lib/etl/__init__.py` — public FilePath export.
- `base_lib/etl/__main__.py` — new package-level full pipeline example.
- `base_lib/etl/base_transform.py` — standalone demo.
- `base_lib/etl/base_extract.py` — standalone demo.
- `tests/test_etl_consolidation_phase7a2.py` — update the public export assertion.
- `tests/test_etl_filepath_phase7a2a.py` — new tests.
- `PHASE7A2A_CHANGELOG.md` — copy into `docs/`.

## FilePath use

    from base_lib import etl as E

    file = E.FilePath(r"G:\My Drive\vepar\ticker.csv")
    if file.isValid():
        size = file.get_file_size()
        modified = file.get_file_mod_time()
        loader = E.CSVLoad(Name="tickers", FilePath=file)
        result = loader.run()

The same `FilePath` class works with ExcelLoad, including PreserveRawRows=True
for both loaders. It supports native PathLike APIs through `__fspath__()` and
has `require_file()` to return a validated pathlib.Path. A FilePath value is
validated by the loader at read time: missing files raise FileNotFoundError,
directories raise IsADirectoryError. CaptureExceptions still applies.

This wrapper is intentionally opt-in. Existing string, native Path and
file-like buffer inputs are passed through unchanged; plain strings that
represent remote reader sources are not automatically converted to local paths.
The legacy FilePath.read_file() CSV helper is preserved, but new applications
should use CSVLoad or ExcelLoad for format-specific reading. We can adopt
FilePath in TS1B.5B without changing existing TS callers in this patch.

## Runnable offline examples

    python -m base_lib.etl
    python -m base_lib.etl.etl_models
    python -m base_lib.etl.base_transform
    python -m base_lib.etl.base_extract
    python -m base_lib.etl.base_load

The package entry point (`__main__.py`) runs the existing full ETL demo. The
public `__init__.py` remains import-only, rather than executing examples during
package import. The individual module examples use in-memory data or temporary
files only. None reads production files, contacts Redis or contacts a provider.

## prim_etl retirement plan

No change to prim_etl in this patch. Keep the legacy adapters until TS uses
the modern API, any TP/external legacy imports have been identified and migrated,
and application regression checks pass. Only then consider removing prim_etl.

## Verification

136 selected offline tests passed: 105 ETL tests including all 7 new tests,
and 31 ticker tests. All five module/entry-point commands above ran successfully.
The static dependency checker scanned 60 modules: zero errors, two existing
wildcard warnings. Full repository/child-process test suites and real user data
were not exercised. Run the project's full local regression tests before commit.
