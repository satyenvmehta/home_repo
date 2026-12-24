# Phase 4A - ETL foundation

## Scope

This release changes only base_lib/etl/base_etl.py and adds its regression
tests. It builds on Phases 1, 2.1 and 3. The existing loaders in base_load.py
and pipeline coordinator in prim_etl.py are unchanged. Do not overwrite your
entire ETL folder or other core modules.

Files to copy to matching locations in home_repo:

- base_lib/etl/base_etl.py
- tests/test_etl_foundation_phase4a.py
- PHASE4A_CHANGELOG.md (copy to docs/PHASE4A_CHANGELOG.md)

## Improvements

- BaseETLObject and ETLError preserve the existing inheritance, constructor
  fields and error string format.
- The foundation imports dataclass and field directly from the standard
  library instead of common_include. That removes the indirect tp dependency
  from this module only. The old internal C alias is no longer imported.
  base_load.py still uses common_include and will be handled in Phase 4B.
- FilePath initializes inherited BaseObject metadata, keeps pathlib-based
  validation, CSV reading and modification time methods, and continues to
  propagate reading/stat errors to the caller.
- LoadResult, TransformResult and ExtractResult keep their original fields,
  positional constructor order and mutable-default factories.
- add_error(step, message) still records an error without changing IsValid.
  The new optional invalidate=True parameter sets IsValid=False if desired.
  IsSuccess is a new property combining IsValid with not HasErrors.
- ETLContext keeps all six dictionaries and TransformedData. New named
  accessors provide consistent KeyError behavior for reference objects,
  main objects, derived data and extracted outputs. reset() is explicit:
  it clears all six dictionaries in place and clears TransformedData.
  It is never called automatically; externally shared dictionaries will also
  be cleared if supplied by the caller, so use reset when appropriate.
- StepAudit.complete retains its existing arguments and behavior, with
  timezone-aware completion when StartTs has a timezone. The new property
  duration_seconds returns None before completion, or elapsed seconds.
- ETLReport.IsSuccess retains the original error-list-only meaning.
  New is_success(strict=True) additionally requires at least one audit,
  every recorded audit to be SUCCESS and each to have an EndTs.
  Strict success checks only recorded steps; it cannot know the expected
  pipeline stages until orchestration is configured in 4C.
- ETLReport.to_audit_df() returns a table with StepName, StartTs, EndTs,
  Status, RowCount, DurationSeconds and Details. Details are shallow copies;
  nested mutable objects, if present, are not recursively copied.
- ETLReport.HasErrors is now available as a convenience property.
- Added meaningful class/method docstrings, comments, explicit return for
  void methods and named intermediate results for calculated values.

## Compatibility strategy

No original dataclass fields were removed, renamed or reordered. Existing
public method names remain, old default results and report success behavior
remain, and new strict behavior is optional. No automatic context reset,
file creation or output writing was introduced.

## Test and integrate

From the existing development branch, with your project virtual environment:

    git status --short
    python -m unittest discover -s tests -p "test_*.py" -v

The full suite expects 94 tests if earlier phase tests are installed.
Run the actual tp workflow separately and review Git differences.

    git add base_lib/etl/base_etl.py
    git add tests/test_etl_foundation_phase4a.py
    git add docs/PHASE4A_CHANGELOG.md
    git commit -m "Phase 4A: Improve ETL foundation and audit reporting"
    git push

## Verification and limitations

94 tests passed (76 previous, 18 new), using Python 3.10.0, pandas 2.3.3,
xlsxwriter 3.2.9 and openpyxl 3.1.5. Includes the original Excel regression.
The original base_load.DataFrameLoad was tested with an isolated subprocess
adapter that supplies only standard dataclass and field symbols in place
of common_include. That verifies the loader/result interface but is not a
full tp/common_include integration test. The foundation was independently
imported without common_include or tp. Tests are pytest-discoverable, but
used the unittest runner because pytest was not installed.
The prior tests ran with the packaged Phase 3 Logger, not the user's
manually edited local Logger. Full tp behavior and exact dependency versions
must still be verified in the user's environment.

Phase 4B will focus on loader validation and mapping; Phase 4C on pipeline
coordination. No actual Git repository or branch was modified.
