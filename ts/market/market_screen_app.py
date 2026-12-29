"""Preview or read cached snapshots and screen them without market-provider I/O."""

import argparse
import os
from collections import Counter

from base_lib.common import std as S
from ts.core.ticker import SecurityType
from ts.core.ticker_policy import TickerPolicy
from ts.market.market_data_reader import MarketDataReader, MarketReadPolicy
from ts.market.market_data_screener import MarketDataScreener, MarketMetric, ScreenRule, metric_value
from ts.reference.ticker_file_loader import TickerFileLoader, TickerFileError


def _number(text: str) -> int | float:
    """Preserve exact integer bounds for volume and market cap."""
    try:
        result = int(text)
    except ValueError:
        result = float(text)
    return result


def main(argv: S.Optional[list[str]] = None):
    parser = argparse.ArgumentParser(description=__doc__)
    metrics = [metric.value for metric in MarketMetric]
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--source", help="Screen only one active source")
    parser.add_argument("--read-cache", action="store_true", help="Explicitly read existing Redis data")
    parser.add_argument("--redis-host")
    parser.add_argument("--redis-port", type=int)
    parser.add_argument("--redis-db", type=int, default=0)
    parser.add_argument("--metric", choices=metrics)
    parser.add_argument("--minimum", type=_number)
    parser.add_argument("--maximum", type=_number)
    parser.add_argument("--sort-by", choices=metrics)
    parser.add_argument("--descending", action="store_true")
    parser.add_argument("--quote-max-age-minutes", type=int, default=5)
    parser.add_argument("--quote-observation-max-age-minutes", type=int)
    parser.add_argument("--include-etfs", action="store_true")
    parser.add_argument("--limit", type=int, default=20, help="Maximum matching rows to display")
    args = parser.parse_args(argv)

    if args.limit <= 0:
        parser.error("--limit must be positive")
    if args.read_cache and (args.redis_host is None or args.redis_port is None):
        parser.error("--read-cache requires explicit --redis-host and --redis-port")
    if not args.read_cache and (args.redis_host is not None or args.redis_port is not None or args.redis_db):
        parser.error("Redis options require --read-cache")
    if (args.minimum is not None or args.maximum is not None) and args.metric is None:
        parser.error("--minimum/--maximum require --metric")
    if args.metric is not None and args.minimum is None and args.maximum is None:
        parser.error("--metric requires at least one bound")

    try:
        observation_age = None
        if args.quote_observation_max_age_minutes is not None:
            observation_age = S.timedelta(minutes=args.quote_observation_max_age_minutes)
        policy = MarketReadPolicy(
            quote_max_age=S.timedelta(minutes=args.quote_max_age_minutes),
            quote_observation_max_age=observation_age,
        )
        rules = []
        if args.metric:
            rules.append(ScreenRule(MarketMetric(args.metric), args.minimum, args.maximum))
        sort_by = MarketMetric(args.sort_by) if args.sort_by else None
        loader = TickerFileLoader()
        loaded = loader.load(loader.default_sources(args.data_dir))
        symbols = loaded.universe.symbols(args.source)
    except (TickerFileError, ValueError, KeyError, OverflowError) as exc:
        parser.exit(1, f"Market screen configuration error: {exc}\n")

    print("Selected active symbols:", len(symbols))
    print("Source row issues:", loaded.issue_count)
    if not args.read_cache:
        print("Preview only. No Redis connection or Yahoo requests.")
        return
    if loaded.issue_count:
        parser.exit(1, "Review and correct invalid rows before screening.\n")

    # Read only: do not call sync_security_master or get_or_create.
    from ts.infrastructure.redis_connection import RedisConfig, RedisConnection
    from ts.market.redis_market_data_repository import RedisMarketDataRepository
    from ts.reference.redis_ticker_repository import RedisTickerRepository

    config = RedisConfig(host=args.redis_host, port=args.redis_port, db=args.redis_db,
                         username=os.environ.get("TS_REDIS_USERNAME"),
                         password=os.environ.get("TS_REDIS_PASSWORD"))
    client = RedisConnection(config).connect()
    try:
        master = RedisTickerRepository(client)
        tickers = []
        missing = []
        for symbol in symbols:
            ticker = master.get(symbol)
            if ticker is None:
                missing.append(symbol)
            else:
                tickers.append(ticker)
        print("Missing from Security Master:", len(missing))
        if missing:
            print("  Missing:", ", ".join(missing))

        reader = MarketDataReader(RedisMarketDataRepository(client), policy)
        readings = reader.get_many(tickers)
        types = {SecurityType.STOCK, SecurityType.ETF} if args.include_etfs else {SecurityType.STOCK}
        screener = MarketDataScreener(TickerPolicy(screener_types=frozenset(types)))
        result = screener.screen(readings, rules, sort_by=sort_by, descending=args.descending)
        print("Quote cache:", dict(Counter(item.quote_status.value for item in readings)))
        print("Fundamentals cache:", dict(Counter(item.fundamentals_status.value for item in readings)))
        print("Screen outcomes:", dict(Counter(item.status.value for item in result.decisions)))
        print("Matching tickers:", len(result.matches))
        columns = tuple(dict.fromkeys(metric for metric in (MarketMetric.PRICE, sort_by,
                                                            *(rule.metric for rule in rules))
                                      if metric is not None))
        print("Symbol", *(metric.value for metric in columns), sep="\t")
        for data in result.matches[:args.limit]:
            values = [metric_value(data, metric) for metric in columns]
            print(data.symbol, *("N/A" if value is None else value for value in values), sep="\t")
        if len(result.matches) > args.limit:
            print(f"Displayed {args.limit} of {len(result.matches)} matches")
    finally:
        client.close()
    return


if __name__ == "__main__":
    main()
