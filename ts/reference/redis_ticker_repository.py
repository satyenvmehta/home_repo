"""Persistent security master, separate from changing market data.

Each symbol is one versioned JSON record at ts:ticker:<SYMBOL>.
The Redis client is injected: importing this module never opens a connection.
"""

import json
from base_lib.common import std as S
from base_lib.core.base_classes import BaseString
from ts.core.ticker import SecurityType, Ticker, normalize_symbol
from ts.core.ticker_registry import TickerRegistry


def utc_now() -> S.datetime:
    result = S.datetime.now(S.timezone.utc)
    return result


def _utc(value: S.datetime) -> S.datetime:
    if not isinstance(value, S.datetime) or value.utcoffset() is None:
        raise ValueError("Ticker timestamps must be timezone-aware datetimes")
    result = value.astimezone(S.timezone.utc)
    return result


class TickerStorageError(ValueError):
    """The stored record is malformed or does not match its key."""


class TickerConflictError(ValueError):
    """Existing metadata differs; explicit replacement is required."""


@S.dataclass(frozen=True)
class TickerRecord:
    """Persistent identity and audit metadata; never a market-price record."""

    ticker: Ticker
    created_at: S.datetime
    updated_at: S.datetime
    last_verified_at: S.Optional[S.datetime] = None
    source: S.Optional[str] = None

    def __post_init__(self):
        if not isinstance(self.ticker, Ticker):
            raise TypeError("ticker must be a Ticker")
        created = _utc(self.created_at)
        updated = _utc(self.updated_at)
        if updated < created:
            raise ValueError("updated_at cannot precede created_at")
        object.__setattr__(self, "created_at", created)
        object.__setattr__(self, "updated_at", updated)
        if self.last_verified_at is not None:
            verified = _utc(self.last_verified_at)
            object.__setattr__(self, "last_verified_at", verified)
        if self.source is not None:
            if not isinstance(self.source, str):
                raise TypeError("source must be text or None")
            object.__setattr__(self, "source", self.source.strip() or None)
        return

    def to_json(self) -> str:
        """Serialize one complete record (version 1) using UTC ISO timestamps."""
        data = {
            "schema_version": 1,
            "symbol": self.ticker.symbol,
            "security_type": self.ticker.security_type.value,
            "name": self.ticker.name,
            "exchange": self.ticker.exchange,
            "currency": self.ticker.currency,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "last_verified_at": (self.last_verified_at.isoformat()
                                 if self.last_verified_at is not None else None),
            "source": self.source,
        }
        result = json.dumps(data, ensure_ascii=False, sort_keys=True)
        return result

    @classmethod
    def from_json(cls, raw: str | bytes) -> "TickerRecord":
        """Strictly validate version and fields; do not silently repair bad data."""
        try:
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("Ticker record must be a JSON object")
            version = data.get("schema_version")
            if type(version) is not int or version != 1:
                raise ValueError("Unsupported ticker record schema")
            ticker = Ticker(data["symbol"], SecurityType(data["security_type"]),
                            data["name"], data["exchange"], data["currency"])
            if ticker.symbol != data["symbol"]:
                raise ValueError("Stored symbol is not canonical")
            verified = data["last_verified_at"]
            result = cls(ticker, S.datetime.fromisoformat(data["created_at"]),
                         S.datetime.fromisoformat(data["updated_at"]),
                         S.datetime.fromisoformat(verified) if verified is not None else None,
                         data["source"])
        except (ValueError, TypeError, KeyError, UnicodeError) as exc:
            raise TickerStorageError(f"Invalid ticker record: {exc}") from exc
        return result


