# Phase 4C - ETL pipeline coordination

## Scope and installation

This overlay changes base_lib/etl/prim_etl.py and adds pipeline regression
tests. Phases 4A and 4B (base_etl.py and base_load.py) remain unchanged.
The earlier core and Excel modules remain unchanged.

Extract the ZIP separately. Copy:
- base_lib/etl/prim_etl.py
- tests/test_etl_pipeline_phase4c.py
- PHASE4C_CHANGELOG.md (to docs/PHASE4C_CHANGELOG.md)

Do not replace the entire repository or etl directory.

## Pipeline interface and compatibility

The original prim_etl snake_case classes remain in place: ETLError,
StepAudit, LoadResult, TransformResult, ExtractResult, ETLContext, ETLReport,
BaseLoad, DataFrameLoad, CSVLoad and BaseETL. Existing dataclass fields and
positional constructor order are preserved. Existing legacy loaders retain
their original row converter contract (target_class.from_dict), validation,
and return types. No automatic aliasing or replacement of legacy dataclasses
with the differently named 4A/4B classes is performed.

BaseETL still executes reference loads, main loads, transformation, then
extraction. It returns the same ETLContext instance. Failure raises by
default as before and stops later stages. Existing dynamic transformer and
extractor assignments and subclass-defined components still work.

New BaseTransform and BaseExtract abstract dataclasses define the simple
name + run(context) contract. Implement run in a subclass and register it
with set_transformer/set_extractor. Existing duck-typed components with
name and run continue to be usable; the new classes are not mandatory.
Transformer and extractor defaults are class-level None, so old positional
constructors and subclasses with class attributes or read-only properties
continue to work. Register them through the setters or existing assignments,
not through new constructor parameters.

## Phase 4A/4B bridge

BaseETL.add_ref_load and add_main_load accept both prim_etl loaders and
actual instances of base_load.BaseLoad (including CSVLoad/DataFrameLoad).
They set the appropriate name and LoadType/load_type conventions. Direct
registration through ref_loads/main_loads dictionaries is also supported.

The coordinator reads legacy result fields (is_valid, prepared_data, etc.)
or the foundation result fields (IsSuccess, PreparedData, etc.) as
appropriate. Modern foundation results must be IsSuccess, i.e. valid and
free of errors. Legacy results keep the original is_valid check.
Foundation typed data uses the current LoadResult.ObjectList, not a stale
loader property. Reference/main typed-object routing uses the registered
group instead of a potentially stale load_type. Legacy registered group
routing is also corrected.

Transform/extract components may return either the legacy result or the
corresponding base_etl result. They receive the original prim_etl.ETLContext,
with its snake_case attributes and get_main/get_ref/get_derived methods.
The two ETLContext classes have not been merged; the result/loader bridge
does not make the PascalCase foundation context interchangeable.

## Auditing and failure handling

- Exactly one audit entry per attempted built-in stage, including failed
  loads, transforms, extracts, and missing component configuration.
  The old implementation could register failed steps twice.
- Detailed result errors and a stage-level failure summary are both
  retained, as in the previous implementation. The audit itself is not
  duplicated. Unexpected exceptions are recorded and propagated by default.
- Missing transformers/extractors produce explicit ValueError messages and
  failure audits. A custom overridden stage that raises without recording
  an error receives a fallback pipeline error entry.
- Control-flow exceptions such as KeyboardInterrupt are recorded at the
  built-in stage boundary and re-raised; they are never suppressed.
- StepAudit completion matches the start timestamp's timezone.
- ETLReport.to_audit_df() provides stable snake_case audit columns.
- ETLReport.is_success keeps the original no-errors meaning.
  is_successful(strict=True) additionally requires one or more recorded
  audits, all completed with SUCCESS. It checks recorded audits, not whether
  every possible stage in a custom pipeline was configured.

## Optional rerun configuration

New parameters are keyword-only:
- reset_on_run=False: the default retains context and cumulative report
  entries, preserving the original behavior. True explicitly clears all
  context dictionaries and transformed_data, plus current report entries,
  before a new run. This also clears caller-shared dictionaries in place.
  It retains registered components and context/report identities. Do not
  opt in if prepopulated reference data must be retained.
- raise_on_error=True: the original fail-fast behavior. False records the
  error, stops later stages, and returns context (possibly partially filled).
  Call report.is_success and inspect errors. Direct stage method calls
  still raise; this option applies to BaseETL.run.

ETLContext.reset() and BaseETL.reset() can also be called explicitly.
Legacy loader object-list state remains governed by the old loader; the
4B loader offers ClearObjectListOnRun=True as a separate opt-in.

## Example usage

    from base_lib.etl.base_load import CSVLoad
    from base_lib.etl.prim_etl import BaseETL, BaseTransform, BaseExtract
    from base_lib.etl.base_etl import TransformResult, ExtractResult

    class TradeTransform(BaseTransform):
        def run(self, context):
            df = context.get_main("trades").copy()
            result = TransformResult(
                Name=self.name, OutputData=df, RowCount=len(df), IsValid=True
            )
            return result

    class TradeExtract(BaseExtract):
        def run(self, context):
            result = ExtractResult(
                Name=self.name, Outputs={"Results": context.transformed_data},
                IsValid=True
            )
            return result

    etl = BaseETL("TradeProcessing", reset_on_run=True)
    etl.add_main_load(CSVLoad(
        Name="trades", FilePath="history.csv",
        RequiredColumns=["Symbol", "Quantity"]
    ))
    etl.set_transformer(TradeTransform("prepare"))
    etl.set_extractor(TradeExtract("results"))

    context = etl.run()
    df = context.extract_data["Results"]
    audit_df = etl.report.to_audit_df()

## Verification

138 tests passed: 118 prior tests and 20 Phase 4C tests. The suite includes
a complete legacy pipeline, a mixed legacy/4B real-CSV pipeline, 4A results,
reference/main object routing, subclass-defined stages, failures and
single-audit behavior, reset/capture settings, and the previous multi-sheet
Excel regression. Tests ran on Python 3.10.0, pandas 2.3.3, xlsxwriter 3.2.9
and openpyxl 3.1.5 using unittest. Tests are pytest-discoverable but pytest
is not installed. The prior core tests used the packaged Phase 3 Logger,
not the user's manual local implementation. Full tp application behavior
and exact project dependency versions still require local verification.

## Git integration

From home_repo on the existing development branch, with the project venv:

    git status --short
    python -m unittest discover -s tests -p "test_*.py" -v
    git diff --stat
    git add base_lib/etl/prim_etl.py
    git add tests/test_etl_pipeline_phase4c.py
    git add docs/PHASE4C_CHANGELOG.md
    git commit -m "Phase 4C: Coordinate ETL pipeline and preserve loader compatibility"
    git push

Verify the actual tp workflow before committing. Phase 5 will address Excel
utilities; Phase 6 will address centralized common imports and integration.
No source files in the actual Git repository were modified.
