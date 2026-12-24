# Phase 4B - Data loading and validation

## Scope and installation

This overlay changes base_lib/etl/base_load.py only and adds regression tests.
It builds on the accepted Phase 4A foundation. base_etl.py, prim_etl.py and
all earlier modules are unchanged.

Extract the ZIP separately; copy these files to the same locations:
- base_lib/etl/base_load.py
- tests/test_etl_loaders_phase4b.py
- PHASE4B_CHANGELOG.md (copy under docs/)

Do not overwrite the entire base_lib or etl directory.

## Original interface preserved

The constructors of BaseLoad, DataFrameLoad and CSVLoad retain their original
positional argument order. New configuration fields are keyword-only.
The existing load_raw, create_prepared, validate_raw, validate_prepared,
convert_to_objects, create_object_from_row and validate_objects hooks retain
their original signatures and relative execution order. Custom callbacks
can continue overriding them.

A successful load still returns LoadResult with RawData, PreparedData,
ObjectList (when typed conversion is requested), RowCount and IsValid.
Failed loads still withhold PreparedData and ObjectList by default. Row
conversion collects errors for rejected rows; it does not publish partial
successful records. Empty untyped sources remain valid; typed empty lists
remain invalid. The application decides whether/how to handle failures.

## New opt-in options

- ColumnMap: dictionary mapping prepared source column names to target
  column names. Header whitespace is removed by built-in prepare methods
  before mapping; required-column validation uses mapped names. Mapping is
  applied during run(), including for custom loaders returning DataFrames.
  Unknown mapping keys are ignored as in pandas rename. Mapping collisions
  are rejected rather than silently losing columns during row conversion.
- CaptureExceptions=False: legacy behavior propagates unexpected errors from
  loading/preparation/hooks. True records a stage-specific ETLError,
  including the exception type and message, and returns an invalid result.
  Individual row conversion errors always retain their original collection
  behavior. KeyboardInterrupt and other BaseException subclasses still propagate.
- ClearObjectListOnRun=False: preserves the previous successful loader
  ObjectList on a failing rerun. True explicitly clears it before every run,
  so a failed run cannot leave old objects in the loader. The returned failed
  LoadResult never contains stale objects, regardless of this option.
- UseDataclassDefaults=False: preserve the original behavior of filling
  omitted target keys with None. True omits absent fields with declared
  dataclass defaults/default factories, letting the constructor or from_dict
  apply them. Explicit missing values still map to None. Custom factories
  must handle omitted keys when the option is enabled.
- RejectDuplicateColumns=False: opt in to checking for duplicate prepared
  columns even when ColumnMap is empty. Mapping always enables collision
  checking in the standard validator. Custom validators that override
  validate_prepared should call super() to retain these checks.

## Additional improvements

- Data loading no longer imports common_include; only the standard library,
  pandas, and base_lib foundation classes are needed. The previous internal
  C alias is removed. common_include's project-level exports and the
  example_load.py demonstration are unchanged.
- The two built-in loaders share a simple helper for copying source data
  and trimming column names; they do not mutate the original source DataFrame.
- Scalar missing values are normalized using is_missing; ordinary containers
  such as lists/dicts are left intact. Zero, False and empty strings are
  preserved. This avoids ambiguous truth tests from pd.isna on arrays.
- Plain dataclass conversion filters target fields against named constructor
  parameters, so init=False and ClassVar values are not passed to a standard
  constructor. InitVar constructor parameters are retained. A custom
  **kwargs constructor keeps the original key-list behavior.
  Custom from_dict factories receive the original full field list by default.
- Row conversion errors include the original zero-based row position and
  DataFrame index label. The latter is not necessarily a physical CSV line
  number (headers/skipped rows may affect the offset).
- CSVLoad accepts an explicit sep or delimiter in ReadCsvKwargs, which takes
  precedence over the fallback fld_sep without mutating the kwargs dictionary.
  If both sep and delimiter are given, pandas still handles that conflict.
- Added documentation, explicit returns for void methods, and named
  intermediate results.

## Suggested usage

    loader = CSVLoad(
        Name="Transactions",
        FilePath="history.csv",
        ColumnMap={"Ticker": "Symbol", "Qty": "Quantity"},
        RequiredColumns=["Symbol", "Quantity"],
        TargetClass=Trade,
        UseDataclassDefaults=True,
        CaptureExceptions=True,
        ClearObjectListOnRun=True,
    )
    result = loader.run()

    if result.IsSuccess:
        trades = result.ObjectList

The optional flags are not required to continue using the existing loaders.

## Testing and Git integration

Activate the existing project virtual environment and run:

    python -m unittest discover -s tests -p "test_*.py" -v

Then verify the actual tp workflow and review the changes:

    git status --short
    git diff --stat
    git add base_lib/etl/base_load.py
    git add tests/test_etl_loaders_phase4b.py
    git add docs/PHASE4B_CHANGELOG.md
    git commit -m "Phase 4B: Improve ETL data loading and validation"
    git push

## Verification and limitations

118 tests passed: 94 previous tests plus 24 Phase 4B tests. Actual positional
constructors, no-common_include imports, column mapping, collision checks,
plain/typed dataclass conversion, custom factories, scalar missing values,
CSV reading, row errors and rerun behavior were exercised. The earlier
multi-sheet Excel regression also passed.

Tests were executed using Python 3.10.0, pandas 2.3.3, xlsxwriter 3.2.9 and
openpyxl 3.1.5 with unittest; pytest is not installed. The prior core tests
used the packaged Phase 3 Logger, not the user's manually edited Logger.
The full tp application and exact project dependency versions are unavailable
in this workspace; local verification is still required.

Phase 4C will address prim_etl.py orchestration. No actual Git repository
or branch was modified.
