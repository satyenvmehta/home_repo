# TS1B.1A - Redis Connection and Live Integration

Requires TS1A with demos and TS1B.1. This is an additive change; no
existing source, test, legacy Redis keys, or configuration is changed.

## Apply

Copy the new files into home_repo, preserving the directory structure:

- ts/infrastructure/__init__.py
- ts/infrastructure/redis_connection.py
- ts/reference/ticker_redis_demo.py
- tests/test_ts_redis_connection_1b1a.py
- TS1B1A_CHANGELOG.md (copy to docs/)

The redis Python package is required only for real connections (and the
mocked connection tests). The existing TS ticker classes and repository
continue to work without importing redis. Check the active venv with
python -m pip show redis; install it into that venv if missing.

## Design

RedisConfig is an immutable dataclass for host, port, db, optional
username/password, TLS and connection/read timeouts. It requires explicit
host and port, defaults to db=0 and 5-second timeouts, validates settings,
and hides the password from repr. Do not hardcode credentials or serialize
this config into logs. RedisConnection.connect() lazily imports redis,
constructs an actual redis.Redis client with decode_responses=True,
and calls PING. On failure it closes the client and propagates the
original exception. The application owns the returned client and should
reuse it, then close it on shutdown.

The repository remains independent of Redis connection setup.

## Offline demonstrations

    python -m ts.infrastructure.redis_connection
    python -m ts.reference.ticker_redis_demo
    python -m ts.reference.redis_ticker_repository

No server connection is made by these commands.

## Live demonstration (explicit opt-in)

From home_repo, use the host and port of your intended Redis instance.
The following port 6380 is illustrative; it is NOT installed or started
by this package. If your existing local Redis uses port 6379, substitute
6379 for temporary testing only. A different logical database on the
same server will not protect against FLUSHALL; the legacy TP debug
updater can issue that command across all logical databases.

First verify connectivity and list existing Security Master keys
(read-only except for normal connection/PING operations):

    python -m ts.reference.ticker_redis_demo --host localhost --port 6380

To write a new ticker with explicit classification:

    python -m ts.reference.ticker_redis_demo --host localhost --port 6380 --register AAPL --security-type stock

To register an unknown ticker without inferring classification, omit
--security-type. Existing tickers are not overwritten by this demo. A
conflicting classification is rejected. Update metadata deliberately
through repository.save(ticker, replace=True) after reviewing the record.

Run the list command again to confirm the key survives client shutdown.
From WSL with a matching host/port/db, inspect the stored record:

    redis-cli -h localhost -p 6380 -n 0 GET ts:ticker:AAPL
    redis-cli -h localhost -p 6380 -n 0 TTL ts:ticker:AAPL

TTL -1 means no expiration, not guaranteed durability across restart.
Set --db if needed. The demo reads optional TS_REDIS_USERNAME and
TS_REDIS_PASSWORD from the environment (never pass a password on the
command line). Set --ssl if required by the Redis server.

## Integration from application code

    from ts.infrastructure.redis_connection import RedisConfig, RedisConnection
    from ts.reference.redis_ticker_repository import RedisTickerRepository
    from ts.core.ticker import Ticker, SecurityType

    config = RedisConfig(host="localhost", port=6380)
    connection = RedisConnection(config)
    client = connection.connect()
    try:
        repository = RedisTickerRepository(client)
        ticker = Ticker("AAPL", SecurityType.STOCK)
        record = repository.save(ticker)
        registry = repository.load_registry()
        print(record.ticker)
    finally:
        client.close()

Use replace=True only for an intentional metadata change. The save
example assumes a new record or identical metadata.

## Tests

    python -m unittest discover -s tests -p "test_ts_redis_connection_1b1a.py" -v
    python -m unittest discover -s tests -p "test_*.py" -q

All 235 regression tests passed on Python 3.10 (220 previous and 15 new).

15 new offline tests cover connection configuration, PING/close behavior,
lazy imports, read-only mode, validation, explicit registration, existing
metadata preservation, credential handling, and cleanup on failure.

No live Redis service was connected, installed, started, or configured
during development. Configure a dedicated Redis instance, AOF/RDB,
eviction policy and backups before treating the Security Master as
durable. The new module provides connectivity, not server administration.
