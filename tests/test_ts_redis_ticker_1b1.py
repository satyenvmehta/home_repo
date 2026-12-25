"""Offline regression tests for the Redis Security Master."""
from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone
from fnmatch import fnmatchcase
from pathlib import Path
import subprocess
import sys
import unittest

from base_lib.core.base_classes import BaseString
from ts.core.ticker import SecurityType, Ticker
from ts.reference.redis_ticker_repository import (
    RedisTickerRepository, TickerConflictError, TickerRecord, TickerStorageError,
)


ROOT = Path(__file__).resolve().parent.parent
START = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)


class FakeRedis:
    """Small independent test double for GET/SET NX/XX/PERSIST/SCAN.

    Models TTL removal on SET and duplicate scan keys. Never makes a network
    connection, and has no administrative/flush methods.
    """
    def __init__(self, *, bytes_mode=False):
        self.values = {}
        self.expiry = {}
        self.calls = []
        self.bytes_mode = bytes_mode
        return

    def get(self, key):
        self.calls.append(("get", key))
        value = self.values.get(key)
        if self.bytes_mode and value is not None:
            value = value.encode("utf-8")
        return value

    def set(self, key, value, nx=False, xx=False):
        self.calls.append(("set", key, nx, xx))
        if (nx and key in self.values) or (xx and key not in self.values):
            return None
        self.values[key] = value
        self.expiry.pop(key, None)
        return True

    def persist(self, key):
        self.calls.append(("persist", key))
        return self.expiry.pop(key, None) is not None

    def scan_iter(self, match):
        self.calls.append(("scan_iter", match))
        for key in sorted(self.values):
            if fnmatchcase(key, match):
                item = key.encode("utf-8") if self.bytes_mode else key
                yield item
                yield item  # SCAN may return duplicates.


