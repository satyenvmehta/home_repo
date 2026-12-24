# base_lib Phase 1 - Core classes

## Installation (review first)

This is an overlay, not a replacement repository. It contains only the revised
base_lib/core/base_classes.py, regression tests and this document. Your original
base_lib.zip and existing home_repo remain untouched.

From your home_repo root, verify your working tree and create a review branch:

    git status --short
    git switch -c ai/phase1-core

If you have uncommitted changes to base_classes.py, compare them before replacing
the file; this overlay was developed from the December 23, 2026 archive.

Extract this ZIP into a separate temporary directory first. Copy its
base_lib/core/base_classes.py and tests/test_base_classes_phase1.py to the
corresponding locations in home_repo. Do not replace the whole base_lib folder.

With your existing Python 3.10 virtual environment active:

    python -m unittest discover -s tests -p test_base_classes_phase1.py -v

The tests are compatible with pytest if you have it installed:

    python -m pytest tests/test_base_classes_phase1.py -v

Review the source and run the existing tp application/tests before committing:

    git diff -- base_lib/core/base_classes.py
    git status --short

If satisfied:

    git add base_lib/core/base_classes.py tests/test_base_classes_phase1.py
    git commit -m "Improve core base classes and add regression tests"

## Changes

- BaseFloat: comparison with regular numeric values now returns the correct
  Boolean result; equality and inequality handle other BaseObjectItem values.
- BaseString: supports comparing a wrapped string to an ordinary string.
- BaseInt, BaseBool and BaseString initialize the inherited debug/header state.
- BaseObjectItem.from_dict: no longer calls the nonexistent _to_type method;
  accepts the existing _item representation through the from_value factory.
- BaseObject.from_dict: respects dataclass init fields and defaults, ignores
  unknown fields, handles Optional[T] and T | None, and retains values already
  wrapped in the requested type.
- BaseObject.toDF: unwraps one level of BaseObjectItem fields to their primitive
  values (not recursive); preserves zero and False in its display string.
  The existing (DataFrame, display string) return shape and short custom headers
  remain supported.
- BaseMoney.from_value: parses accounting negatives such as ($1,234.50) and
  consistently recognizes pandas missing values.
- BaseDate: accepts date and datetime instances as well as MM/DD/YYYY strings.
  isToday compares actual date values; comparisons accept date, datetime,
  string and BaseDate; invalid date formatting error reports the correct format.
  The existing "--" sentinel still maps to 01/01/1900.
- Removed duplicate remove_dollarsign and isZero definitions (same behavior).
- Removed the unused pandas_market_calendars import from this core module.
  trading_calendar.py still owns its separate calendar dependency.
- Simplified the module's direct-run demo to the existing Trade conversion
  example; all named demonstration functions remain available.

## Compatibility notes / review points

Public class names and existing method names remain unchanged. No changes to
BaseContainer or the Excel/ETL APIs in this phase. BaseInt division still
returns a truncated BaseInt; BasePrice rounding, currency display formatting,
and percentage units are unchanged. No recursive serialization is introduced.

Behavior differences to verify in your tp application:
- Missing keys in from_dict now use declared dataclass defaults where present;
  explicit None remains explicit None. Non-init fields are not passed to __init__.
- toDF now yields unwrapped numeric/string/date/Boolean fields, instead of
  wrapper objects. Display strings use primitive values (not padded wrapper
  formatting). This also affects code calling export_class_data_to_df.
- BaseObjectItem.from_dict delegates to from_value, so custom scalar subclasses
  that add constructor fields may need their own from_dict override.
- If external code imported mcal indirectly from base_classes (including via
  wildcard import), it must import pandas_market_calendars itself.
- Invalid date comparisons and missing dates may still raise TypeError for
  ordering; date sentinel and invalid-input policies were not redesigned.
- Direct BaseBool construction retains existing bool(value) semantics;
  use BaseBool.from_value for parsing textual true/false inputs.
- Invalid numeric constructor policies and BaseInt truncation/precision are
  intentionally left as-is to avoid broader semantic changes.
- The original sys_utils module prints sys.path at import; not changed here.

## Verification

23 regression tests passed using Python 3.10.0 and pandas 2.3.3 on Windows.
Tests use the standard unittest runner and are written to be pytest-discoverable;
pytest was not installed locally, so its runner was not exercised.
The updated Python source was parsed for Python 3.10 compatibility.

The tp repository was not supplied. Full application integration, original
dependency-version testing (including pandas 2.2.3), and all other phases
remain to be validated. No upstream Git repository or branch has been modified.

## Documentation revision

Added targeted class and method docstrings and inline comments to explain the
wrapper model, conversion rules, serialization, and legacy behavior.
Python AST comparison confirms no executable source changes apart from docstrings.
If Phase 1 is already installed, only base_classes.py needs replacement.
