# Phase 6B - Standardization of imports

Apply after Phase 6A. This change centralizes common standard-library symbols
through base_lib.common.std, while keeping existing classes, method bodies,
annotations, debugger breakpoints and exported names intact.

## Package contents

- PHASE6B_IMPORTS.patch: grouped import changes to 13 files (std plus 12
  existing implementation modules). Apply with git apply; do not replace
  whole source files.
- tests/test_standard_imports_phase6b.py: eight new tests.
- PHASE6B_CHANGELOG.md: copy into docs/.

## Design choice

For an established module, use one grouped explicit import:

Before:

    from dataclasses import dataclass, field
    from datetime import datetime
    from typing import Any, Optional

After:

    from base_lib.common.std import dataclass, field, datetime, Any, Optional

The original names remain available at module scope. This is deliberate:
changing every reference to S.dataclass/S.Optional would create a much
larger diff and could break legacy imports or runtime annotation resolution.
New code can use either explicit named imports or the alias style:

    from base_lib.common import std as S

    @S.dataclass
    class Record:
        name: str
        amount: S.Optional[float] = None

Do not use wildcard imports from common.std; they could shadow names such
as the time module with datetime.time. Existing legacy wildcard imports
remain intact for backward compatibility.

## Changes

Expanded common.std with ABC, abstractmethod, Enum, UnionType, Type,
get_args, get_origin and get_type_hints. All exports are the original
standard-library objects (no wrappers or duplicate classes).
This module remains usable without third-party site packages.

Files migrated to one grouped common.std import:

- core/base_classes.py
- core/base_container_classes.py
- core/PANDAS_UTILS.py
- core/parallel_execution.py
- core/sys_utils.py
- core/trycatchfinally.py
- etl/base_etl.py
- etl/base_load.py
- etl/prim_etl.py
- excel_utils/excel_base.py
- excel_utils/excel_creator.py
- excel_utils/excel_updater.py

34 selected standard-library import declarations became 12 grouped
declarations. graphics_util and example_load already use common.std.
Specialized imports (inspect, threading, time, pathlib module namespaces,
third-party libraries and direct peer-class imports) stay as-is.
Keep __future__ and TYPE_CHECKING imports conventional and direct.
The standalone dependency checker deliberately keeps direct stdlib imports
so it can run even if the package initialization is broken.
Legacy experiments, common_include and tp are unchanged.

## Safely apply to your working repository

1. Make sure Phase 6A is committed. Extract the ZIP into a temporary folder.
2. Copy PHASE6B_IMPORTS.patch to the home_repo root.
3. From home_repo run:

       git apply --check .\PHASE6B_IMPORTS.patch

   If the check succeeds, run:

       git apply .\PHASE6B_IMPORTS.patch

   This edits only the specified import lines. It does not stage or commit.
   If the check fails, stop and inspect the error rather than overwriting
   local changes or forcing the patch. Send the reported conflict for help.
   It was successfully applied to a separate copy of the Phase 6A baseline;
   the actual home_repo was unavailable for testing.

4. Copy tests/test_standard_imports_phase6b.py into tests/.
5. Copy this changelog into docs/PHASE6B_CHANGELOG.md.
6. Review git diff and run:

       python -m base_lib.common.dependency_check
       python -m unittest discover -s tests -p "test_*.py" -q

7. Run the normal tp application smoke test; when satisfied, stage the
   intended source, test and documentation files. Do not commit the ZIP
   or the delivery patch itself.

## Verification

All 180 tests passed on Python 3.10 (172 previous + 8 new). The original
ML example still reports its pre-existing backslash escape warning under
unittest, but it has not been changed.

- Compared ASTs before/after for all 12 migrated implementation modules:
  all non-import statements (including class and function bodies) are
  identical. Non-migrated import statements remain in their original order.
- Tested re-export identity for all migrated names, type-hint resolution,
  legacy wildcard exports, time-module name collision prevention, new
  dataclass alias style, and std without third-party site packages.
- Applied the patch in a clean copy and verified the resulting 13 files
  match the tested source.
- Phase 6A checker: 55 modules, zero errors, two existing wildcard warnings.
- The actual tp project was not available for running its smoke tests.
