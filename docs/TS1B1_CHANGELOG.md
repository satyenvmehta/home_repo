# TS 1B.1 - Persistent Security Master

## Purpose

Add a Redis-backed ticker master without changing the in-memory
TickerRegistry, the existing TP application, or any existing Redis data.
Requires TS 1A with demos.

## New files

- ts/reference/__init__.py
- ts/reference/redis_ticker_repository.py
- tests/test_ts_redis_ticker_1b1.py
- TS1B1_CHANGELOG.md (copy to docs/)

The repository contains TickerRecord and RedisTickerRepository, plus
storage and conflict exceptions. The constructor takes an injected
Redis-compatible client and an optional clock. No import creates a
connection or fetches brokerage/market data.

## Storage contract

Key: ts:ticker:<NORMALIZED_SYMBOL>

Example record (Redis string containing JSON, not a Redis hash):

    {
      "schema_version": 1,
      "symbol": "AAPL",
      "security_type": "stock",
      "name": "Example",
      "exchange": "NASDAQ",
      "currency": "USD",
      "created_at": "2026-12-25T12:00:00+00:00",
      "updated_at": "2026-12-25T12:00:00+00:00",
      "last_verified_at": "2026-12-25T12:00:00+00:00",
      "source": "demo"
    }

JSON was chosen to store a complete record in a single atomic SET and
use SET NX to prevent overwriting an existing identity during creation.
The future market-data repository can retain the legacy hash structure
for field-level access. This repository does not touch mrkt: or
ts:market: keys.

- get_or_create(symbol) creates UNKNOWN only when the symbol is absent.
  Existing known classification is preserved, including a competing
  creator. It returns a Ticker.
- get(symbol) returns Ticker or None; get_record(symbol) also provides
  timestamps and source. Both accept strings, BaseString and (for get)
  Ticker.
- save(ticker) creates a non-expiring record or returns an identical
  stored record without churning timestamps. Explicitly use
  replace=True to change metadata/source/verification. Obsolete
  verification timestamps cannot overwrite newer verification.
  Unverified changed metadata clears prior verification/source rather
  than claiming it was verified. Replacements preserve created_at.
- TickerRecord stores timezone-aware timestamps normalized to UTC.
- symbols() uses SCAN, not KEYS, restricted to ts:ticker:*; duplicate
  scan keys are deduplicated, and results are sorted.
- load_registry() populates a fresh in-memory TickerRegistry.
- Bad/mismatched records raise a descriptive error; connection errors
  propagate. Redis byte and string responses are both supported.

New records have no TTL. Explicit replacement uses SET XX without
an expiration, and idempotent save uses PERSIST to clear an accidental
existing TTL. The repository does not delete any record or issue a
flush, and reads are not writes. Redis server persistence, retention,
eviction policy and backups are deployment responsibilities, not
implemented by this module. No expiration is not a guarantee of
durability across a Redis restart, eviction or administrator deletion.

Concurrency: first creation is atomic (SET NX); explicit replacement
uses SET XX and assumes a single security-master metadata writer.
It is not a full compare-and-swap transaction, so concurrent replacement
writers can overwrite each other's changes. SCAN is not a consistent
snapshot during concurrent changes. These limitations are intentional
for the first lightweight single-writer phase.

## Run the offline demonstration

From home_repo:

    python -m ts.reference.redis_ticker_repository

The main() uses a small local fake Redis object. It creates an unknown
ticker, explicitly classifies a synthetic example, saves the record, and
loads a fresh registry. It will not connect to any Redis server.

A future explicit real connection can be passed as follows ONLY after
configuring a separate TS Redis instance and verifying its host/port.
The port below is an illustrative example, not an installed service.

    import redis
    from ts.reference.redis_ticker_repository import RedisTickerRepository

    client = redis.Redis(host="localhost", port=6380, decode_responses=True)
    repository = RedisTickerRepository(client)
    ticker = repository.get_or_create("AAPL")
    registry = repository.load_registry()

Use a dedicated TS Redis instance rather than just a different logical
database on the legacy server: the legacy TP debug updater can call
FLUSHALL across every database on that server. Configure Redis persistence
(AOF/RDB as appropriate) and backup on the dedicated instance before
treating it as durable. No Redis service was installed, configured or
started during this phase.

## Apply

1. Extract the ZIP into a temporary folder.
2. Copy ts/reference/ to the existing ts directory.
3. Copy tests/test_ts_redis_ticker_1b1.py into tests/.
4. Copy this changelog into docs/TS1B1_CHANGELOG.md.
5. Run the demo and tests:

       python -m ts.reference.redis_ticker_repository
       python -m unittest discover -s tests -p "test_ts_redis_ticker_1b1.py" -v
       python -m unittest discover -s tests -p "test_*.py" -q

All 220 regression tests passed on Python 3.10 (202 previous + 18 new).
The base_lib checker reports zero errors and the same two legacy wildcard
warnings. All prior source and tests are unchanged.

All 18 new security master tests run against an in-memory test double.
They cover metadata, normalized keys, byte/string responses, no TTL,
duplicate handling, classification conflicts, UTC date handling,
competing creation, malformed stored records, namespace isolation,
registry reload and offline demonstration/import behavior. No live
Redis, Yahoo API, brokerage records, or actual TP application is
used by these tests.

Next: TS 1B.2 - MarketData and RedisMarketDataRepository.