class SecurityMasterTests(unittest.TestCase):
    def setUp(self):
        self.client = FakeRedis()
        self.now = START
        self.repository = RedisTickerRepository(self.client, clock=lambda: self.now)
        return

    def test_key_normalization_and_namespace(self):
        for symbol in (" aapl ", BaseString("aapl"), Ticker("AAPL")):
            self.assertEqual(self.repository.key_for(symbol), "ts:ticker:AAPL")
        self.assertNotEqual(self.repository.key_for("BRK.B"),
                            self.repository.key_for("BRK-B"))
        return

    def test_absent_record_and_unknown_registration(self):
        self.assertIsNone(self.repository.get("AAPL"))
        self.assertIsNone(self.repository.get_record("AAPL"))
        ticker = self.repository.get_or_create("aapl")
        self.assertIs(ticker.security_type, SecurityType.UNKNOWN)
        record = self.repository.get_record(" AAPL ")
        self.assertEqual(record.created_at, START)
        self.assertEqual(record.updated_at, START)
        self.assertIsNone(record.last_verified_at)
        self.assertIsNone(record.source)
        self.assertEqual(set(self.client.values), {"ts:ticker:AAPL"})
        self.assertNotIn("ts:ticker:AAPL", self.client.expiry)
        self.assertIn(("set", "ts:ticker:AAPL", True, False), self.client.calls)
        return

    def test_full_metadata_round_trip_and_bytes_response(self):
        client = FakeRedis(bytes_mode=True)
        repository = RedisTickerRepository(client, clock=lambda: START)
        ticker = Ticker("AAPL", SecurityType.STOCK, "Example", "NASDAQ", "usd")
        record = repository.save(ticker, source="provider", verified_at=START)
        loaded = repository.get_record(BaseString("aapl"))
        self.assertEqual(loaded.ticker.metadata(), ticker.metadata())
        self.assertEqual(loaded.ticker.currency, "USD")
        self.assertEqual(loaded.last_verified_at, START)
        self.assertEqual(loaded.source, "provider")
        self.assertEqual(record.to_json(), loaded.to_json())
        self.assertEqual(repository.symbols(), ["AAPL"])
        return

    def test_duplicate_save_is_idempotent_and_removes_accidental_ttl(self):
        ticker = Ticker("AAPL", SecurityType.STOCK)
        first = self.repository.save(ticker)
        key = self.repository.key_for(ticker)
        stored = self.client.values[key]
        self.client.expiry[key] = 60
        self.now = START + timedelta(days=1)
        again = self.repository.save(Ticker("aapl", SecurityType.STOCK))
        self.assertEqual(again.updated_at, first.updated_at)
        self.assertEqual(self.client.values[key], stored)
        self.assertNotIn(key, self.client.expiry)
        self.assertIn(("persist", key), self.client.calls)
        return

    def test_get_or_create_does_not_overwrite_classified_ticker(self):
        self.repository.save(Ticker("SPY", SecurityType.ETF, "Example"))
        ticker = self.repository.get_or_create(" spy ")
        self.assertIs(ticker.security_type, SecurityType.ETF)
        self.assertEqual(ticker.name, "Example")
        self.assertEqual(sum(c[0] == "set" for c in self.client.calls), 1)
        return

    def test_metadata_conflict_requires_explicit_replace(self):
        first = self.repository.save(Ticker("AAPL"))
        ticker = Ticker("AAPL", SecurityType.STOCK)
        with self.assertRaises(TickerConflictError):
            self.repository.save(ticker)
        self.assertIs(self.repository.get("AAPL").security_type, SecurityType.UNKNOWN)
        self.now += timedelta(hours=1)
        self.client.expiry["ts:ticker:AAPL"] = 600
        updated = self.repository.save(ticker, replace=True, verified_at=self.now, source="provider")
        self.assertEqual(updated.created_at, first.created_at)
        self.assertEqual(updated.updated_at, self.now)
        self.assertEqual(updated.last_verified_at, self.now)
        self.assertEqual(updated.source, "provider")
        self.assertNotIn("ts:ticker:AAPL", self.client.expiry)
        self.assertIn(("set", "ts:ticker:AAPL", False, True), self.client.calls)
        return

    def test_same_metadata_verified_again_requires_explicit_update(self):
        ticker = Ticker("AAPL", SecurityType.STOCK)
        self.repository.save(ticker, verified_at=START, source="provider")
        self.now += timedelta(days=1)
        with self.assertRaises(TickerConflictError):
            self.repository.save(ticker, verified_at=self.now)
        result = self.repository.save(ticker, replace=True, verified_at=self.now)
        self.assertEqual(result.last_verified_at, self.now)
        self.assertEqual(result.source, "provider")
        return

    def test_unverified_metadata_change_clears_old_verification(self):
        self.repository.save(Ticker("AAPL", SecurityType.STOCK), source="provider", verified_at=START)
        self.now += timedelta(hours=1)
        record = self.repository.save(Ticker("AAPL", SecurityType.STOCK, name="New name"), replace=True)
        self.assertIsNone(record.last_verified_at)
        self.assertIsNone(record.source)
        return

    def test_older_verification_rejected(self):
        ticker = Ticker("AAPL", SecurityType.STOCK)
        self.repository.save(ticker, verified_at=START)
        with self.assertRaises(TickerConflictError):
            self.repository.save(ticker, replace=True, verified_at=START - timedelta(days=1))
        self.assertEqual(self.repository.get_record("AAPL").last_verified_at, START)
        return

    def test_timestamps_timezone_aware_and_utc(self):
        eastern = timezone(timedelta(hours=-5))
        value = datetime(2026, 12, 25, 7, tzinfo=eastern)
        record = self.repository.save(Ticker("AAPL"), verified_at=value)
        self.assertEqual(record.last_verified_at, START)
        self.assertIs(record.last_verified_at.tzinfo, timezone.utc)
        with self.assertRaises(ValueError):
            self.repository.save(Ticker("MSFT"), verified_at=datetime(2026, 12, 25))
        return

    def test_new_repository_loads_registry_and_excludes_legacy_market_keys(self):
        self.repository.get_or_create("MSFT")
        self.repository.save(Ticker("AAPL", SecurityType.STOCK))
        self.client.values["mrkt:AAPL"] = "legacy"
        self.client.values["ts:market:AAPL"] = "market"
        new_repository = RedisTickerRepository(self.client)
        registry = new_repository.load_registry()
        self.assertEqual(registry.symbols(), ["AAPL", "MSFT"])
        self.assertTrue(registry.get("aapl").is_stock())
        self.assertEqual(self.client.values["mrkt:AAPL"], "legacy")
        self.assertEqual(self.client.values["ts:market:AAPL"], "market")
        self.assertIn(("scan_iter", "ts:ticker:*"), self.client.calls)
        return

    def test_bad_json_record_and_wrong_key_fail_loudly(self):
        key = self.repository.key_for("AAPL")
        self.client.values[key] = "invalid-json"
        with self.assertRaises(TickerStorageError):
            self.repository.get("AAPL")
        self.client.values[key] = TickerRecord(Ticker("MSFT"), START, START).to_json()
        with self.assertRaises(TickerStorageError):
            self.repository.get("AAPL")
        return

    def test_unsupported_schema_version_fails(self):
        self.client.values["ts:ticker:AAPL"] = '{"schema_version":2}'
        with self.assertRaises(TickerStorageError):
            self.repository.get_record("AAPL")
        return

    def test_conflicting_creator_is_not_overwritten(self):
        other = TickerRecord(Ticker("AAPL", SecurityType.STOCK), START, START)

        class CompetingRedis(FakeRedis):
            def set(self, key, value, nx=False, xx=False):
                if nx and key not in self.values:
                    self.values[key] = other.to_json()
                result = super().set(key, value, nx, xx)
                return result

        client = CompetingRedis()
        repository = RedisTickerRepository(client, clock=lambda: START)
        ticker = repository.get_or_create("AAPL")
        self.assertIs(ticker.security_type, SecurityType.STOCK)
        self.assertEqual(repository.get_record("AAPL").to_json(), other.to_json())
        return

    def test_record_immutable(self):
        record = self.repository.save(Ticker("AAPL"))
        with self.assertRaises(FrozenInstanceError):
            record.source = "changed"
        return

    def test_save_rejects_invalid_input_without_write(self):
        with self.assertRaises(TypeError):
            self.repository.save("AAPL")
        with self.assertRaises(ValueError):
            self.repository.save(Ticker("AAPL"), source="")
        self.assertEqual(self.client.values, {})
        return

    def test_import_and_demo_are_offline(self):
        code = """
import sys, runpy
from importlib.abc import MetaPathFinder
class BlockExternal(MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in ('tp', 'common_include', 'redis', 'yfinance'):
            raise AssertionError('Unexpected import: ' + fullname)
        return None
sys.meta_path.insert(0, BlockExternal())
runpy.run_module('ts.reference.redis_ticker_repository', run_name='__main__')
"""
        result = subprocess.run([sys.executable, "-c", code], cwd=ROOT,
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Stored type: stock", result.stdout)
        return

    def test_import_does_not_execute_demo(self):
        result = subprocess.run(
            [sys.executable, "-c", "import ts.reference.redis_ticker_repository"],
            cwd=ROOT, capture_output=True, text=True, timeout=60
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout, "")
        return


if __name__ == "__main__":
    unittest.main()
