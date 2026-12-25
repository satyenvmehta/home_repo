"""TS1B.1A tests: all Redis clients are offline test doubles."""
from contextlib import redirect_stdout, redirect_stderr
import io
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

from test_ts_redis_ticker_1b1 import FakeRedis
from ts.core.ticker import SecurityType, Ticker
from ts.infrastructure.redis_connection import RedisConfig, RedisConnection
from ts.reference.redis_ticker_repository import RedisTickerRepository
from ts.reference.ticker_redis_demo import main


ROOT = Path(__file__).resolve().parent.parent
TARGET = ["--host", "localhost", "--port", "6380"]


class ConnectionTests(unittest.TestCase):
    def test_connect_passes_config_and_pings(self):
        config = RedisConfig(" localhost ", 6380, db=2, username="user",
                             password="secret", ssl=True, timeout=3)
        with patch("redis.Redis") as factory:
            client = factory.return_value
            result = RedisConnection(config).connect()
            self.assertIs(result, client)
            factory.assert_called_once_with(
                host="localhost", port=6380, db=2, username="user",
                password="secret", ssl=True, socket_connect_timeout=3,
                socket_timeout=3, decode_responses=True,
            )
            client.ping.assert_called_once_with()
            client.close.assert_not_called()
        self.assertNotIn("secret", repr(config))
        return

    def test_failed_ping_closes_client(self):
        with patch("redis.Redis") as factory:
            client = factory.return_value
            error = ConnectionError("test failure")
            client.ping.side_effect = error
            client.close.side_effect = RuntimeError("cleanup failure")
            with self.assertRaises(ConnectionError) as caught:
                RedisConnection(RedisConfig("localhost", 6380)).connect()
            self.assertIs(caught.exception, error)
            client.close.assert_called_once_with()
        return

    def test_false_ping_closes_client(self):
        with patch("redis.Redis") as factory:
            client = factory.return_value
            client.ping.return_value = False
            with self.assertRaises(ConnectionError):
                RedisConnection(RedisConfig("localhost", 6380)).connect()
            client.close.assert_called_once_with()
        return

    def test_invalid_config(self):
        for settings in (
            {"host": ""}, {"port": 0}, {"port": 65536}, {"port": True},
            {"db": -1}, {"db": True}, {"timeout": 0}, {"timeout": float("nan")},
            {"timeout": float("inf")}, {"ssl": "yes"}, {"password": 123},
        ):
            with self.subTest(settings=settings):
                values = {"host": "localhost", "port": 6380}
                values.update(settings)
                with self.assertRaises((TypeError, ValueError)):
                    RedisConfig(**values)
        return

    def test_import_is_lazy(self):
        code = """
import sys
from importlib.abc import MetaPathFinder
class BlockRedis(MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] == 'redis':
            raise AssertionError('unexpected redis import')
        return None
sys.meta_path.insert(0, BlockRedis())
from ts.infrastructure.redis_connection import RedisConfig, RedisConnection
from ts.reference.ticker_redis_demo import main
RedisConnection(RedisConfig('localhost', 6380))
"""
        result = subprocess.run([sys.executable, "-c", code], cwd=ROOT,
                                capture_output=True, text=True, timeout=45)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return

    def test_config_main_offline(self):
        result = subprocess.run([sys.executable, "-m", "ts.infrastructure.redis_connection"],
                                cwd=ROOT, capture_output=True, text=True, timeout=45)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Offline only", result.stdout)
        return


class DemoTests(unittest.TestCase):
    def setUp(self):
        self.client = FakeRedis()
        self.client.close = Mock()
        self.repository = RedisTickerRepository(self.client)
        self.stdout = io.StringIO()
        self.stderr = io.StringIO()
        return

    def run_demo(self, args):
        with patch("ts.reference.ticker_redis_demo.RedisConnection") as factory:
            factory.return_value.connect.return_value = self.client
            with redirect_stdout(self.stdout), redirect_stderr(self.stderr):
                main(args)
        return factory

    def test_no_arguments_is_offline(self):
        factory = self.run_demo([])
        factory.assert_not_called()
        self.assertIn("--register", self.stdout.getvalue())
        return

    def test_partial_target_or_bad_options_do_not_connect(self):
        for args in (["--host", "localhost"], ["--register", "AAPL"],
                     TARGET + ["--security-type", "stock"],
                     TARGET + ["--register", " "], ["--host", "localhost", "--port", "0"]):
            with self.subTest(args=args):
                with patch("ts.reference.ticker_redis_demo.RedisConnection") as factory:
                    with redirect_stderr(self.stderr), self.assertRaises(SystemExit):
                        main(args)
                    factory.assert_not_called()
        return

    def test_list_is_read_only_and_closes(self):
        self.repository.save(Ticker("AAPL", SecurityType.STOCK, "Example"))
        self.client.calls.clear()
        self.run_demo(TARGET)
        self.assertEqual(self.client.calls, [("scan_iter", "ts:ticker:*")])
        self.assertIn("AAPL", self.stdout.getvalue())
        self.client.close.assert_called_once_with()
        return

    def test_register_unknown_and_reload(self):
        self.run_demo(TARGET + ["--register", " aapl "])
        ticker = self.repository.get("AAPL")
        self.assertIs(ticker.security_type, SecurityType.UNKNOWN)
        self.assertEqual(set(self.client.values), {"ts:ticker:AAPL"})
        self.assertIn("ts:ticker:AAPL", self.stdout.getvalue())
        self.client.close.assert_called_once_with()
        return

    def test_register_explicit_classification(self):
        self.run_demo(TARGET + ["--register", "SPY", "--security-type", "etf"])
        self.assertIs(self.repository.get("SPY").security_type, SecurityType.ETF)
        return

    def test_existing_metadata_not_changed(self):
        original = self.repository.save(Ticker("AAPL", SecurityType.STOCK, "Example"))
        for args in (TARGET + ["--register", "AAPL"],
                     TARGET + ["--register", "AAPL", "--security-type", "stock"]):
            self.run_demo(args)
            self.assertEqual(self.repository.get_record("AAPL").to_json(), original.to_json())
        return

    def test_conflicting_classification_rejected_and_closed(self):
        self.repository.save(Ticker("AAPL", SecurityType.STOCK))
        with self.assertRaises(SystemExit):
            self.run_demo(TARGET + ["--register", "AAPL", "--security-type", "etf"])
        self.assertIs(self.repository.get("AAPL").security_type, SecurityType.STOCK)
        self.client.close.assert_called_once_with()
        return

    def test_environment_credentials_not_printed(self):
        with patch.dict(os.environ, {"TS_REDIS_USERNAME": "myuser", "TS_REDIS_PASSWORD": "mysecret"}):
            factory = self.run_demo(TARGET + ["--ssl", "--db", "2"])
        config = factory.call_args.args[0]
        self.assertEqual(config.username, "myuser")
        self.assertEqual(config.password, "mysecret")
        self.assertEqual(config.db, 2)
        self.assertTrue(config.ssl)
        self.assertNotIn("mysecret", self.stdout.getvalue())
        return

    def test_repository_failure_closes_client(self):
        with patch.object(self.client, "scan_iter", side_effect=RuntimeError("test failure")):
            with self.assertRaises(RuntimeError):
                self.run_demo(TARGET)
        self.client.close.assert_called_once_with()
        return


if __name__ == "__main__":
    unittest.main()
