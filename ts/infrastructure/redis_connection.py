"""Explicit Redis connection lifecycle; no network activity on import."""

from base_lib.common import std as S


@S.dataclass(frozen=True)
class RedisConfig:
    """Settings for one Redis instance. Pass the host and port explicitly."""

    host: str
    port: int
    db: int = 0
    username: S.Optional[str] = None
    password: S.Optional[str] = S.field(default=None, repr=False)
    ssl: bool = False
    timeout: float = 5.0

    def __post_init__(self):
        if not isinstance(self.host, str) or not self.host.strip():
            raise ValueError("Redis host must be non-empty text")
        if type(self.port) is not int or not 1 <= self.port <= 65535:
            raise ValueError("Redis port must be between 1 and 65535")
        if type(self.db) is not int or self.db < 0:
            raise ValueError("Redis db must be a non-negative integer")
        if type(self.timeout) not in (int, float) or not 0 < self.timeout < float("inf"):
            raise ValueError("Redis timeout must be positive and finite")
        if type(self.ssl) is not bool:
            raise TypeError("Redis ssl must be a boolean")
        for name in ("username", "password"):
            value = getattr(self, name)
            if value is not None and not isinstance(value, str):
                raise TypeError(f"Redis {name} must be text or None")
        object.__setattr__(self, "host", self.host.strip())
        return


@S.dataclass(frozen=True)
class RedisConnection:
    """Create and verify a client when explicitly requested.

    The caller owns the returned client and must close it when finished.
    A failed connection is closed before its original error is propagated.
    """

    config: RedisConfig

    def connect(self) -> S.Any:
        # Lazy import keeps Redis optional for offline TS users.
        import redis

        client = redis.Redis(
            host=self.config.host,
            port=self.config.port,
            db=self.config.db,
            username=self.config.username,
            password=self.config.password,
            ssl=self.config.ssl,
            socket_connect_timeout=self.config.timeout,
            socket_timeout=self.config.timeout,
            decode_responses=True,
        )
        try:
            connected = client.ping()
            if not connected:
                raise ConnectionError("Redis PING did not succeed")
        except BaseException:
            # Cleanup must not mask the original connection error.
            try:
                client.close()
            except Exception:
                pass
            raise
        return client


def main():
    """Offline example; no client is created or connected."""
    config = RedisConfig(host="localhost", port=6380)
    connection = RedisConnection(config)
    print("Redis configuration:", connection.config)
    print("Offline only; no Redis connection opened.")
    return


if __name__ == "__main__":
    main()
