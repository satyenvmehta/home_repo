"""Offline model and Redis cache regression tests for TS1B.2."""

from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
import subprocess
import sys
import unittest

from ts.core.ticker import SecurityType, Ticker
from ts.market.market_data import FundamentalsData, MarketData, QuoteData
from ts.market.redis_market_data_repository import (
    MarketDataConflictError, MarketDataStorageError, RedisMarketDataRepository,
)

NOW = datetime(2026, 1, 2, 12, tzinfo=timezone.utc)
ROOT = Path(__file__).resolve().parent.parent


class MemoryRedis:
    """Minimal transaction test double: no network and no administrative writes."""

    def __init__(self, bytes_mode=False):
        self.hashes = {}
        self.ttls = {}
        self.transactions = []
        self.bytes_mode = bytes_mode
        return

    def hgetall(self, key):
        values = self.hashes.get(key, {}).copy()
        if self.bytes_mode:
            values = {k.encode(): v.encode() for k, v in values.items()}
        return values

    def pipeline(self, transaction):
        if transaction is not True:
            raise AssertionError("Expected a Redis transaction")
        parent = self

        class Pipeline:
            def __init__(self):
                self.commands = []
                return

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def hset(self, key, mapping):
                self.commands.append(("hset", key, mapping.copy()))
                return self

            def expire(self, key, ttl):
                self.commands.append(("expire", key, ttl))
                return self

            def execute(self):
                responses = []
                for command, key, value in self.commands:
                    if command == "hset":
                        current = parent.hashes.setdefault(key, {})
                        count = len(set(value) - set(current))
                        current.update(value)
                        responses.append(count)
                    elif command == "expire":
                        parent.ttls[key] = value
                        responses.append(True)
                parent.transactions.append(self.commands.copy())
                return responses

        result = Pipeline()
        return result


def quote(**kwargs):
    values = dict(symbol=" aapl ", source="test", fetched_at=NOW,
                  price=90, previous_close=100, high_52_week=120,
                  low_52_week=50, open_price=100, day_high=110, day_low=90,
                  volume=200, average_volume=100, currency="usd")
    values.update(kwargs)
    result = QuoteData(**values)
    return result


def fundamentals(**kwargs):
    values = dict(symbol="AAPL", source="test", fetched_at=NOW,
                  trailing_pe=15, earnings_growth_pct=-5, market_cap=9007199254740993,
                  dividend_yield_pct=0, sector="Technology")
    values.update(kwargs)
    result = FundamentalsData(**values)
    return result


