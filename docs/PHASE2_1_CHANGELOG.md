# Phase 2.1 - Prepared Excel export compatibility fix

## Reported regression

Saving multiple worksheets failed with:

    KeyError: 'Sheet not found: Results. Available: []'

The original Excel creator skips adding sheets with zero rows, but it still
calls the custom formatter. The Phase 2 BaseReaderWriter method always rebuilt
export_df, discarding DataFrames prepared by callers when the backing
container had no rows. A synthetic regression test using the original
ExcelCreator, preassembled Results data, and a Summary tab reproduced the
exact reported exception with the original Phase 2 implementation.

## Change

This overlay contains the complete corrected Phase 2 container module,
revised Phase 2 tests, and this document. Phase 1 is unchanged.

BaseReaderWriter.export_class_data_to_df(refresh=False) now:
- Preserves a prepared export_df with more than one row by default, retaining
  the original behavior.
- Also preserves a single prepared row if there are no backing records.
- Retains the improvements for building DataFrames from live records and
  preserving zero and False.
- Offers refresh=True to rebuild explicitly, even if export_df is populated.
  This is opt-in because caller-prepared data may include transformations
  necessary for Excel.
- Retains original behavior of saving the workbook only once at context exit.
  The Excel creator itself is unchanged; the independent empty-sheet
  formatter issue should be addressed deliberately in Phase 5.

The existing Phase 2 notes about automatic fresh export are superseded by
this compatibility fix. Code that needs a refreshed export should call
export_class_data_to_df(refresh=True), or clear export_df before exporting.
If a subclass overrides this method, it must opt into the new keyword
parameter before using refresh=True.

## Verification

Python 3.10.0, pandas 2.3.3, xlsxwriter 3.2.9 and openpyxl 3.1.5.
55 tests passed (23 Phase 1 and 32 Phase 2/2.1).
The original Phase 2 reproduced the exact reported KeyError in the synthetic
two-sheet regression test. Phase 2.1 generated the workbook, invoked both
formatters, and verified both worksheets and their data by reading it back.
The user's tp source is not accessible in the current workspace, so the
full tp run remains necessary to confirm the compatibility fix in production.

## Install and validate

Use this in place of the previous Phase 2 overlay, including if Phase 2
was reverted to the original module. From your existing development branch:

1. Compare local changes and copy the revised container Python file and
   revised test file to their matching paths inside home_repo.
2. Save this changelog under docs.
3. Activate your existing venv and run:
   
       python -m unittest discover -s tests -p "test_base*.py" -v

4. Run the actual tp workflow before committing. Verify all expected sheets
   and data, not only whether the file is saved.
5. If the original issue remains, inspect the Results DataFrame immediately
   before the add_sheet conditional in create_excel. In particular, record
   type(dobj), df.shape, and (for a BaseReaderWriter) dobj.export_df.shape
   before the export call, plus type(dobj.getBase()) and its length.

No source files in the actual Git repository were modified by this work.
