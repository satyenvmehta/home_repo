"""Synchronize active universe membership with the permanent Security Master."""

import argparse
from collections.abc import Iterable

from base_lib.common import std as S
from ts.core.ticker import SecurityType, Ticker, normalize_symbol
from ts.core.ticker_policy import TickerPolicy
from ts.core.ticker_registry import TickerRegistry
from ts.market.market_data_provider import MarketDataProviderError
from ts.reference.redis_ticker_repository import RedisTickerRepository, TickerStorageError
from ts.reference.ticker_reference_provider import TickerReference, TickerReferenceProvider
from ts.reference.ticker_universe import TickerUniverse


class ReferenceStatus(S.Enum):
    KNOWN = "known"
    RESOLVED = "resolved"
    DEFERRED = "deferred"
    NO_DATA = "no_data"
    PROVIDER_ERROR = "provider_error"
    METADATA_CONFLICT = "metadata_conflict"


@S.dataclass(frozen=True)
class ReferenceOutcome:
    symbol: str
    status: ReferenceStatus
    detail: S.Optional[str] = None


@S.dataclass(frozen=True)
class TickerSyncResult:
    """Only active tickers appear in this registry, not the entire master."""

    universe: TickerUniverse
    registry: TickerRegistry
    registered_symbols: tuple[str, ...]
    reused_symbols: tuple[str, ...]
    reference_outcomes: tuple[ReferenceOutcome, ...]
    reference_attempts: int

    def symbols_with_status(self, status: ReferenceStatus) -> list[str]:
        result = sorted(item.symbol for item in self.reference_outcomes if item.status is status)
        return result

    def unknown_symbols(self) -> list[str]:
        result = [ticker.symbol for ticker in self.registry.list_tickers()
                  if ticker.security_type is SecurityType.UNKNOWN]
        return result

    def eligible_tickers(self, policy: S.Optional[TickerPolicy] = None,
                         *, source: S.Optional[str] = None,
                         priority_sources: Iterable[str] = ()) -> list[Ticker]:
        """Select active master tickers, optionally visiting priority sources first."""
        policy = policy if policy is not None else TickerPolicy()
        selected = set(self.universe.symbols(source))
        ordered = self.universe.prioritized_symbols(priority_sources)
        result = []
        for symbol in ordered:
            if symbol not in selected:
                continue
            ticker = self.registry.get(symbol)
            if ticker is not None and policy.can_fetch_market_data(ticker):
                result.append(ticker)
        return result