class ModelTests(unittest.TestCase):
    def test_derived_metrics_and_native_values(self):
        item = quote()
        self.assertEqual(item.symbol, "AAPL")
        self.assertEqual(item.currency, "USD")
        self.assertIs(type(item.price), float)
        self.assertIs(type(item.volume), int)
        self.assertEqual(item.day_change_pct(), -10)
        self.assertEqual(item.pct_below_52_week_high(), 25)
        self.assertEqual(item.intraday_range_pct(), 20)
        self.assertEqual(item.relative_volume(), 2)
        return

    def test_missing_and_zero_are_distinct(self):
        item = QuoteData("AAPL", "test", NOW, previous_close=100)
        self.assertIsNone(item.price)
        self.assertIsNone(item.day_change_pct())
        zero = quote(price=0, previous_close=0, average_volume=0, high_52_week=0, low_52_week=0)
        self.assertEqual(zero.price, 0)
        self.assertIsNone(zero.day_change_pct())
        self.assertIsNone(zero.relative_volume())
        self.assertIsNone(zero.pct_below_52_week_high())
        self.assertAlmostEqual(quote(price=130).pct_below_52_week_high(), -100 / 12)
        return

    def test_timestamp_normalization_and_fetch_freshness(self):
        local = NOW.astimezone(timezone(timedelta(hours=-5)))
        item = quote(fetched_at=local, as_of=local - timedelta(hours=1))
        self.assertEqual(item.fetched_at, NOW)
        self.assertIs(item.fetched_at.tzinfo, timezone.utc)
        self.assertTrue(item.is_fetch_fresh(timedelta(minutes=10), now=NOW + timedelta(minutes=10)))
        self.assertFalse(item.is_fetch_fresh(timedelta(minutes=10), now=NOW + timedelta(minutes=11)))
        self.assertFalse(item.is_fetch_fresh(timedelta(minutes=10), now=NOW - timedelta(seconds=1)))
        with self.assertRaises(ValueError):
            item.is_fetch_fresh(timedelta(seconds=-1), now=NOW)
        return

    def test_invalid_quotes_and_fundamentals(self):
        for values in (dict(price=float("nan")), dict(price=float("inf")), dict(price=-1),
                       dict(price=True), dict(price="90"), dict(volume=2.1), dict(volume=-1),
                       dict(day_low=111), dict(low_52_week=121), dict(source=" "),
                       dict(fetched_at=NOW.replace(tzinfo=None)),
                       dict(as_of=NOW+timedelta(seconds=1))):
            with self.subTest(values=values), self.assertRaises((ValueError, TypeError)):
                quote(**values)
        with self.assertRaises(ValueError):
            QuoteData("AAPL", "test", NOW, currency="USD")
        with self.assertRaises(ValueError):
            FundamentalsData("AAPL", "test", NOW)
        with self.assertRaises(ValueError):
            fundamentals(market_cap=-1)
        with self.assertRaises(ValueError):
            fundamentals(dividend_yield_pct=-1)
        self.assertEqual(fundamentals(trailing_pe=-5).trailing_pe, -5)
        return

    def test_market_data_composition(self):
        ticker = Ticker("AAPL", SecurityType.STOCK)
        market = MarketData(ticker, quote(), fundamentals())
        self.assertIs(market.ticker, ticker)
        self.assertEqual(market.symbol, "AAPL")
        self.assertEqual(market.price, 90)
        self.assertIsNone(MarketData(ticker).price)
        with self.assertRaises(ValueError):
            MarketData(Ticker("MSFT"), quote())
        with self.assertRaises(TypeError):
            MarketData(ticker, fundamentals())
        with self.assertRaises(FrozenInstanceError):
            market.quote.price = 10
        return


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.client = MemoryRedis()
        self.repository = RedisMarketDataRepository(self.client, quote_ttl_seconds=30,
                                                    fundamentals_ttl_seconds=600)
        self.ticker = Ticker("AAPL", SecurityType.STOCK)
        return

    def test_key_normalization_and_missing(self):
        self.assertEqual(self.repository.quote_key(" aapl "), "ts:market:quote:AAPL")
        self.assertEqual(self.repository.fundamentals_key(self.ticker), "ts:market:fundamentals:AAPL")
        self.assertIsNone(self.repository.get_quote(self.ticker))
        self.assertIsNone(self.repository.get_fundamentals(self.ticker))
        self.assertIsNone(self.repository.get(self.ticker).price)
        return

    def test_independent_roundtrip_and_transaction(self):
        q = self.repository.save_quote(quote())
        f = self.repository.save_fundamentals(fundamentals())
        market = self.repository.get(self.ticker)
        self.assertIs(market.ticker, self.ticker)
        self.assertEqual(market.quote, q)
        self.assertEqual(market.fundamentals, f)
        self.assertEqual(market.fundamentals.market_cap, 9007199254740993)
        self.assertEqual(self.client.ttls, {
            "ts:market:quote:AAPL": 30, "ts:market:fundamentals:AAPL": 600})
        for transaction in self.client.transactions:
            self.assertEqual([item[0] for item in transaction], ["hset", "expire"])
        self.assertEqual(self.client.hashes["ts:market:quote:AAPL"]["price"], "90.0")
        return

    def test_byte_response_and_timestamp(self):
        self.client.bytes_mode = True
        original = quote(as_of=NOW - timedelta(seconds=1))
        self.repository.save_quote(original)
        self.assertEqual(self.repository.get_quote("AAPL"), original)
        self.repository.save_fundamentals(fundamentals())
        self.assertEqual(self.repository.get_fundamentals("AAPL"), fundamentals())
        return

    def test_quote_refresh_preserves_fundamentals_and_other_namespaces(self):
        self.client.hashes["mrkt:AAPL"] = {"price": "12"}
        self.client.hashes["ts:ticker:AAPL"] = {"unchanged": "1"}
        self.repository.save_fundamentals(fundamentals())
        self.repository.save_quote(quote())
        updated = quote(fetched_at=NOW + timedelta(seconds=1), price=95, previous_close=None)
        self.repository.save_quote(updated)
        market = self.repository.get(self.ticker)
        self.assertEqual(market.quote, updated)
        self.assertIsNone(market.quote.previous_close)
        self.assertEqual(market.fundamentals, fundamentals())
        self.assertEqual(self.client.hashes["mrkt:AAPL"], {"price": "12"})
        self.assertEqual(self.client.hashes["ts:ticker:AAPL"], {"unchanged": "1"})
        return

    def test_older_and_equal_conflicts_idempotent_retry(self):
        item = quote()
        self.repository.save_quote(item)
        self.repository.save_quote(item)
        self.assertEqual(len(self.client.transactions), 1)
        with self.assertRaises(MarketDataConflictError):
            self.repository.save_quote(replace(item, fetched_at=NOW - timedelta(seconds=1)))
        with self.assertRaises(MarketDataConflictError):
            self.repository.save_quote(replace(item, price=95))
        self.assertEqual(self.repository.get_quote("AAPL"), item)
        return

    def test_bad_hashes_raise_and_are_not_overwritten(self):
        self.repository.save_quote(quote())
        key = self.repository.quote_key("AAPL")
        original = self.client.hashes[key].copy()
        for patch in ({"schema_version": "2"}, {"price": "nan"}, {"symbol": "MSFT"},
                      {"symbol": "aapl"}, {"volume": "1.5"}, {"extra": "1"}):
            with self.subTest(patch=patch):
                self.client.hashes[key] = dict(original, **patch)
                with self.assertRaises(MarketDataStorageError):
                    self.repository.get_quote("AAPL")
                with self.assertRaises(MarketDataStorageError):
                    self.repository.save_quote(quote(fetched_at=NOW + timedelta(seconds=10)))
        return

    def test_invalid_ttl_and_type(self):
        for ttl in (0, -1, True, 0.1):
            with self.assertRaises(ValueError):
                RedisMarketDataRepository(self.client, quote_ttl_seconds=ttl)
        with self.assertRaises(TypeError):
            self.repository.save_quote(fundamentals())
        with self.assertRaises(TypeError):
            self.repository.save_fundamentals(quote())
        with self.assertRaises(TypeError):
            self.repository.get("AAPL")
        return

    def test_expired_quote_does_not_hide_fundamentals(self):
        self.repository.save_quote(quote())
        self.repository.save_fundamentals(fundamentals())
        self.client.hashes.pop(self.repository.quote_key("AAPL"))
        market = self.repository.get(self.ticker)
        self.assertIsNone(market.quote)
        self.assertEqual(market.fundamentals, fundamentals())
        return


class DemoTests(unittest.TestCase):
    def test_offline_demos(self):
        for module, output in (
            ("ts.market.market_data", "Daily change %:"),
            ("ts.market.redis_market_data_repository", "Synthetic Redis hash key:"),
        ):
            result = subprocess.run([sys.executable, "-m", module], cwd=ROOT,
                                    capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(output, result.stdout)
        return

    def test_imports_without_redis_or_provider(self):
        code = """
import sys
from importlib.abc import MetaPathFinder
class Block(MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in ('redis','yfinance','tp','common_include'):
            raise AssertionError(fullname)
        return None
sys.meta_path.insert(0, Block())
from ts.market.market_data import MarketData
from ts.market.redis_market_data_repository import RedisMarketDataRepository
"""
        result = subprocess.run([sys.executable, "-c", code], cwd=ROOT,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return


if __name__ == "__main__":
    unittest.main()

