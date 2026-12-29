"""One-time TS initialization: source files, Security Master, initial market cache."""

import argparse
import os

from collections.abc import Iterable
from base_lib.common import std as S
from ts.core.ticker import normalize_symbol
from ts.reference.ticker_file_loader import TickerFileLoader, TickerFileError, TickerLoadResult
from ts.reference.ticker_universe_service import TickerUniverseService, TickerSyncResult, ReferenceStatus
from ts.market.market_data_service import MarketDataService, MarketDataBatchResult


@S.dataclass(frozen=True)
class TSInitializationResult:
    loaded: TickerLoadResult
    sync: TickerSyncResult
    market_batch: S.Optional[MarketDataBatchResult]
    eligible_count: int
    market_offset: int
    market_deferred_reason: S.Optional[str] = None


@S.dataclass
class TSInitializer:
    """Coordinate existing services; no new persistence or provider logic."""

    universe_service: TickerUniverseService
    market_service: MarketDataService
    loader: TickerFileLoader = S.field(default_factory=TickerFileLoader)

    def initialize(self, data: str | S.Path | TickerLoadResult, *,
                   source: S.Optional[str] = None,
                   reference_limit: int = 20,
                   market_limit: int = 5,
                   market_offset: int = 0,
                   skip_reference_symbols: Iterable[str] = ()) -> TSInitializationResult:
        for name, value in (("reference_limit", reference_limit),
                            ("market_limit", market_limit), ("market_offset", market_offset)):
            if type(value) is not int or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")

        # Read and validate every source before changing the Security Master.
        loaded = data if isinstance(data, TickerLoadResult) else self.loader.load(
            self.loader.default_sources(data))
        if loaded.issue_count:
            raise TickerFileError("Review invalid source rows before initialization")
        universe = loaded.universe
        priority = [name for name in ("my_symbols", "ticker_file")
                    if name in universe.source_names()]
        selected = set(universe.symbols(source))
        if isinstance(skip_reference_symbols, str):
            raise TypeError("skip_reference_symbols must be a collection")
        skipped = {normalize_symbol(symbol) for symbol in skip_reference_symbols}
        # Register the entire universe, but classify only the selected source.
        skipped.update(set(universe.symbols()) - selected)
        sync = self.universe_service.sync_security_master(
            universe, reference_limit=reference_limit,
            priority_sources=priority, skip_reference_symbols=skipped)

        # Use canonical classified ticker objects, never the raw file rows.
        eligible = sync.eligible_tickers(self.market_service.ticker_policy,
                                         source=source, priority_sources=priority)
        batch = None
        reason = None
        if sync.symbols_with_status(ReferenceStatus.PROVIDER_ERROR):
            reason = "Reference provider failed; no further market requests this run"
        elif market_limit == 0:
            reason = "Market initialization disabled"
        elif market_offset >= len(eligible):
            reason = "No eligible tickers at this offset"
        else:
            # Both components use existing cache-first policies and the shared provider.
            batch = self.market_service.get_many(
                eligible[market_offset:], limit=market_limit,
                include_quote=True, include_fundamentals=True)
        result = TSInitializationResult(loaded, sync, batch, len(eligible), market_offset, reason)
        return result


