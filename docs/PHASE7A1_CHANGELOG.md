# base_lib Phase 7A.1 — Generic application collections during Load

Requires the committed base_lib Phase 7A and TS1B.5A code. Apply this
incremental ZIP from the repository root. No new dependencies, no changes
to TS or TP, and no changes to the old BaseReaderWriter implementation.
If you independently edited an included file since TS1B.5A, merge these
changes into your version instead of overwriting your edits.

## Files

- `base_lib/etl/base_load.py` — optional collection construction in BaseLoad;
  standalone typed Excel example.
- `base_lib/etl/base_etl.py` — CollectionLoadResult and foundation context storage.
- `base_lib/etl/prim_etl.py` — coordinator stores final collections in its context.
- `base_lib/common/etllib.py` — exports CollectionLoadResult with existing imports.
- `tests/test_etl_collection_phase7a1.py` — new tests.
- `PHASE7A1_CHANGELOG.md` — copy into `docs/`.

## Design

The original BaseReaderWriter / BaseTrades design allows a caller to declare a
target class without implementing its own file parsing. This phase extends the
same idea to the current BaseETL framework. BaseLoad already converts prepared
rows using TargetClass.from_dict (when provided), or the dataclass constructor.
The new optional, keyword-only CollectionFactory runs once after object validation.

    load_raw -> create_prepared -> validate_prepared
        -> convert_to_objects -> validate_objects -> create_collection

The factory accepts one positional argument, a list of validated record objects,
and returns the application collection. It can be a constructor, classmethod or
ordinary callable. No hard-coded inheritance, TP import or second file read is
required by BaseLoad. A shallow list copy is passed, so collection-level sorting
or filtering does not change ObjectList, but the individual records are shared.
Factories should not perform source I/O or mutate shared records unless intended.

## Example — BaseObject records and BaseList collection

    from base_lib.common import etllib as E
    from base_lib.core.base_classes import BaseObject, BaseString, BaseInt
    from base_lib.core.base_container_classes import BaseList
    from dataclasses import dataclass

    @dataclass
    class Trade(BaseObject):
        Symbol: BaseString
        Quantity: BaseInt

    class Trades(BaseList):
        @classmethod
        def from_records(cls, records):
            result = cls()
            result.setBase(records)
            return result

    loader = E.CSVLoad(
        Name="trades",
        FilePath="trades.csv",
        RequiredColumns=["Symbol", "Quantity"],
        TargetClass=Trade,
        CollectionFactory=Trades.from_records,
        CaptureExceptions=True,
    )
    result = loader.run()
    if result.IsSuccess:
        trades = result.OutputObject
        records = result.ObjectList
        df = result.PreparedData
        print(trades.size())
    else:
        for error in result.Errors:
            print(error.Step, error.Message)

For a plain dataclass collection that accepts a list in its constructor, use
`CollectionFactory=Trades` instead. The same interface is inherited by CSVLoad,
ExcelLoad and DataFrameLoad. Header/footer skipping, ColumnMap, wrapper conversion,
UseDataclassDefaults and existing reader options are unchanged. PreserveRawRows
from TS1B.5A is unchanged; those loaders expose RawRow tuples, not automatically
mapped business fields. TS-specific row cleanup and source membership will be
handled in TS1B.5B, not introduced into base_lib.

## BaseETL integration

    from base_lib.etl.prim_etl import BaseETL

    pipeline = BaseETL("trading")
    pipeline.add_main_load(loader)
    pipeline.run_loads()
    trades = pipeline.context.get_main_output("trades")
    records = pipeline.context.main_objects["trades"]
    df = pipeline.context.get_main("trades")

Use get_ref_output(name) for a reference load. The final collections have their
own dictionaries, separate from the original list and DataFrame stores. Context
reset clears these dictionaries in place. A successful reload without a factory
removes the previous collection for that name. Failed loads retain older context
entries according to the existing default retention policy; use reset_on_run=True
with pipeline.run() or reset() explicitly for a new run. A failed collection
creation never publishes a new result into the context.

## Compatibility and errors

- Without CollectionFactory, BaseLoad still returns the original LoadResult
  with the same dataclass fields, constructor and behavior. Its OutputObject
  class default is None. With a factory, BaseLoad returns CollectionLoadResult,
  a LoadResult subclass with the additional keyword-only OutputObject field.
- No TargetClass or a non-callable factory fails configuration before loading.
- If row conversion or validation fails, the factory is not invoked.
- Factory exceptions obey CaptureExceptions. When captured, the error stage is
  create_collection. A factory returning None is rejected. A falsey but non-None
  output (such as an empty result collection after filtering) is accepted.
- The existing empty-input typed validation policy is unchanged. Empty input
  does not automatically invoke the collection factory.
- ObjectList is set only after the requested collection is constructed; a failed
  run has no new result list or output. The loader's previous list is retained
  unless ClearObjectListOnRun=True, as before.
- The output collection lives on the result and in the pipeline context; no
  extra mutable output state is kept on the reusable loader itself.
- The original TP Historys/Positions/Orders construction currently reads the
  files inside __post_init__. Do not pass those classes directly as factories.
  They can be migrated later to a from_records interface that does not read files.
  This phase does not modify those classes or promise their production behavior.

## Run and test

From home_repo, with the project's existing Python environment active:

    python -m base_lib.etl.base_load
    python -m unittest discover -s tests -p "test_etl*.py" -q
    python -m unittest discover -s tests -p "test_ts_*.py" -q

The demo uses a temporary workbook with synthetic records. It creates a typed
BaseList collection without live services or existing data files.

New tests exercise CSV/Excel/DataFrame loaders, dataclass and BaseObject records,
BaseList and plain collection classes, one-time factory execution, list structure
isolation, error handling, backward compatibility, both pipeline groups, and
context reset. The real user history/positions/orders files and Redis are not used.

Verification at packaging: all 17 new tests and the original Phase 4A exact
LoadResult field/constructor compatibility test passed after the final change.
The typed Excel demo also ran successfully on the final version. The broader final
regression command was blocked by environment security review after detecting
unexpected Visual Studio telemetry; full ETL/TS/import-suite results were not
verified for the final version. Run the commands above locally before committing.
