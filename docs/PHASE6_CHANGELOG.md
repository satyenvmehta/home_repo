# Phase 6 - Import management and dependency cleanup

Date: 2026-12-24

Apply after Phase 5. No modifications to common_include or tp are required.
This overlay does not replace base_classes.py: apply its small patch separately
to preserve the user's local _saveResults error handling and Logger changes.

## New import groups

    from base_lib.common import std as S, base as B

    @S.dataclass
    class Record(B.BaseObject):
        Symbol: B.BaseString = S.field(default_factory=lambda: B.BaseString(""))
        Amount: B.BaseMoney = S.field(default_factory=lambda: B.BaseMoney(0))

    from base_lib.common import excellib as X
    from base_lib.common import etllib as E

    rule = X.Condition(X.ConditionOp.CONTAINS, "Buy", X.FillColor.GREEN,
                       X.FileFont.BOLD)

Use the standard-library group, core group, Excel group or ETL group only as
needed. Each has an explicit __all__; importing base_lib.common itself does
not eagerly import any of them. std.py also works without installed third-party
packages. These groups re-export the original objects, not duplicate classes.

The ETL group exposes the Phase 4A/4B foundation (capitalized field names).
The Phase 4C pipeline still lives in base_lib.etl.prim_etl; import its BaseETL
or other legacy pipeline classes directly to avoid mixing similarly named types.

Within base_lib implementations use direct peer-module imports, not the
base/excellib/etllib convenience groups. A function-local import is appropriate
where a top-level import would create a cycle.

## Existing application compatibility

- Leave the existing root common_include package unchanged.
- Its tp-specific classes, filenames and settings continue to be managed by the
  application. Existing import common_include as C is unaffected.
- Existing base_lib classes and public method signatures are not renamed.
- No change to established dependency versions or package installation.
- Direct imports remain supported and are preferable for individual optional
  dependencies (for example, excellib loads both creator and updater).
- Legacy wildcard exports from base_container_classes.py were not removed,
  because unknown application callers may depend on them.

## Required targeted patch

PHASE6_CORE_IMPORT.patch changes only two lines of _saveResults in
base_lib/core/base_classes.py and adds a comment. It intentionally does not
replace the entire file or alter exception handling.

From the repo root, with the patch available at PATH:

    git apply --check PATH
    git apply PATH

Run the second command only if the check succeeds. If local edits cause a
context mismatch, make these two edits manually inside _saveResults:

    import common_include as C
    # becomes
    from base_lib.excel_utils.excel_creator import create_excel

    C.create_excel(fileName, listOfInterest, custom_formatter_method)
    # becomes
    create_excel(fileName, listOfInterest, custom_formatter_method)

Keep the import local to _saveResults; a top-level import could cause a
cycle with base_container_classes. Keep all other local code, including
try/except, traceback or Logger handling, unchanged.

## Other changed files

- core/graphics_util.py: replace application wildcard import with direct
  DataFrame and core imports. Matplotlib is imported only when plot_all is
  called; its plotting configuration is applied at that point, rather than
  changing global rcParams on module import. The original output path and
  plot behavior are otherwise unchanged.
- etl/example_load.py: use reusable imports; run the two sample loads only
  under __main__ instead of running them during import. The example CSV is
  still needed when running the CSV demo explicitly.
- excel_utils/excel_creator.py: remove the common_include dependency from the
  demo block (no runtime Excel behavior is changed from Phase 5).
- common/: new package with optional std, base, excellib and etllib groups.
- tests/test_import_management_phase6.py: nine new tests.

## Apply

1. Copy the four new common modules and its __init__.py into
   base_lib/common/ (new directory).
2. Copy the three revised files to their matching repo paths. Review diffs
   first if you modified those files locally.
3. Apply the two-line core patch above.
4. Copy tests/test_import_management_phase6.py to tests/.
5. Copy this file into docs/PHASE6_CHANGELOG.md. The patch itself is a
   delivery aid, not a source file to commit.
6. From the repo root run:
   python -m unittest discover -s tests -p "test_*.py" -v
7. Test your real tp application (existing common_include imports and
   _saveResults with multiple worksheets). Review git diff before committing.

## Scope and verification

All 156 regression tests passed on Python 3.10 (147 prior + 9 new).

The reviewed core, ETL, Excel and common facade modules have no active
imports of common_include, tp, or application-specific files_include.
New tests explicitly block application imports, exercise _saveResults with
multiple worksheets including one empty DataFrame, verify object identity
of re-exports, and check that demo imports do not execute loaders. std can
be imported with Python -S (without third-party site packages). Graphics
module import works without matplotlib; actual plotting was not tested
because matplotlib is not installed in the test environment.

The original repository also contains trading-specific configuration,
ad hoc scripts, teaching examples, ML and database experiments. Those are
not represented as a fully installable application-independent package;
their existing behavior and dependencies have been deliberately left alone.
No actual tp code or full install/packaging workflow was tested.