@S.dataclass
class TickerUniverseService:
    """Register all active symbols; opt in to bounded reference lookups.

    Assumes one master metadata writer, like RedisTickerRepository.
    Existing classified tickers are reused without provider requests.
    Exclusions/market eligibility never remove a symbol from the master.
    """

    master: RedisTickerRepository
    reference_provider: S.Optional[TickerReferenceProvider] = None

    def sync_security_master(self, universe: TickerUniverse, *,
                             reference_limit: int = 0,
                             priority_sources: Iterable[str] = (),
                             skip_reference_symbols: Iterable[str] = ()) -> TickerSyncResult:
        if not isinstance(universe, TickerUniverse):
            raise TypeError("universe must be a TickerUniverse")
        if type(reference_limit) is not int or reference_limit < 0:
            raise ValueError("reference_limit must be a non-negative integer")
        if reference_limit > 0 and self.reference_provider is None:
            raise ValueError("A reference provider is required for reference lookups")
        ordered = universe.prioritized_symbols(priority_sources)
        if isinstance(skip_reference_symbols, str):
            raise TypeError("skip_reference_symbols must be a collection")
        skipped = {normalize_symbol(symbol) for symbol in skip_reference_symbols}

        # Pass 1: persist all identities, even when a provider is unavailable.
        # There is no delete, expiration or scan of unrelated master records.
        registry = TickerRegistry()
        registered, reused = [], []
        for symbol in universe.symbols():
            ticker = self.master.get(symbol)
            if ticker is None:
                ticker = self.master.get_or_create(symbol)
                registered.append(symbol)
            else:
                reused.append(symbol)
            if not isinstance(ticker, Ticker) or ticker.symbol != symbol:
                raise TickerStorageError(f"Master returned incorrect ticker for {symbol}")
            registry.register(ticker)

        # Pass 2: optionally resolve UNKNOWN only. Stop further network
        # lookups on the first expected provider failure (e.g. rate limit).
        attempts = 0
        stopped = False
        outcomes = []
        for symbol in ordered:
            ticker = registry.get(symbol)
            if ticker.security_type is not SecurityType.UNKNOWN:
                outcome = ReferenceOutcome(symbol, ReferenceStatus.KNOWN)
            elif symbol in skipped:
                outcome = ReferenceOutcome(symbol, ReferenceStatus.DEFERRED, "Reference lookup explicitly skipped")
            elif stopped or attempts >= reference_limit:
                detail = "Provider stopped" if stopped else "Reference lookup limit reached (or disabled)"
                outcome = ReferenceOutcome(symbol, ReferenceStatus.DEFERRED, detail)
            else:
                attempts += 1
                try:
                    reference = self.reference_provider.fetch_reference(ticker)
                except MarketDataProviderError as exc:
                    outcome = ReferenceOutcome(symbol, ReferenceStatus.PROVIDER_ERROR, str(exc))
                    stopped = True
                else:
                    outcome = self._apply_reference(ticker, reference, registry)
            outcomes.append(outcome)

        result = TickerSyncResult(universe, registry, tuple(registered), tuple(reused),
                                  tuple(outcomes), attempts)
        return result

    def _apply_reference(self, ticker: Ticker, reference: S.Optional[TickerReference],
                         registry: TickerRegistry) -> ReferenceOutcome:
        symbol = ticker.symbol
        if reference is None:
            return ReferenceOutcome(symbol, ReferenceStatus.NO_DATA,
                                    "Provider did not confirm classification")
        if not isinstance(reference, TickerReference) or reference.ticker.symbol != symbol:
            raise ValueError("Reference provider returned mismatched ticker")

        # Recheck after the provider request. Do not overwrite a ticker
        # that is already classified. This is not a concurrent CAS update.
        current = self.master.get(symbol)
        if current is None:
            raise TickerStorageError(f"Master ticker disappeared: {symbol}")
        if not isinstance(current, Ticker) or current.symbol != symbol:
            raise TickerStorageError(f"Master returned incorrect ticker for {symbol}")
        if current.security_type is not SecurityType.UNKNOWN:
            registry.register(current, replace=True)
            return ReferenceOutcome(symbol, ReferenceStatus.KNOWN,
                                    "Master was already classified")

        candidate = reference.ticker
        # Preserve curated data. Conflicting populated fields need manual
        # review rather than silently accepting provider metadata.
        values = {}
        conflicts = []
        for field_name in ("name", "exchange", "currency"):
            old = getattr(current, field_name)
            new = getattr(candidate, field_name)
            if old is not None and new is not None and old != new:
                conflicts.append(field_name)
            values[field_name] = old if old is not None else new
        if conflicts:
            registry.register(current, replace=True)
            detail = "Review conflicting metadata: " + ", ".join(conflicts)
            return ReferenceOutcome(symbol, ReferenceStatus.METADATA_CONFLICT, detail)

        # Reference verified_at describes the provider classification and
        # supplied fields, not proof that every retained curated field was verified.
        resolved = Ticker(symbol, candidate.security_type, **values)
        record = self.master.save(resolved, replace=True, source=reference.source,
                                  verified_at=reference.verified_at)
        registry.register(record.ticker, replace=True)
        result = ReferenceOutcome(symbol, ReferenceStatus.RESOLVED)
        return result


