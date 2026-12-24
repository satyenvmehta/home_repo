# Phase 2 - Base containers

## Purpose
This overlay builds on the documented Phase 1 base_classes.py. It changes only
base_lib/core/base_container_classes.py and adds its regression tests. The
original archive, Phase 1 code, other modules, and your Git repository remain
unchanged. Use the Phase 1 documented version as the prerequisite.

## Integration
From home_repo, stay on the existing Phase 1 development branch. Verify a clean
working tree before proceeding, and compare local edits before copying anything.

    git status --short
    git branch --show-current

Extract this archive into a separate temporary folder. Copy the revised
base_lib/core/base_container_classes.py and tests/test_base_container_classes_phase2.py
into the corresponding locations in home_repo. Do not replace the entire
base_lib directory and do not overwrite Phase 1 files.

With the project's Python 3.10 virtual environment active:

    python -m unittest discover -s tests -p "test_base*.py" -v

Or, if pytest is installed:

    python -m pytest tests/test_base_classes_phase1.py tests/test_base_container_classes_phase2.py -v

Review your changes and run tp's own tests/workflows before merging:

    git diff -- base_lib/core/base_container_classes.py
    git status --short
    git add base_lib/core/base_container_classes.py tests/test_base_container_classes_phase2.py
    git commit -m "Phase 2: Improve container classes and regression tests"
    git push

## Changes
- BaseContainer: initializes inherited header/debug metadata, prints index 0
  correctly, handles explicit empty sort input, validates the CSV data before
  writing, and uses one DataFrame concat rather than one concat per row.
- BaseList: retains the original wrapping convention for plain values and
  initializes inherited metadata. Removing a value still removes all matches.
- BaseDict: unwraps scalar wrapper keys consistently on insert, membership,
  lookup and removal. Missing-key logging accepts non-string keys.
- BaseSet: normalizes keys consistently to strings for insertion, lookup,
  membership and removal; removes the duplicate counter with a member. A
  duplicate counter begins at 0, not 1, and a duplicate append returns False.
- BaseTuple: append/remove replace the backing tuple rather than trying to
  mutate an immutable tuple.
- BaseDF: exports a copy of a DataFrame or a list of typed records, supports
  row appends on pandas 2.x, and returns a first row using iloc.
- BaseFileObject: uses the configured base filename, creates the Backup
  directory as needed, copies bytes, and applies the requested DataFrame index.
- BaseReaderWriter: initializes missing configuration attributes, accepts empty
  DataFrames in getDF, honors explicit unique-row columns, supports raw CSV
  reads, and rebuilds export_df from current records each time. Zero and False
  remain meaningful values; numeric conversion runs once after creating the
  DataFrame, and missing columns are skipped.
- Added targeted class/method docstrings and explanatory comments.

## Compatibility / review points
- All existing class and method names remain. BaseList still wraps non-BaseObject
  values in BaseString; no new mandatory constructor parameters.
- Sorting an empty container with no explicit data still returns None; an
  explicitly supplied empty list returns [].
- Set keys retain legacy str(value) representation, and has("ABC") now
  checks one multi-character key. Pass ["A", "B", "C"] to check separate keys.
  getFirst returns an arbitrary set element, not insertion order.
- BaseDict scalar wrappers use getBase() for keys; key objects must unwrap to
  hashable values. Dictionary iteration continues to return keys.
- Plain container DataFrame export now produces a continuous row index.
- BaseDF iteration on a DataFrame continues to yield column labels, matching
  pandas. Use getBase().iterrows() for rows; list-backed symbol searches are
  unchanged. DataFrame-backed remove requires an explicit pandas drop call.
- BaseReaderWriter maintains its existing attribute-based export schema
  (including private attributes), but does not use the old stale-cache behavior.
  It recalculates each time and calls assignFormats once per export rather than
  per record. Custom overrides can still mutate self.export_df in place.
  Existing custom column formats are preserved between reads; reset colFormats
  if you change the target class and need to regenerate the formats.
- getDF prefers df_list set via setDataFrame, then the raw file DataFrame.
  export_class_data_to_df uses the backing object from getBase, as before.
- BaseFileObject keeps skipfooter=1 as the historical default. Explicitly pass
  skipfooter=0 for files with no trailer. index_col uses column label(s) and
  is applied after typed-row conversion so the original field is available.
  Backups retain the original dated filename and overwrite a same-day backup.
  deleteLastLine still modifies the input file, but only if explicitly invoked.
- saveToCSV does not remove the original before data preparation; CSV writing
  itself is not atomic. Use care when overwriting important files.
- No changes to ETL, Excel formatting, logging, currency semantics, or package
  dependencies in this phase. No full tp integration test was possible because
  tp source was not supplied. Your pandas 2.2.3 environment is not installed
  locally; verification used pandas 2.3.3 and Python 3.10.0.
- Some legacy behaviors remain deliberately unchanged (e.g. BaseDict.getFirst
  inherited indexing, list-backed symbol lookups, and arbitrary set order).
  Further interface changes should be considered with tp compatibility in mind.

## Verification
28 Phase 2 regression tests plus 23 Phase 1 regression tests (51 total).
Tests use unittest and are pytest-discoverable; pytest was not installed
in this environment. The updated module is parsed for Python 3.10 compatibility.
