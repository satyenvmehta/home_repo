# TS1B.5B - Final simplified typed ticker loading

Supersedes the earlier uncommitted TS1B.5B, B1 and simplified packages.
Apply the combined base_lib7A.3/TS1B.5B package over the repository root,
after base_lib 7A.2A and TS1B.5A. No revert required.

TS now calls E.LoadFile directly once per source. No file extension
branch, ticker-specific load subclass, _create_load, CollectionFactory,
BaseETL pipeline or pipeline.context lookup is required.

Generic conversion returns a list of valid Ticker objects. The source
files may contain irregular headers, comments, blank cells, repeated
headers and invalid ticker values; the existing optional
ObjectDataFactory callback records these input issues and prepares valid
symbols for conversion. Deduplication and combined universe membership
are processed after the typed collection is returned. The same source
reports, per-file audits, and Security Master synchronization interface
are retained. A source failure prevents a partial universe from being
returned. Unsupported extensions are now checked at load time rather
than by the TickerSource constructor.

Clean standard inputs do not need that callback:

    from base_lib import etl as E
    from ts.core.ticker import Ticker

    tickers = []
    for file in files:
        loader = E.LoadFile(FilePath=file, TargetClass=Ticker)
        result = loader.run()
        if not result.IsSuccess:
            raise ValueError(result.Errors)
        tickers.extend(result.ObjectList)

This assumes the input column is named symbol; otherwise configure
ColumnMap={"Symbol": "symbol"}. Normal pandas table mode follows the
selected reader's missing-value and dtype rules.

The existing application interface remains:

    from ts.reference.ticker_file_loader import TickerFileLoader

    loader = TickerFileLoader()
    sources = loader.default_sources(r"G:\My Drive\vepar")
    loaded = loader.load(sources)
    tickers = loaded.tickers()

## Testing

    python -m ts.reference.ticker_file_loader

127 ETL and 63 ticker tests passed. Actual source files, live services
and the full repository suite were not tested. TS requires raw-row mode,
so legacy XLS files are not supported by the ticker source loader.

Copy PHASE7A3_CHANGELOG.md and this updated TS1B5B_CHANGELOG.md to docs/.
The superseded TS1B5B1_CHANGELOG.md should not be staged.