def _print_summary(result: TickerSyncResult):
    print("Active tickers:", result.registry.size())
    print("New master identities:", len(result.registered_symbols))
    print("Existing master identities:", len(result.reused_symbols))
    print("Reference lookups attempted:", result.reference_attempts)
    print("New classifications:", len(result.symbols_with_status(ReferenceStatus.RESOLVED)))
    print("Still UNKNOWN:", len(result.unknown_symbols()))
    print("Eligible for market data (default policy):", len(result.eligible_tickers()))
    for item in result.reference_outcomes:
        if item.status in (ReferenceStatus.NO_DATA, ReferenceStatus.PROVIDER_ERROR,
                           ReferenceStatus.METADATA_CONFLICT):
            print(f"  {item.symbol}: {item.status.value}: {item.detail}")
    return


def _offline_demo():
    """Exercise the real master repository with a local in-memory client."""
    class DemoRedis:
        def __init__(self):
            self.values = {}
            return

        def get(self, key):
            result = self.values.get(key)
            return result

        def set(self, key, value, nx=False, xx=False):
            if (nx and key in self.values) or (xx and key not in self.values):
                return None
            self.values[key] = value
            return True

        def persist(self, key):
            return False

    master = RedisTickerRepository(DemoRedis())
    master.save(Ticker("TS-OLD", SecurityType.STOCK))
    master.save(Ticker("TS-DEMO", SecurityType.STOCK))
    universe = TickerUniverse({"sp500": ["TS-DEMO", "TS-NEW"],
                               "my_symbols": ["TS-DEMO"]})
    service = TickerUniverseService(master)
    result = service.sync_security_master(universe)
    print("OFFLINE synthetic demonstration")
    _print_summary(result)
    print("TS-OLD retained in master:", master.get("TS-OLD") is not None)
    return