@S.dataclass
class RedisTickerRepository:
    """Store durable-design, non-expiring ticker records via an injected client.

    Use a dedicated TS Redis instance with persistence/backups configured
    separately. No deletes, cache flushes or expiry commands are provided.
    Creation is atomic (SET NX). Explicit replacements use SET XX and
    assume a single metadata writer; they are not compare-and-swap updates.
    """

    client: S.Any
    clock: S.Callable[[], S.datetime] = utc_now
    KEY_PREFIX: S.ClassVar[str] = "ts:ticker:"

    def key_for(self, symbol: str | BaseString | Ticker) -> str:
        canonical = symbol.symbol if isinstance(symbol, Ticker) else normalize_symbol(symbol)
        result = self.KEY_PREFIX + canonical
        return result

    def get_record(self, symbol: str | BaseString | Ticker) -> S.Optional[TickerRecord]:
        key = self.key_for(symbol)
        raw = self.client.get(key)
        if raw is None:
            return None
        record = TickerRecord.from_json(raw)
        if key != self.key_for(record.ticker):
            raise TickerStorageError(f"Stored ticker does not match key {key}")
        return record

    def get(self, symbol: str | BaseString | Ticker) -> S.Optional[Ticker]:
        record = self.get_record(symbol)
        result = record.ticker if record is not None else None
        return result

    def save(self, ticker: Ticker, *, replace: bool = False,
             verified_at: S.Optional[S.datetime] = None,
             source: S.Optional[str] = None) -> TickerRecord:
        """Create a record or explicitly replace metadata.

        A repeated identical save is idempotent and preserves timestamps.
        Updating verification/source or different metadata requires
        replace=True. A successful save removes any pre-existing TTL.
        """
        if not isinstance(ticker, Ticker):
            raise TypeError("save requires a Ticker")
        if verified_at is not None:
            verified_at = _utc(verified_at)
        if source is not None:
            if not isinstance(source, str) or not source.strip():
                raise ValueError("source must be non-empty text")
            source = source.strip()

        key = self.key_for(ticker)
        # A competing creator cannot be overwritten by the initial SET.
        current = self.get_record(ticker)
        if current is None:
            now = _utc(self.clock())
            new_record = TickerRecord(ticker, now, now, verified_at, source)
            created = self.client.set(key, new_record.to_json(), nx=True)
            if created:
                return new_record
            current = self.get_record(ticker)
            if current is None:
                raise TickerStorageError(f"Ticker changed while being created: {key}")

        same_metadata = current.ticker.metadata() == ticker.metadata()
        same_verification = verified_at is None or verified_at == current.last_verified_at
        same_source = source is None or source == current.source
        if same_metadata and same_verification and same_source:
            # SET creates a non-expiring key. Repair an accidental TTL on
            # an existing identical record without rewriting metadata.
            self.client.persist(key)
            return current

        if not replace:
            raise TickerConflictError(f"Different metadata registered for {ticker.symbol}; use replace=True")
        if (verified_at is not None and current.last_verified_at is not None
                and verified_at < current.last_verified_at):
            raise TickerConflictError("Cannot replace newer verified metadata with older verification")

        now = _utc(self.clock())
        record = TickerRecord(
            ticker=ticker,
            created_at=current.created_at,
            updated_at=max(now, current.updated_at),
            # Changing metadata without a new verification must not
            # imply the new values were previously verified.
            last_verified_at=(verified_at if verified_at is not None else
                              current.last_verified_at if same_metadata and same_source else None),
            source=(source if source is not None else
                    current.source if same_metadata else None),
        )
        # Redis SET without KEEPTTL removes expiry. XX refuses to recreate
        # a record that disappeared between read and explicit replacement.
        replaced = self.client.set(key, record.to_json(), xx=True)
        if not replaced:
            raise TickerStorageError(f"Ticker disappeared during replacement: {key}")
        return record

    def get_or_create(self, symbol: str | BaseString) -> Ticker:
        """Atomically register an UNKNOWN identity without erasing known metadata."""
        canonical = normalize_symbol(symbol)
        current = self.get(canonical)
        if current is not None:
            return current
        try:
            record = self.save(Ticker(canonical))
            result = record.ticker
        except TickerConflictError:
            # Another creator may already have classified this symbol.
            result = self.get(canonical)
            if result is None:
                raise
        return result

    def symbols(self) -> list[str]:
        """Scan only our security master namespace; tolerate duplicate scan keys."""
        keys = self.client.scan_iter(match=self.KEY_PREFIX + "*")
        values = set()
        for key in keys:
            text = key.decode("utf-8") if isinstance(key, bytes) else key
            if not isinstance(text, str) or not text.startswith(self.KEY_PREFIX):
                raise TickerStorageError("Invalid ticker key returned by scan")
            symbol = text[len(self.KEY_PREFIX):]
            if self.key_for(symbol) != text:
                raise TickerStorageError(f"Noncanonical ticker key: {text}")
            values.add(symbol)
        result = sorted(values)
        return result

    def load_registry(self) -> TickerRegistry:
        """Load the persisted security master into a fresh in-memory registry."""
        registry = TickerRegistry()
        for symbol in self.symbols():
            ticker = self.get(symbol)
            if ticker is not None:  # A concurrent deletion may follow SCAN.
                registry.register(ticker)
        return registry


def main():
    """Offline demonstration: no Redis server, external requests or writes."""
    from fnmatch import fnmatchcase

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
            return False  # Demo keys never expire.

        def scan_iter(self, match):
            for key in self.values:
                if fnmatchcase(key, match):
                    yield key

    fake_redis = DemoRedis()
    repository = RedisTickerRepository(fake_redis)
    ticker = repository.get_or_create(" aapl ")
    saved = repository.save(Ticker("AAPL", SecurityType.STOCK),
                            replace=True, verified_at=utc_now(), source="demo")
    registry = repository.load_registry()
    print("Initial type:", ticker.security_type.value)
    print("Stored key:", repository.key_for(saved.ticker))
    print("Loaded symbols:", registry.symbols())
    print("Stored type:", registry.get("AAPL").security_type.value)
    assert registry.get("AAPL").is_stock()
    return


if __name__ == "__main__":
    main()
