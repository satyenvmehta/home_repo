# Phase 3 - Exception handling, logging, parallel execution and common utilities

## Contents and installation

This overlay builds on documented Phase 1 and Phase 2.1. Extract the ZIP to a
separate temporary folder. Copy these four revised modules and new test file
to the same relative locations in home_repo:
- base_lib/core/trycatchfinally.py
- base_lib/core/parallel_execution.py
- base_lib/core/sys_utils.py
- base_lib/core/PANDAS_UTILS.py
- tests/test_common_utilities_phase3.py

Copy PHASE3_CHANGELOG.md to docs. Do not overwrite your entire base_lib folder.

The Logger class lives inside Phase 1's base_classes.py, which you may have
edited locally (especially _saveResults). Instead of providing a replacement
of that entire file, this archive contains PHASE3_LOGGER.patch. From the
home_repo root, use the absolute path to the extracted patch:

    $patch = "C:\path\to\extracted\PHASE3_LOGGER.patch"
    git apply --check "$patch"
    git apply "$patch"

Only run the second command if the check succeeds. If it fails, do not force
it; share the error or apply the small Logger-only change manually. The patch
was verified against the accepted Phase 1 file with a simulated unrelated
_saveResults edit and left that edit intact.

With your virtual environment activated:

    python -m unittest discover -s tests -p "test_*.py" -v

If previous phase tests are installed, the expected count is 76. Validate
the actual tp workflow and review the Git diff before committing.

    git status --short
    git diff --stat
    git add base_lib/core/trycatchfinally.py base_lib/core/parallel_execution.py
    git add base_lib/core/sys_utils.py base_lib/core/PANDAS_UTILS.py
    git add base_lib/core/base_classes.py tests/test_common_utilities_phase3.py
    git add docs/PHASE3_CHANGELOG.md
    git commit -m "Phase 3: Improve common utilities and regression tests"
    git push

## TryCatchFinally

- Preserve the original run() return value (None) and result attribute.
- Preserve the default behavior that catches regular exceptions from the
  try block, calls the catch callback (if supplied), prints the existing
  default message, and runs the finally callback.
- The new last_exception attribute records the original try-block exception.
  The exception Boolean flag and last_exception reset before each run.
- Optionally configure raise_on_error=True to re-raise the original exception
  after the catch handler and still run the finally/cleanup callback.
- Removed return from inside the finally block. A return there silently
  suppressed exceptions from the catch callback, default exception hook,
  and control-flow exceptions such as KeyboardInterrupt. They now propagate.
  A failing finally callback also propagates. The result/exception attributes
  are for the try-block outcome, not a record of every callback failure.
- Constructor positional order for existing arguments remains unchanged.
- Legacy TryCatchFinally_0 and TryCatchFinally_v2 retain their existing
  callback and suppression behavior; use TryCatchFinally for new work.
  In particular, the legacy _0 context manager still suppresses exceptions
  from the with body; it is not recommended for new code.
- Demonstration code now runs only under __main__. The example global tcf
  remains available but is not executed on import.

## Parallel execution

- ThreadParallelExecutor and ProcessParallelExecutor retain their constructors,
  context-manager interface, execute() returning a Future, and ordered map()
  returning an iterator.
- Executor reference is cleared after shutdown; methods invoked outside the
  context produce a clear error. Re-entering the same instance after shutdown
  is supported; nesting the same instance while active is rejected.
- Context manager exit waits for workers and doesn't suppress body exceptions.
  Worker failures are raised when reading the Future or iterating map results.
- With Windows process pools, use picklable top-level worker functions,
  and guard application entry points with if __name__ == "__main__".
- Existing lock fields retained. They are not automatically injected into
  worker functions.

## Logger

- Retains Logger(name, log_file="app.log") and get_logger().
- Repeated construction of the same named logger no longer adds duplicate
  console or same-destination file handlers. Initialization is lock-protected.
- Existing externally configured handlers are reused rather than removed;
  distinct log files can still be attached to a named logger, as before.
- Existing level, message format, console-first handler order and propagation
  are retained. Root logger configuration can independently cause duplicate
  output if configured that way.

## Common utilities

- sys_utils no longer prints sys.path on import. Today still returns a local
  date string; getPwd still returns the working directory. setpath accepts an
  optional path and appends it only once; the old hard-coded default is kept
  for compatibility but callers should pass their actual path.
- PANDAS_UTILS imports required dataclass, pandas and BaseObject dependencies
  and accepts both BaseString wrappers and ordinary filenames.
- PandasUtil.info no longer assumes every dataset contains ocean_proximity.
- PandasUtil.reset now resets the DataFrame index in place, which corrects
  the previous no-op; drop=True discards the old index.
- Financial/date calculations, trading_calendar, ETL, Excel, and packaging
  are deliberately untouched.

## Coding conventions and verification

Explicit return for revised void methods; named result variables for computed
returns; explanatory docstrings and comments for non-obvious design decisions.
No broad style-only rewrite of earlier phases.

76 tests passed: 23 Phase 1, 32 Phase 2/2.1, 21 Phase 3. includes actual
Windows ProcessPoolExecutor and ThreadPoolExecutor tests, duplicate-log
prevention under concurrent initialization, quiet imports, callback failures,
and the original two-tab Excel regression. Tests ran on Python 3.10.0,
pandas 2.3.3, xlsxwriter 3.2.9 and openpyxl 3.1.5 using unittest. They are
pytest-discoverable, but pytest is not installed locally.
The full tp application is unavailable here; its exact dependency versions
and application behavior still need validation. No actual Git source files
or branch were modified.
