# Phase 5 - Excel utilities

Date: 2026-12-24

Apply after Phases 1 through 4C. This is an overlay, not a full repository.
No changes to ETL, containers, logging or the application code.

## Changes

| File | Improvement |
| --- | --- |
| excel_base.py | Consolidates the duplicate conditional_format declaration; shares formula construction for text and regex rules; handles all four font styles and caches formats. |
| excel_creator.py | Skips truly empty DataFrames before calling the custom formatter, preserves values/formulas/number formats when filling an individual cell, fixes invalid row and column coordinates (including AA/AB), handles zero-column sheets, uses positional columns for width calculation. |
| excel_updater.py | Correct package import; proper openpyxl rules for all ConditionOp values; supports fonts, opaque RGB fills and single-cell fill_range; adds explicit returns. |
| tests/test_excel_utilities_phase5.py | Nine workbook-level regression tests for creation and updating. |

## Compatibility

Existing public method names and signatures, dataclass fields, Condition,
ConditionOp, FillColor and FileFont are unchanged. Existing custom formatter
signature remains (excel, df, sheet_name). No new dependency.

create_excel still skips zero-row DataFrames, but now skips their callbacks
as well. For an entirely empty dict/result set, xlsxwriter produces its
default blank Sheet1. Direct add_sheet can create a header-only sheet.
Existing BaseReaderWriter prepared export data is preserved by Phase 2.1;
Phase 5 does not alter that implementation. All worksheets are added
within one pandas writer context; the writer closes on context exit.
Do not call excel.save() inside a writer context. For standalone
ExcelCreator, call save() once after adding every sheet.

Creator fill_cell now uses an unconditional conditional-formatting formula
rather than writing an empty string over the value. It does not change the
underlying static cell style; earlier overlapping conditional rules may
take precedence. Updater fill_cell applies a static cell fill as before.
Existing Creator fill_range uses the no-errors conditional-format rule.

condition_format_row now uses valid A1 references across DataFrame width.
condition_format_col uses data rows (2 through len(df)+1), not the header
or an entire column. These helpers test each cell independently.

For both engines CONTAINS / NOT_CONTAINS now serialize as expression rules
using Excel SEARCH, which supports case-insensitive wildcard matching.
Embedded double quotes are escaped. REGEX uses _xlfn.REGEXTEST and requires
an Excel version that supports it. Python libraries do not evaluate it;
the tests verify saved rules, not Excel's visual rendering or calculation.
FileFont.NORMAL specifies no font override. BOLD, ITALIC and BOLD_ITALIC
are supported by both engines.

## Apply and test

1. Extract ZIP into a temporary folder.
2. Copy base_lib/excel_utils/*.py from the overlay to the corresponding
   repository directory. Review diffs first if you have local edits.
3. Copy tests/test_excel_utilities_phase5.py into tests/.
4. Copy this changelog to docs/PHASE5_CHANGELOG.md.
5. From the repository root:
   python -m unittest discover -s tests -p "test_*.py" -v
6. Exercise your actual tp app, especially _saveResults with multiple tabs,
   formatters, number formats and empty result sets.
7. Review git diff and commit only the intended files.

## Validation scope

The nine new tests generate, reopen and inspect actual temporary XLSX files,
including numeric and text rules, every font style, multi-tab output, empty
results, values, formulas, number formats, and updater save.
The actual tp application and desktop Excel were not available for testing.
