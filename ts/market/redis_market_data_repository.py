"""Redis hashes for independently expiring quote and fundamentals snapshots."""

from base_lib.common import std as S
from ts.core.ticker import Ticker, normalize_symbol
from ts.market.market_data import FundamentalsData, MarketData, QuoteData


class MarketDataStorageError(ValueError):
    """Invalid cached snapshot or key/record mismatch."""


class MarketDataConflictError(ValueError):
    """An older or conflicting snapshot should not replace a newer one."""


def _to_hash(snapshot: QuoteData | FundamentalsData) -> dict[str, str]:
    """Store every field, including missing fields, to avoid stale carryover."""
    result = {"schema_version": "1"}
    for item in S.fields(snapshot):
        value = getattr(snapshot, item.name)
        if isinstance(value, S.datetime):
            value = value.isoformat()
        result[item.name] = "" if value is None else str(value)
    return result


def _from_hash(raw: dict, model: type[QuoteData] | type[FundamentalsData]):
    """Decode our own schema, not a legacy/provider hash."""
    try:
        values = {}
        for key, value in raw.items():
            key = key.decode("utf-8") if isinstance(key, bytes) else key
            value = value.decode("utf-8") if isinstance(value, bytes) else value
            if not isinstance(key, str) or not isinstance(value, str) or key in values:
                raise ValueError("Invalid hash field")
            values[key] = value
        if values.pop("schema_version", None) != "1":
            raise ValueError("Unsupported market data schema")
        if set(values) != {item.name for item in S.fields(model)}:
            raise ValueError("Unexpected or missing market hash fields")
        for name in model.FLOAT_FIELDS:
            values[name] = float(values[name]) if values[name] != "" else None
        for name in model.INT_FIELDS:
            values[name] = int(values[name]) if values[name] != "" else None
        for name in model.TEXT_FIELDS:
            values[name] = values[name] if values[name] != "" else None
        values["fetched_at"] = S.datetime.fromisoformat(values["fetched_at"])
        values["as_of"] = S.datetime.fromisoformat(values["as_of"]) if values["as_of"] else None
        result = model(**values)
    except (ValueError, TypeError, KeyError, UnicodeError, OverflowError) as exc:
        raise MarketDataStorageError(f"Invalid market data hash: {exc}") from exc
    return result


@S.dataclass(frozen=True)
class RedisMarketDataRepository:
    """Latest snapshots only; refresh/retention are independent per component.

    Uses an injected Redis client. Single writer per symbol/component is
    assumed: the read/check/write sequence is not a CAS operation.
    HSET + EXPIRE are grouped in a Redis transaction per component.
    """

    client: S.Any
    quote_ttl_seconds: int = 3 * 24 * 60 * 60
    fundamentals_ttl_seconds: int = 14 * 24 * 60 * 60
    QUOTE_PREFIX: S.ClassVar[str] = "ts:market:quote:"
    FUNDAMENTALS_PREFIX: S.ClassVar[str] = "ts:market:fundamentals:"

    def __post_init__(self):
        for ttl in (self.quote_ttl_seconds, self.fundamentals_ttl_seconds):
            if type(ttl) is not int or ttl <= 0:
                raise ValueError("Market cache TTL must be a positive integer number of seconds")
        return

    def quote_key(self, symbol: str | Ticker) -> str:
        canonical = symbol.symbol if isinstance(symbol, Ticker) else normalize_symbol(symbol)
        result = self.QUOTE_PREFIX + canonical
        return result

    def fundamentals_key(self, symbol: str | Ticker) -> str:
        canonical = symbol.symbol if isinstance(symbol, Ticker) else normalize_symbol(symbol)
        result = self.FUNDAMENTALS_PREFIX + canonical
        return result

    def _read(self, key: str, symbol: str, model: type[QuoteData] | type[FundamentalsData]):
        raw = self.client.hgetall(key)
        if not raw:
            return None
        snapshot = _from_hash(raw, model)
        # Enforce canonical stored identity, not just normalization on load.
        raw_symbol = raw.get("symbol", raw.get(b"symbol"))
        if isinstance(raw_symbol, bytes):
            raw_symbol = raw_symbol.decode("utf-8")
        if raw_symbol != symbol or snapshot.symbol != symbol:
            raise MarketDataStorageError(f"Stored symbol does not match key {key}")
        return snapshot

    def get_quote(self, symbol: str | Ticker) -> S.Optional[QuoteData]:
        canonical = symbol.symbol if isinstance(symbol, Ticker) else normalize_symbol(symbol)
        result = self._read(self.quote_key(canonical), canonical, QuoteData)
        return result

    def get_fundamentals(self, symbol: str | Ticker) -> S.Optional[FundamentalsData]:
        canonical = symbol.symbol if isinstance(symbol, Ticker) else normalize_symbol(symbol)
        result = self._read(self.fundamentals_key(canonical), canonical, FundamentalsData)
        return result

    def _save(self, key: str, snapshot: QuoteData | FundamentalsData, ttl: int):
        current = self._read(key, snapshot.symbol, type(snapshot))
        if current is not None:
            if snapshot.fetched_at < current.fetched_at:
                raise MarketDataConflictError(f"Older snapshot for {key}")
            if snapshot.fetched_at == current.fetched_at:
                if snapshot != current:
                    raise MarketDataConflictError(f"Conflicting snapshot timestamp for {key}")
                # Identical retry does not extend a cached snapshot's lifetime.
                return current
        mapping = _to_hash(snapshot)
        with self.client.pipeline(transaction=True) as pipe:
            pipe.hset(key, mapping=mapping)
            pipe.expire(key, ttl)
            responses = pipe.execute()
        if len(responses) != 2 or not responses[1]:
            raise MarketDataStorageError(f"Market cache expiration failed for {key}")
        return snapshot

    def save_quote(self, quote: QuoteData) -> QuoteData:
        if not isinstance(quote, QuoteData):
            raise TypeError("save_quote requires QuoteData")
        key = self.quote_key(quote.symbol)
        result = self._save(key, quote, self.quote_ttl_seconds)
        return result

    def save_fundamentals(self, fundamentals: FundamentalsData) -> FundamentalsData:
        if not isinstance(fundamentals, FundamentalsData):
            raise TypeError("save_fundamentals requires FundamentalsData")
        key = self.fundamentals_key(fundamentals.symbol)
        result = self._save(key, fundamentals, self.fundamentals_ttl_seconds)
        return result

    def get(self, ticker: Ticker) -> MarketData:
        """Use the master Ticker supplied by the caller; no duplicate metadata."""
        if not isinstance(ticker, Ticker):
            raise TypeError("get requires a master Ticker")
        quote = self.get_quote(ticker)
        fundamentals = self.get_fundamentals(ticker)
        result = MarketData(ticker, quote, fundamentals)
        return result


def main():
    """Offline hash codec/key demo; no Redis socket, no writes."""
    now = S.datetime(2026, 1, 1, tzinfo=S.timezone.utc)
    quote = QuoteData("DEMO", "synthetic", now, price=90, previous_close=100)
    repository = RedisMarketDataRepository(client=None)
    key = repository.quote_key(quote.symbol)
    mapping = _to_hash(quote)
    loaded = _from_hash(mapping, QuoteData)
    print("Synthetic Redis hash key:", key)
    print("Stored price string:", mapping["price"])
    print("Restored price:", loaded.price)
    print("Quote TTL seconds:", repository.quote_ttl_seconds)
    assert loaded == quote
    return


if __name__ == "__main__":
    main()