def main(argv: S.Optional[list[str]] = None):
    """Preview the configured source files; opt in explicitly to Redis writes."""
    from ts.reference.ticker_file_loader import TickerFileLoader, TickerFileError

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", help="Directory containing the four existing ticker files")
    parser.add_argument("--sync", action="store_true", help="Explicitly register active identities in Redis")
    parser.add_argument("--redis-host")
    parser.add_argument("--redis-port", type=int)
    parser.add_argument("--redis-db", type=int, default=0)
    parser.add_argument("--resolve-limit", type=int, default=0,
                        help="Maximum UNKNOWN tickers to look up at Yahoo (default: 0)")
    parser.add_argument("--allow-invalid-rows", action="store_true",
                        help="Proceed with valid symbols only after reviewing reported issues")
    parser.add_argument("--priority-source", action="append",
                        help="Source name to prioritize (repeatable)")
    parser.add_argument("--skip-reference", action="append",
                        help="Skip classification for an UNKNOWN symbol (repeatable)")
    parser.add_argument("--market-limit", type=int, default=0,
                        help="Opt in to refreshing quotes for at most N eligible tickers")
    parser.add_argument("--market-source", help="Restrict quote refresh to one source")
    parser.add_argument("--market-offset", type=int, default=0,
                        help="Skip N eligible tickers in the current priority order")
    args = parser.parse_args(argv)
    if args.data_dir is None:
        if (args.sync or args.redis_host is not None or args.redis_port is not None
                or args.redis_db != 0 or args.resolve_limit != 0
                or args.allow_invalid_rows or args.priority_source or args.skip_reference
                or args.market_limit or args.market_source is not None or args.market_offset):
            parser.error("--data-dir is required for these options")
        _offline_demo()
        return

    if args.resolve_limit < 0:
        parser.error("--resolve-limit must be non-negative")
    if args.market_limit < 0 or args.market_offset < 0:
        parser.error("Market limit and offset must be non-negative")
    if (args.market_source is not None or args.market_offset) and not args.market_limit:
        parser.error("Market source/offset require a positive --market-limit")
    if args.market_limit and not args.sync:
        parser.error("--market-limit requires --sync")
    if args.sync and (args.redis_host is None or args.redis_port is None):
        parser.error("--sync requires an explicit --redis-host and --redis-port")
    if not args.sync and (args.redis_host is not None or args.redis_port is not None
                          or args.redis_db != 0 or args.resolve_limit != 0 or args.skip_reference):
        parser.error("Redis/lookup options require --sync")

    loader = TickerFileLoader()
    try:
        loaded = loader.load(loader.default_sources(args.data_dir))
        priority = args.priority_source or ["my_symbols", "ticker_file"]
        # Validate source priority before opening Redis.
        loaded.universe.prioritized_symbols(priority)
        skipped = [normalize_symbol(symbol) for symbol in (args.skip_reference or [])]
        if args.market_source is not None:
            loaded.universe.symbols(args.market_source)
    except (TickerFileError, ValueError, KeyError) as exc:
        parser.exit(1, f"Ticker import error: {exc}\n")

    print("Ticker source summary:")
    for report in loaded.reports:
        print(f"  {report.source.name}: {report.unique_count} unique, "
              f"{report.duplicates} duplicate, {report.ignored} ignored, {len(report.issues)} invalid")
        for issue in report.issues:
            print(f"    row {issue.row_number}: {issue.reason}")
    print("Combined unique symbols:", loaded.universe.size())
    if not args.sync:
        print("Preview only. No Redis writes or Yahoo requests.")
        return
    if loaded.issue_count and not args.allow_invalid_rows:
        parser.exit(1, "Invalid rows found. Review them before synchronization.\n")

    # Production dependencies are lazy. No live I/O until explicit --sync.
    import os
    from ts.infrastructure.redis_connection import RedisConfig, RedisConnection
    from ts.market.yahoo_finance_provider import YahooFinanceProvider

    config = RedisConfig(host=args.redis_host, port=args.redis_port, db=args.redis_db,
                         username=os.environ.get("TS_REDIS_USERNAME"),
                         password=os.environ.get("TS_REDIS_PASSWORD"))
    connection = RedisConnection(config)
    client = connection.connect()
    try:
        master = RedisTickerRepository(client)
        provider = YahooFinanceProvider() if args.resolve_limit > 0 or args.market_limit > 0 else None
        service = TickerUniverseService(master, provider)
        result = service.sync_security_master(loaded.universe, reference_limit=args.resolve_limit,
                                              priority_sources=priority, skip_reference_symbols=skipped)
        _print_summary(result)
        if args.market_limit and result.symbols_with_status(ReferenceStatus.PROVIDER_ERROR):
            print("Market refresh deferred: reference provider failed; retry later.")
        elif args.market_limit:
            # Use the same provider instance (including its cooldown) and Redis
            # client. The existing market cache owns all quote persistence.
            from ts.market.market_data_service import MarketDataService
            from ts.market.redis_market_data_repository import RedisMarketDataRepository

            market = MarketDataService(provider, RedisMarketDataRepository(client))
            eligible = result.eligible_tickers(
                market.ticker_policy, source=args.market_source, priority_sources=priority,
            )
            batch = market.get_many(eligible[args.market_offset:], limit=args.market_limit)
            print("Eligible market tickers:", len(eligible))
            for item in batch.results:
                print(f"  {item.market_data.ticker.symbol}: {item.quote_result.status.value}"
                      + (f": {item.quote_result.detail}" if item.quote_result.detail else ""))
            print("Market tickers attempted:", len(batch.results))
            print("Market tickers remaining:", len(batch.remaining_tickers))
            if batch.stopped_on_provider_error:
                offset = args.market_offset + len(batch.results) - 1
                print("Market refresh stopped on provider error; no automatic retry.")
                print("Retry failed ticker offset after recovery (if order is unchanged):", offset)
            elif batch.remaining_tickers:
                offset = args.market_offset + len(batch.results)
                print("Next market offset (if eligible order is unchanged):", offset)
    finally:
        client.close()
    return


if __name__ == "__main__":
    main()
