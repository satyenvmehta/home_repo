"""Explicit market refresh application; preview first, then bounded polling."""

import argparse
import math
import os
import time

from base_lib.common import std as S
from ts.market.market_refresh_scheduler import (
    MarketRefreshSchedule, MarketRefreshScheduler, is_us_market_open,
)
from ts.market.market_data_service import MarketDataService, utc_now
from ts.reference.ticker_file_loader import TickerFileLoader, TickerFileError


def main(argv: S.Optional[list[str]] = None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--source", help="Restrict refresh to one active source")
    parser.add_argument("--run", action="store_true", help="Opt in to Redis writes and provider requests")
    parser.add_argument("--redis-host")
    parser.add_argument("--redis-port", type=int)
    parser.add_argument("--redis-db", type=int, default=0)
    parser.add_argument("--cycles", type=int, default=1)
    parser.add_argument("--poll-seconds", type=float, default=60)
    parser.add_argument("--quote-batch", type=int, default=5)
    parser.add_argument("--fundamentals-batch", type=int, default=5)
    parser.add_argument("--quotes-anytime", action="store_true",
                        help="Explicitly permit closed-market quote retrieval")
    args = parser.parse_args(argv)

    if args.cycles <= 0 or not math.isfinite(args.poll_seconds) or args.poll_seconds <= 0:
        parser.error("cycles and poll-seconds must be positive and finite")
    if args.run and (args.redis_host is None or args.redis_port is None):
        parser.error("--run requires explicit --redis-host and --redis-port")
    if not args.run and (args.redis_host is not None or args.redis_port is not None or args.redis_db):
        parser.error("Redis options require --run")

    loader = TickerFileLoader()
    priority = ["my_symbols", "ticker_file"]
    try:
        schedule = MarketRefreshSchedule(
            quote_batch_size=args.quote_batch, fundamentals_batch_size=args.fundamentals_batch,
            quotes_only_when_open=not args.quotes_anytime,
        )
        loaded = loader.load(loader.default_sources(args.data_dir))
        selected = set(loaded.universe.symbols(args.source))
        ordered = loaded.universe.prioritized_symbols(priority)
    except (TickerFileError, ValueError, KeyError) as exc:
        parser.exit(1, f"Market refresh configuration error: {exc}\n")

    print("Selected active symbols:", len(selected))
    print("Source row issues:", loaded.issue_count)
    if not args.run:
        print("Preview only. No Redis writes or provider requests.")
        return
    if loaded.issue_count:
        parser.exit(1, "Review and correct invalid rows before market refresh.\n")
    if schedule.quotes_only_when_open:
        try:
            # Validate calendar support before any Redis writes.
            is_us_market_open(utc_now())
        except RuntimeError as exc:
            parser.exit(1, f"{exc}\n")

    # Live connections and provider creation only after explicit opt-in.
    from ts.infrastructure.redis_connection import RedisConfig, RedisConnection
    from ts.market.redis_market_data_repository import RedisMarketDataRepository
    from ts.market.yahoo_finance_provider import YahooFinanceProvider
    from ts.reference.redis_ticker_repository import RedisTickerRepository
    from ts.reference.ticker_universe import TickerUniverse
    from ts.reference.ticker_universe_service import TickerUniverseService

    config = RedisConfig(host=args.redis_host, port=args.redis_port, db=args.redis_db,
                         username=os.environ.get("TS_REDIS_USERNAME"),
                         password=os.environ.get("TS_REDIS_PASSWORD"))
    client = RedisConnection(config).connect()
    try:
        # Sync selected identities with no additional reference lookups.
        universe = TickerUniverse({"selected": [symbol for symbol in ordered if symbol in selected]})
        sync = TickerUniverseService(RedisTickerRepository(client)).sync_security_master(universe)
        service = MarketDataService(YahooFinanceProvider(), RedisMarketDataRepository(client))
        # Keep original source-priority order (universe internally sorts symbols).
        eligible_by_symbol = {ticker.symbol: ticker for ticker in sync.eligible_tickers(service.ticker_policy)}
        tickers = [eligible_by_symbol[symbol] for symbol in ordered if symbol in eligible_by_symbol]
        print("Eligible classified tickers:", len(tickers))
        print("Unclassified tickers:", len(sync.unknown_symbols()))
        scheduler = MarketRefreshScheduler(service, tickers, schedule)
        for index in range(args.cycles):
            cycle = scheduler.run_cycle()
            print(f"Cycle {index + 1}:")
            for name, component in (("Quotes", cycle.quotes), ("Fundamentals", cycle.fundamentals)):
                print(f"  {name}: {component.status.value}")
                if component.batch is not None:
                    for item in component.batch.results:
                        outcome = item.quote_result if name == "Quotes" else item.fundamentals_result
                        print(f"    {item.market_data.ticker.symbol}: {outcome.status.value}")
                        if outcome.detail:
                            print(f"      {outcome.detail}")
            if cycle.cooldown_until:
                print("  Provider cooldown until:", cycle.cooldown_until.isoformat())
            if index + 1 < args.cycles:
                time.sleep(args.poll_seconds)
    except KeyboardInterrupt:
        print("Refresh stopped by user.")
    finally:
        client.close()
    return


if __name__ == "__main__":
    main()
