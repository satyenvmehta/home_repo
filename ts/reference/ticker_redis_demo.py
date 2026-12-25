"""Explicit live Security Master demo. Read-only unless --register is given."""

import argparse
import os

from base_lib.common import std as S
from ts.core.ticker import SecurityType, Ticker, normalize_symbol
from ts.infrastructure.redis_connection import RedisConfig, RedisConnection
from ts.reference.redis_ticker_repository import RedisTickerRepository


def main(argv: S.Optional[list[str]] = None):
    """Run only against the host and port explicitly supplied by the caller."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", help="Redis server host")
    parser.add_argument("--port", type=int, help="Redis server port")
    parser.add_argument("--db", type=int, default=0)
    parser.add_argument("--ssl", action="store_true", help="Use TLS")
    parser.add_argument("--register", metavar="SYMBOL",
                        help="Explicitly register one ticker; never replace metadata")
    parser.add_argument("--security-type", choices=[item.value for item in SecurityType],
                        help="Optional classification for a new registration")
    args = parser.parse_args(argv)

    # With no target, the demo is offline. Partial arguments are errors.
    if args.host is None and args.port is None and not (
        args.register is not None or args.security_type is not None or args.db != 0 or args.ssl
    ):
        parser.print_help()
        return
    if args.host is None or args.port is None:
        parser.error("--host and --port are both required for a live connection")
    if args.security_type is not None and args.register is None:
        parser.error("--security-type requires --register")

    # Validate user input before connecting. Credentials are never printed.
    try:
        symbol = normalize_symbol(args.register) if args.register is not None else None
        config = RedisConfig(
            host=args.host, port=args.port, db=args.db, ssl=args.ssl,
            username=os.environ.get("TS_REDIS_USERNAME"),
            password=os.environ.get("TS_REDIS_PASSWORD"),
        )
    except (TypeError, ValueError) as exc:
        parser.error(str(exc))

    connection = RedisConnection(config)
    client = connection.connect()
    try:
        repository = RedisTickerRepository(client)
        print(f"Connected to Redis at {config.host}:{config.port}, db={config.db}")
        if symbol is not None:
            if args.security_type is None:
                ticker = repository.get_or_create(symbol)
            else:
                security_type = SecurityType(args.security_type)
                existing = repository.get(symbol)
                if existing is not None:
                    if existing.security_type is not security_type:
                        parser.error("Existing classification differs; update explicitly using repository.save(..., replace=True)")
                    # Keep existing descriptive metadata untouched.
                    ticker = existing
                else:
                    record = repository.save(Ticker(symbol, security_type))
                    ticker = record.ticker
            print(f"Registered ticker: {ticker.symbol} ({ticker.security_type.value})")
            print("Redis key:", repository.key_for(ticker))
        symbols = repository.symbols()
        print("Registered symbols:", symbols)
    finally:
        client.close()

    return


if __name__ == "__main__":
    main()
