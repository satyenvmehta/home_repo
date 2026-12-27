# base_lib Phase 7A.2 — ETL consolidation

Apply after base_lib Phase 7A.1 and TS1B.5A. This is an incremental ZIP with
complete copies of the changed files. Merge any independent local changes
before replacing those files. No new packages and no TP or TS source changes.

## Files

New:

- `base_lib/etl/__init__.py` — public ETL facade, lazy exports.
- `base_lib/etl/etl_models.py` — canonical models, shared model behavior.
- `base_lib/etl/base_transform.py` — transformation contract.
- `base_lib/etl/base_extract.py` — extraction contract.
- `tests/test_etl_consolidation_phase7a2.py` — offline regression tests.
- `PHASE7A2_CHANGELOG.md` — copy into `docs/`.

Updated:

- `base_lib/etl/base_etl.py` — sole coordinator implementation and historical
  foundation-model re-exports, plus a standalone offline demo.
- `base_lib/etl/base_load.py` — canonical model imports and shared header
  preparation helper; 7A.1 CollectionFactory functionality is unchanged.
- `base_lib/etl/prim_etl.py` — legacy adapters using shared model operations
  and the canonical coordinator; no independent coordinator implementation.
- `base_lib/common/etllib.py` — preserved facade, now also exports coordinator
  and stage contracts.

## Public interface for new application code

    from base_lib.etl import (
        BaseETL, CSVLoad, ExcelLoad, DataFrameLoad,
        BaseTransform, BaseExtract, LoadResult, CollectionLoadResult,
        ETLContext, ETLReport,
    )

    pipeline = BaseETL("trading")
    pipeline.add_main_load(CSVLoad(Name="history", FilePath="history.csv"))
    pipeline.run_loads()
    df = pipeline.context.get_main("history")
    audit = pipeline.report.to_audit_df()

The canonical coordinator uses the Phase 4A PascalCase dataclass results,
context, audit and report schemas. The original snake_case context attribute
names are also read/write views of the same underlying data (no duplicate
dictionaries). `get_main` and `get_ref` work alongside `get_main_data` and
`get_ref_data`. For a typed collection, use the existing 7A.1
`TargetClass`/`CollectionFactory` options and `get_main_output`/`get_ref_output`.

For new code, use `report.IsSuccess` or
`report.is_successful(strict=True)`. The previous Phase 4A
`report.is_success(strict=True)` method also remains available.

The canonical audit DataFrame has PascalCase columns (`StepName`, `Status`,
etc.). The old `prim_etl.BaseETL` retains snake_case columns (`step_name`,
`status`, etc.) and the boolean `report.is_success` property. Use the old
import until code relying on these details is migrated. TS1B.5A still uses
this old import and is unchanged in this ZIP.

## Why compatibility adapters remain

- `base_etl.LoadResult` and the other previous foundation model imports
  still resolve to the canonical classes in `etl_models.py`. Their
  dataclass fields and constructor order are unchanged.
- `prim_etl` retains the original snake_case dataclasses and their exact
  positional field layouts. Errors, validation status, context access/reset,
  audit timing, strict success checks and audit table construction reuse
  the canonical model operations. Snake/Pascal aliases expose the same data.
  Shared context getters now use the canonical missing-key message wording.
- `prim_etl.BaseETL` is a thin subclass of canonical `BaseETL`, selecting
  the legacy context, report and audit types. Its execution methods are
  inherited; reference/main registration shares one internal method.
- The canonical coordinator still accepts both original and modern loaders
  and result types. It preserves the legacy `is_valid` success contract,
  while modern results require `IsSuccess` (valid and no errors).
- The legacy `BaseLoad`/`CSVLoad`/`DataFrameLoad` retain their existing
  hooks, signatures and whole-row `from_dict` behavior. They are not silently
  replaced with modern loaders that map fields, normalize values and publish
  objects at a different point. Header preparation is shared. New code
  should use the modern loaders through the public package.
- `FilePath` remains available from previous imports only; no new code needs
  the wrapper. Use native `pathlib.Path` or strings for loader file paths.
- Old class import paths remain resolvable. New canonical model class module
  names are `base_lib.etl.etl_models`; code that introspects exact module names
  or sends newly pickled models to older deployments should be reviewed.

This is deliberate incremental consolidation, not deletion of the legacy
API. Retire its dataclass adapters and loader hooks only after dependent
applications have migrated.

## Testing

From the repository root with the project environment active:

    python -m base_lib.etl.base_etl
    python -m base_lib.etl.base_load
    python -m unittest discover -s tests -p "test_etl*.py" -q
    python -m unittest discover -s tests -p "test_ts_*.py" -q
    python -m base_lib.common.dependency_check

At packaging: 98 selected ETL tests (including all 9 new tests) and 31
selected ticker tests passed (129 total). The two standalone demos and a
fresh-process public import check passed. The import check confirms the
modern facade does not import prim_etl, TP or common_include. The static
dependency checker found zero errors across 59 modules, with two existing
wildcard warnings. Tests used synthetic files and fake/mocked services.
Child-process test cases and broader unrelated repository suites were not
run; no real data, Redis or Yahoo access was used. Run the broader regression
commands on your machine before committing.