def main(argv: S.Optional[list[str]] = None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--source", help="Restrict classification and market data, not registration")
    parser.add_argument("--resolve-limit", type=int, default=20)
    parser.add_argument("--market-limit", type=int, default=5)
    parser.add_argument("--market-offset", type=int, default=0)
    parser.add_argument("--skip-reference", action="append", default=[], metavar="SYMBOL")
    parser.add_argument("--run", action="store_true", help="Opt in to Redis/Yahoo operations")
    parser.add_argument("--redis-host")
    parser.add_argument("--redis-port", type=int)
    parser.add_argument("--redis-db", type=int, default=0)
    args = parser.parse_args(argv)

    if min(args.resolve_limit, args.market_limit, args.market_offset, args.redis_db) < 0:
        parser.error("Limits, offset and Redis database must be non-negative")
    if args.run and (not args.redis_host or args.redis_port is None or
                     not 1 <= args.redis_port <= 65535):
        parser.error("--run requires explicit --redis-host and valid --redis-port")
    if not args.run and (args.redis_host is not None or args.redis_port is not None or args.redis_db):
        parser.error("Redis options require --run")

    loader = TickerFileLoader()
    try:
        loaded = loader.load(loader.default_sources(args.data_dir))
        selected = loaded.universe.symbols(args.source)
        skipped = [normalize_symbol(symbol) for symbol in args.skip_reference]
    except (TickerFileError, ValueError, KeyError) as exc:
        parser.exit(1, f"Initialization configuration error: {exc}\n")

    print("Ticker source summary:")
    for report in loaded.reports:
        print(f"  {report.source.name}: {report.unique_count} unique, "
              f"{report.duplicates} duplicate, {report.ignored} ignored, {len(report.issues)} invalid")
    print("Combined unique symbols:", loaded.universe.size())
    print("Selected symbols for classification/market data:", len(selected))
    print("Source row issues:", loaded.issue_count)
    print("Reference lookup limit:", args.resolve_limit)
    print("Market ticker limit:", args.market_limit)
    print("Market offset:", args.market_offset)
    if not args.run:
        print("Preview only. No Redis writes or provider requests.")
        return
    if loaded.issue_count:
        parser.exit(1, "Review invalid source rows before initialization.\n")

    # Only the live path establishes a Redis connection or creates Yahoo provider.
    from ts.infrastructure.redis_connection import RedisConfig, RedisConnection
    from ts.reference.redis_ticker_repository import RedisTickerRepository
    from ts.market.redis_market_data_repository import RedisMarketDataRepository
    from ts.market.yahoo_finance_provider import YahooFinanceProvider

    config = RedisConfig(host=args.redis_host, port=args.redis_port, db=args.redis_db,
                         username=os.environ.get("TS_REDIS_USERNAME"),
                         password=os.environ.get("TS_REDIS_PASSWORD"))
    client = RedisConnection(config).connect()
    try:
        # Important: one provider instance shares the short-lived Yahoo response cache.
        provider = YahooFinanceProvider()
        initializer = TSInitializer(
            TickerUniverseService(RedisTickerRepository(client), provider),
            MarketDataService(provider, RedisMarketDataRepository(client)))
        result = initializer.initialize(
            loaded, source=args.source, reference_limit=args.resolve_limit,
            market_limit=args.market_limit, market_offset=args.market_offset,
            skip_reference_symbols=skipped)
        sync = result.sync
        print("New master identities:", len(sync.registered_symbols))
        print("Existing master identities:", len(sync.reused_symbols))
        print("Reference lookups attempted:", sync.reference_attempts)
        print("New classifications:", len(sync.symbols_with_status(ReferenceStatus.RESOLVED)))
        print("Still UNKNOWN (all sources):", len(sync.unknown_symbols()))
        print("Eligible selected tickers:", result.eligible_count)
        for outcome in sync.reference_outcomes:
            if outcome.status in (ReferenceStatus.PROVIDER_ERROR, ReferenceStatus.METADATA_CONFLICT):
                print(f"  {outcome.symbol}: {outcome.status.value}: {outcome.detail}")
        if result.market_batch is None:
            print("Market initialization:", result.market_deferred_reason)
        else:
            batch = result.market_batch
            for item in batch.results:
                print(f"  {item.market_data.ticker.symbol}: "
                      f"quote={item.quote_result.status.value}, "
                      f"fundamentals={item.fundamentals_result.status.value}")
                for component in (item.quote_result, item.fundamentals_result):
                    if component.detail:
                        print("    ", component.detail)
            print("Remaining eligible tickers after batch:", len(batch.remaining_tickers))
            if batch.stopped_on_provider_error:
                print("Provider error: stopped market batch; review failing ticker before retry.")
        if sync.symbols_with_status(ReferenceStatus.PROVIDER_ERROR) or (
            result.market_batch is not None and result.market_batch.stopped_on_provider_error
        ):
            parser.exit(1, "Initialization incomplete due to provider error. Completed writes retained.\n")
    except KeyboardInterrupt:
        parser.exit(130, "Initialization interrupted. Completed writes retained.\n")
    finally:
        client.close()
    return


if __name__ == "__main__":
    main()
