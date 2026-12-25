# Phase 6A - Circular dependency prevention

Apply after Phase 6. This overlay adds four files only; no existing runtime
classes, application files, or previous tests are replaced.

## New files

- base_lib/common/dependency_check.py: standalone AST-based dependency checker;
  uses Python 3.10 standard library only.
- tests/test_circular_dependencies.py: 16 new dependency checks, including
  synthetic intentional cycles and fresh-interpreter import order testing.
- PHASE6A_CHANGELOG.md: this document; copy to docs/.
- IMPORT_GUIDELINES.md: reusable architecture rules and debugging examples;
  copy to docs/.

## Run from home_repo

    python -m base_lib.common.dependency_check
    python -m base_lib.common.dependency_check --show-deferred

If base_lib's initializer itself becomes broken, execute the file directly:

    python base_lib/common/dependency_check.py --show-deferred

The checker returns exit status 0 for success, 1 for errors. Warnings alone
do not fail. No package imports or files are modified by the AST scanner.

Run all tests:

    python -m unittest discover -s tests -p "test_*.py" -v

## Findings on the supplied source baseline

All 172 regression tests passed on Python 3.10 (156 prior + 16 new).
The checker also passed standalone with python -S. One pre-existing Python
warning about a backslash escape in an ML example appeared under unittest;
no ML files were changed.

The full original archive, with changes from Phases 1-6 applied, contains
55 Python modules including the new checker. No eager import cycles or
architecture errors were detected. Two legacy wildcard-import warnings:

- base_lib/core/base_container_classes.py: imports base_classes with '*'
- base_lib/ml/model.py: imports base_classes with '*'

Both were left in place intentionally. Removing existing re-exported names
without auditing all application callers could break compatibility.

The Phase 6 local _saveResults -> ExcelCreator import is reported as local,
not an eager dependency. The example core/main.py imports app-specific
files_include only under the script guard.

## Implemented checks

- Absolute and relative imports; module imports via package attributes.
- Eager imports in module and class bodies, and conservative conditional
  imports, with package initializer dependencies when imported externally.
- Diagnostic cycle paths with source line numbers, including three-module
  cycles.
- Do not treat local function-body, conventional TYPE_CHECKING or
  __main__-only import statements as eager imports.
- Prevent reusable runtime code from depending directly on tp,
  common_include or files_include (including local runtime imports).
- Prevent eager core -> ETL/Excel and eager ETL <-> Excel dependencies.
- Prevent implementation modules from eagerly importing convenience groups
  other than common.std; common.std must remain standard-library-only.
- Keep root and common package initializers lightweight.
- Warn on wildcard imports, fail for unparseable source or missing package.
- Test fresh Python subprocesses importing core, ETL, Excel and the
  convenience groups in three orders without access to tp/common_include.

Cycle scanning covers all Python files below base_lib. Layer rules cover
core, etl, excel_utils and common, except the legacy core/main.py and
core/files_include.py. The original project also includes ML, DB and
teaching experiments; they are scanned but not subjected to the reusable
layer rules or actually executed.

The checker does not resolve dynamic imports, prove every conditional
execution path or detect calls to local imports made during module
initialization. Some harmless eager import cycles may be flagged conservatively as errors
and require review.
It does not replace an application integration test, and it does not
automatically change code or install a Git hook. Existing actual repo
contents and tp were not accessible for testing here.

## Git staging (after testing)

    git add base_lib/common/dependency_check.py
    git add tests/test_circular_dependencies.py
    git add docs/PHASE6A_CHANGELOG.md docs/IMPORT_GUIDELINES.md

Do not stage delivery ZIPs.
