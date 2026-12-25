"""TS 1A ticker identity, registry and eligibility tests.

No live market, brokerage data, file loader or Redis connection is needed.
"""
import ast
from dataclasses import FrozenInstanceError
from pathlib import Path
import subprocess
import sys
import unittest

from base_lib.core.base_classes import BaseString
from base_lib.common.dependency_check import check_dependencies
from ts.core.ticker import SecurityType, Ticker, normalize_symbol
from ts.core.ticker_policy import TickerPolicy
from ts.core.ticker_registry import TickerRegistry


ROOT = Path(__file__).resolve().parent.parent


class TickerTests(unittest.TestCase):
    def test_normalizes_text_and_existing_wrappers(self):
        values = [" aapl ", "AAPL", BaseString("aapl"), BaseString(" aapl ")]
        for value in values:
            with self.subTest(value=value):
                self.assertEqual(normalize_symbol(value), "AAPL")
                self.assertEqual(Ticker.from_value(value).symbol, "AAPL")
        return

    def test_missing_and_non_text_values_rejected(self):
        for value in (None, 123, 1.5, float("nan"), BaseString(None)):
            with self.subTest(value=value):
                with self.assertRaises(TypeError):
                    Ticker(value)
        return

    def test_blank_and_control_characters_rejected(self):
        for value in ("", "   ", "AA\tPL", "AA\x00PL"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    Ticker(value)
        return

    def test_punctuation_and_historical_identifiers_preserved(self):
        for value in ("BRK.B", "BRK-B", "^GSPC", "123456789",
                      "ADJ ABC", "AAPL270115C00150000"):
            self.assertEqual(Ticker(value).symbol, value)
        self.assertNotEqual(Ticker("BRK.B"), Ticker("BRK-B"))
        return

    def test_type_is_explicit_not_guessed_from_symbol(self):
        self.assertIs(Ticker("FTEST").security_type, SecurityType.UNKNOWN)
        self.assertIs(Ticker("AAPL270115C00150000").security_type, SecurityType.UNKNOWN)
        self.assertTrue(Ticker("AAPL270115C00150000", SecurityType.OPTION).is_option())
        self.assertTrue(Ticker("FTEST", SecurityType.MUTUAL_FUND).is_mutual_fund())
        self.assertTrue(Ticker("SPY", SecurityType.ETF).is_etf())
        self.assertTrue(Ticker("AAPL", SecurityType.STOCK).is_stock())
        with self.assertRaises(TypeError):
            Ticker("AAPL", security_type="stock")
        return

    def test_option_identifier_is_distinct_from_underlying(self):
        option = Ticker.from_value(BaseString("aapl270115c00150000"),
                                   security_type=SecurityType.OPTION)
        underlying = Ticker("AAPL", SecurityType.STOCK)
        self.assertEqual(option.symbol, "AAPL270115C00150000")
        self.assertTrue(option.is_option())
        self.assertNotEqual(option, underlying)
        return

    def test_identity_is_immutable_and_metadata_does_not_change_equality(self):
        first = Ticker("aapl", name="Example")
        second = Ticker(" AAPL ", SecurityType.STOCK, currency="usd")
        self.assertEqual(first, second)
        self.assertEqual(hash(first), hash(second))
        self.assertEqual(second.currency, "USD")
        with self.assertRaises(FrozenInstanceError):
            first.symbol = "MSFT"
        return

    def test_mutating_base_lib_wrapper_does_not_mutate_ticker(self):
        wrapper = BaseString("aapl")
        ticker = Ticker.from_value(wrapper)
        wrapper.setBase("MSFT")
        converted = ticker.as_base_string()
        self.assertIsInstance(converted, BaseString)
        self.assertEqual(converted.getBase(), "AAPL")
        converted.setBase("OTHER")
        self.assertEqual(ticker.symbol, "AAPL")
        return


class RegistryTests(unittest.TestCase):
    def test_register_and_lookup_share_one_identity(self):
        registry = TickerRegistry()
        ticker = registry.register(Ticker("aapl", SecurityType.STOCK))
        # History, positions and order code can all look up the same record.
        history = registry.get(BaseString(" AAPL "))
        position = registry.get("aapl")
        order = registry.get(ticker)
        self.assertIs(history, ticker)
        self.assertIs(position, ticker)
        self.assertIs(order, ticker)
        self.assertEqual(registry.size(), 1)
        return

    def test_duplicate_does_not_replace_record(self):
        registry = TickerRegistry()
        original = registry.register(Ticker("SPY", SecurityType.ETF))
        duplicate = registry.register(Ticker(" spy ", SecurityType.ETF))
        self.assertIs(original, duplicate)
        self.assertEqual(registry.size(), 1)
        return

    def test_metadata_update_requires_explicit_replace(self):
        registry = TickerRegistry()
        original = registry.get_or_create("AAPL")
        replacement = Ticker("aapl", SecurityType.STOCK, name="Example")
        with self.assertRaises(ValueError):
            registry.register(replacement)
        self.assertIs(registry.get("AAPL"), original)
        result = registry.register(replacement, replace=True)
        self.assertIs(registry.get("AAPL"), result)
        self.assertIs(original.security_type, SecurityType.UNKNOWN)
        self.assertIs(result.security_type, SecurityType.STOCK)
        self.assertEqual(registry.size(), 1)
        return

    def test_sorted_universe_and_independent_registries(self):
        registry = TickerRegistry()
        other = TickerRegistry()
        for symbol in ["msft", " aapl ", "MSFT", "SPY"]:
            registry.get_or_create(symbol)
        self.assertEqual(registry.symbols(), ["AAPL", "MSFT", "SPY"])
        self.assertEqual([x.symbol for x in registry.list_tickers()], registry.symbols())
        self.assertIsNone(other.get("MSFT"))
        self.assertEqual(other.size(), 0)
        return

    def test_missing_lookup_and_invalid_registration(self):
        registry = TickerRegistry()
        self.assertIsNone(registry.get("AAPL"))
        with self.assertRaises(ValueError):
            registry.get("")
        with self.assertRaises(TypeError):
            registry.register("AAPL")
        return


class PolicyTests(unittest.TestCase):
    def test_identity_and_eligibility_are_independent(self):
        registry = TickerRegistry()
        option = registry.register(Ticker("AAPL250117C00150000", SecurityType.OPTION))
        policy = TickerPolicy()
        self.assertIs(registry.get(option.symbol), option)
        self.assertFalse(policy.can_fetch_market_data(option))
        self.assertFalse(policy.can_include_in_screener(option))
        return

    def test_explicit_security_types_and_exclusions(self):
        policy = TickerPolicy(excluded_symbols={" xyz "})
        stock = Ticker("ABC", SecurityType.STOCK)
        etf = Ticker("SPY", SecurityType.ETF)
        excluded = Ticker("XYZ", SecurityType.STOCK)
        self.assertTrue(policy.can_fetch_market_data(stock))
        self.assertTrue(policy.can_include_in_screener(stock))
        self.assertTrue(policy.can_fetch_market_data(etf))
        self.assertFalse(policy.can_include_in_screener(etf))
        self.assertFalse(policy.can_fetch_market_data(excluded))
        self.assertFalse(policy.can_fetch_market_data(Ticker("UNKNOWN")))
        return

    def test_policy_configuration_is_copied_and_validated(self):
        types = {SecurityType.OPTION}
        exclusions = {"ABC"}
        policy = TickerPolicy(market_data_types=types, excluded_symbols=exclusions)
        types.clear()
        exclusions.clear()
        self.assertTrue(policy.can_fetch_market_data(Ticker("ABC270115C00150000", SecurityType.OPTION)))
        self.assertEqual(policy.excluded_symbols, frozenset({"ABC"}))
        with self.assertRaises(TypeError):
            TickerPolicy(market_data_types={"stock"})
        with self.assertRaises(TypeError):
            TickerPolicy(excluded_symbols="ABC")
        return

    def test_modules_import_without_legacy_or_network_modules(self):
        code = """
import sys
from importlib.abc import MetaPathFinder
class BlockOthers(MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if (fullname.split('.')[0] in ('tp', 'common_include', 'redis', 'yfinance')
            or fullname == 'base_lib.core.files_include'):
            raise AssertionError('Unexpected import: ' + fullname)
        return None
sys.meta_path.insert(0, BlockOthers())
from ts.core.ticker import Ticker
from ts.core.ticker_registry import TickerRegistry
from ts.core.ticker_policy import TickerPolicy
assert TickerRegistry().get_or_create(' aapl ').symbol == 'AAPL'
assert not TickerPolicy().can_fetch_market_data(Ticker('AAPL'))
"""
        result = subprocess.run([sys.executable, "-c", code], cwd=ROOT,
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return


class ArchitectureTests(unittest.TestCase):
    def test_ts_has_no_static_legacy_imports(self):
        for path in (ROOT / "ts").rglob("*.py"):
            with self.subTest(module=path.name):
                tree = ast.parse(path.read_text(encoding="utf-8-sig"))
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        names = [alias.name for alias in node.names]
                    elif isinstance(node, ast.ImportFrom):
                        names = [node.module or ""]
                    else:
                        continue
                    for name in names:
                        self.assertNotIn(name.split(".")[0], ("tp", "common_include"))
                        self.assertNotEqual(name, "base_lib.core.files_include")
        return

    def test_ts_import_graph_has_no_circular_imports(self):
        report = check_dependencies(ROOT / "ts", package_name="ts")
        self.assertTrue(report.is_valid, report.errors)
        self.assertEqual(report.warnings, [])
        return

    def test_package_initializers_do_not_import_third_party_packages(self):
        code = """
import sys
import ts
import ts.core
assert 'pandas' not in sys.modules
assert 'base_lib' not in sys.modules
assert 'ts.core.ticker' not in sys.modules
"""
        result = subprocess.run([sys.executable, "-S", "-c", code], cwd=ROOT,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return


class ModuleDemoTests(unittest.TestCase):
    def test_demos_run_as_modules(self):
        for name, expected in (
            ("ticker", "Security type: unknown"),
            ("ticker_registry", "Same object: True"),
            ("ticker_policy", "Market data eligible: AAPL True"),
        ):
            with self.subTest(module=name):
                result = subprocess.run(
                    [sys.executable, "-m", "ts.core." + name], cwd=ROOT,
                    capture_output=True, text=True, timeout=60
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn(expected, result.stdout)
        return

    def test_importing_modules_does_not_run_demos(self):
        code = """
import ts.core.ticker
import ts.core.ticker_registry
import ts.core.ticker_policy
"""
        result = subprocess.run([sys.executable, "-c", code], cwd=ROOT,
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout, "")
        return


if __name__ == "__main__":
    unittest.main()
