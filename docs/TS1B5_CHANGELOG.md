# TS1B.5 - Ticker Universe and Security Master Synchronization

Requires TS1A through TS1B.4. Additive only: no earlier TS, TP, base_lib,
common_include, existing files or Redis schemas are modified.

## Apply

Copy these files into home_repo preserving relative paths:

- ts/reference/ticker_file_loader.py
- ts/reference/ticker_universe.py
- ts/reference/ticker_universe_service.py
- tests/test_ts_ticker_universe_1b5.py
- TS1B5_CHANGELOG.md (copy into docs/)

The existing openpyxl package is used only for XLSX/XLSM reads. CSV
uses the Python standard library. No new package installation required
if your existing environment has openpyxl, Redis and (for optional
Yahoo lookups) yfinance. No dependency upgrade was performed.

## Concept

    sp_500.xlsx          -> sp500
    nasd_100.xlsx        -> nasdaq100
    ticker.csv           -> ticker_file
    MySymbols.xlsx       -> my_symbols

    TickerFileLoader -> TickerUniverse -> TickerUniverseService
                                               |
                                RedisTickerRepository (master)
                                               |
                                 active-only TickerRegistry
                                               |
                                 later MarketDataService refresh

All unique valid symbols in ALL four sources enter the Security Master,
including UNKNOWN or future unsupported types. Active membership stays
separate. Every run rebuilds membership from the current source files;
an inactive symbol remains permanently known in the master. A removal
from one source does not remove the symbol from another source.
The source files remain authoritative for membership, so membership is
not duplicated into Redis or persisted as a separate master attribute.

TickerUniverse.by_source is immutable, mapping source names to
normalized symbol sets. APIs include symbols(source=None),
sources_for(symbol), size(source=None), source_names(), and
prioritized_symbols(source_priority). The combined universe is
deduplicated; a shared symbol retains each source membership.

## Source configuration and validation

TickerFileLoader.default_sources(data_directory) configures the four
existing files by name; no hard-coded data directory or legacy include.
Defaults match existing prep_ticker_list(): first column, first Excel
sheet, first data-record header. Each file is read and its specific
ticker column extracted independently, so differing column names
cannot lose a source's symbols (as concat-first-column logic can).

Customize per file if necessary:

    from ts.reference.ticker_file_loader import TickerFileLoader, TickerSource

    loader = TickerFileLoader()
    sources = [
        TickerSource("sp500", r"G:\My Drive\vepar\sp_500.xlsx", column="Symbol"),
        TickerSource("my_symbols", r"G:\My Drive\vepar\MySymbols.xlsx",
                     column="Ticker", sheet_name="Watchlist"),
    ]
    loaded = loader.load(sources)
    print(loaded.universe.symbols())
    print(loaded.universe.sources_for("AAPL"))

Adapt the illustrative column/sheet names to the actual workbook. A
column can be a zero-based position. Set has_header=False for a file
without headers. Named columns require the header. CSV input is UTF-8
(with optional BOM), comma-separated. Excel uses read-only/data-only
mode (formula cells use cached values; formula calculation is not
performed). Original files are not modified.

Keep leading zeros and literal NA in text; normalize symbol case and
trim outer whitespace, preserve punctuation. Empty values, comment
prefix # and repeated SYMBOL/TICKER rows are ignored. Numeric or
boolean Excel entries (including numbers displayed with leading zeros)
are reported, not coerced to fabricated symbols. Review invalid rows
and store true identifiers as Excel text. Source reports include
unique count, duplicates, ignored rows and row issues. Row numbers
are logical records (not physical CSV lines with multiline quotes).
Blank/header-only sources contribute zero symbols. Missing or malformed
files, missing/ambiguous named columns and absent sheets fail the load
instead of silently shrinking the universe. The CLI blocks live sync
on row issues unless --allow-invalid-rows is explicitly supplied after
review. API callers should check loaded.issue_count before syncing.

## Start here: preview your actual files (NO Redis or Yahoo connection)

From home_repo, using the directory in your existing project:

    python -m ts.reference.ticker_universe_service --data-dir "G:\My Drive\vepar"

Verify that each of the four source counts is reasonable, and that
the combined unique count includes all your tickers. Data files
may be located elsewhere; pass your actual directory.

## Register all symbols in the persistent Security Master

Choose your actual intended dedicated master Redis instance. Port
6380 is illustrative only, NOT automatically set up by this package.
If you are temporarily testing on 6379, remember your legacy TP
debug FLUSHALL can wipe the master on the same server, even if db
differs. Configure persistence/backups for durable operation.

    python -m ts.reference.ticker_universe_service --data-dir "G:\My Drive\vepar" --sync --redis-host localhost --redis-port 6380

This performs explicit master WRITES for new identities only; the
default reference lookup limit is zero so no Yahoo requests occur.
All existing metadata is retained. No automatic market-data fetch.
The summary shows active count, new and reused master identities,
unknown count and currently eligible tickers. Redis authentication
may be provided via TS_REDIS_USERNAME and TS_REDIS_PASSWORD from the
environment; optionally use --redis-db. The CLI is designed for local
non-TLS Redis; use programmatic RedisConfig for a TLS connection.

## Resolve UNKNOWN classifications incrementally

After verifying the import, explicitly opt in to Yahoo lookup, reuse
the same master endpoint, and set a bounded number of UNKNOWN ticker
lookup attempts per run:

    python -m ts.reference.ticker_universe_service --data-dir "G:\My Drive\vepar" --sync --redis-host localhost --redis-port 6380 --resolve-limit 25

Default priority is my_symbols, then ticker_file, then all remaining
active symbols sorted. Use --priority-source my_symbols
--priority-source nasdaq100 to customize priority; each source is
deduplicated across overlaps. Existing classified tickers are skipped
for reference lookup. No second classification of known securities.
The limit counts ticker lookup attempts, not HTTP requests; a single
yfinance lookup can involve multiple requests. Choose a small batch
initially. No automatic retries or sleeps. The first expected provider
error stops subsequent lookups for the run (to avoid worsening rate
limits/outage); all valid identities were registered first. No-data
responses are reported but do not erase or classify the ticker.
Remaining UNKNOWN records can be resolved in a later run.

If repeatedly unresolved symbols consume the limit, skip them for the
current run without changing universe membership:

    ... --resolve-limit 25 --skip-reference BAD1 --skip-reference BAD2

Programmatic providers may configure explicit Yahoo symbol aliases; the
CLI does not guess aliases. Reference status per symbol is KNOWN,
RESOLVED, DEFERRED, NO_DATA, PROVIDER_ERROR or METADATA_CONFLICT.

Only UNKNOWN records are eligible for automatic classification.
The service merges missing descriptive fields, preserves existing
nonempty metadata, and leaves a conflicting UNKNOWN record unchanged
for review rather than overwriting curated information. The source and
verified_at describe the provider-confirmed classification and supplied
fields; retained curated fields are not automatically verified.
A known classification is not silently replaced even if the ticker
appears in a different file. Existing repository single-metadata-writer
assumption still applies; rechecking the master after lookup does not
make this a full CAS. Registration and classification are independent,
not a transaction across all tickers. Registration counts assume no
competing writer, and failures may leave already registered/updated
records intact. Run again to continue.

## Application integration example

    from ts.infrastructure.redis_connection import RedisConfig, RedisConnection
    from ts.reference.redis_ticker_repository import RedisTickerRepository
    from ts.reference.ticker_file_loader import TickerFileLoader
    from ts.reference.ticker_universe_service import TickerUniverseService
    from ts.market.yahoo_finance_provider import YahooFinanceProvider

    loader = TickerFileLoader()
    loaded = loader.load(loader.default_sources(r"G:\My Drive\vepar"))
    if loaded.issue_count:
        raise ValueError("Review ticker row issues before sync")

    connection = RedisConnection(RedisConfig("localhost", 6380))
    client = connection.connect()

    try:
        master = RedisTickerRepository(client)
        provider = YahooFinanceProvider(symbol_aliases={"BRK.B": "BRK-B"})
        service = TickerUniverseService(master, provider)

        result = service.sync_security_master(
            loaded.universe, reference_limit=25,
            priority_sources=["my_symbols", "ticker_file"],
        )
        registry = result.registry                 # current active universe only
        tickers = result.eligible_tickers()        # default STOCK/ETF policy
        my_tickers = result.eligible_tickers(source="my_symbols")
        print(registry.size(), len(tickers), len(my_tickers))
    finally:
        client.close()

TickerPolicy is configurable for eligible securities, separate from
master membership. All known and unknown symbols stay registered.
Market-data refresh for these eligible tickers is TS1B.6, not this phase.

## Offline demos and tests

    python -m ts.reference.ticker_file_loader
    python -m ts.reference.ticker_universe
    python -m ts.reference.ticker_universe_service

    python -m unittest discover -s tests -p "test_ts_ticker_universe_1b5.py" -v
    python -m unittest discover -s tests -p "test_ts_*.py" -q

All 133 TS-specific tests passed on Python 3.10, including the 22 new tests.

22 new offline tests cover four-file reading with differing headers,
source membership, normalization, duplicates, invalid rows, missing
files and columns, headers/sheets, immutable membership, permanent
master retention, prioritized bounded classification, explicit skips,
no data, failure stopping, curated metadata, eligibility, preview and
explicit sync. Temporary synthetic CSV and XLSX files are used with
a simulated Redis client and reference provider.

Actual input files were not read during development and no actual
Redis or Yahoo requests were made. The prior whole-repository
regression outcome was blocked by the environment security review over
potential external telemetry, so only offline TS-specific tests were
run for this phase.

Next: TS1B.6 - universe-wide market data refresh, batching/cooldown
and efficient scheduling; avoid fetching market data for inactive
or UNKNOWN tickers. A future persistent reference retry queue can
address repeated no-data lookups.
