"""Yahoo adapter tests with injected info records and mocked yfinance API."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import subprocess
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from test_ts_market_data_1b2 import MemoryRedis
from ts.core.ticker import SecurityType, Ticker
from ts.market.market_data_provider import MarketDataProviderError
from ts.market.market_data_service import MarketDataService, RefreshStatus
from ts.market.redis_market_data_repository import RedisMarketDataRepository
from ts.market.yahoo_finance_provider import YahooFinanceProvider, YahooRateLimitError, _load_yahoo_info
from ts.reference.ticker_reference_provider import TickerReference

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 1, 2, 12, tzinfo=timezone.utc)
OBSERVED = NOW - timedelta(minutes=15)


def example_info():
    """Synthetic values shaped like the existing TP Yahoo examples."""
    result = {
        "symbol": "AAPL", "quoteType": "EQUITY", "longName": "Example Company",
        "exchange": "NMS", "currency": "USD",
        "regularMarketPrice": 90, "currentPrice": 91,
        "regularMarketPreviousClose": 100, "previousClose": 99,
        "regularMarketOpen": 95, "regularMarketDayHigh": 105,
        "regularMarketDayLow": 88, "regularMarketVolume": 200,
        "averageVolume": 100, "bid": 89, "ask": 91,
        "fiftyTwoWeekHigh": 120, "fiftyTwoWeekLow": 75,
        "fiftyDayAverage": 95, "twoHundredDayAverage": 100,
        "regularMarketTime": int(OBSERVED.timestamp()),
        "trailingPE": 15, "forwardPE": 14, "pegRatio": 1.2, "trailingPegRatio": 1.3,
        "trailingAnnualDividendYield": .02, "dividendYield": 999,
        "returnOnEquity": .15, "debtToEquity": 75.5, "marketCap": "9007199254740993",
        "beta": 1.1, "profitMargins": .12, "operatingMargins": .2,
        "revenueGrowth": .05, "earningsGrowth": -.1, "bookValue": 7.5,
        "sector": "Technology", "industry": "Example Industry",
    }
    return result


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.info = example_info()
        self.loader = Mock(return_value=self.info)
        self.tick = 100.0
        self.provider = YahooFinanceProvider(
            info_loader=self.loader, clock=lambda: NOW,
            monotonic_clock=lambda: self.tick, rate_limit_cooldown_seconds=30, info_reuse_seconds=0)
        self.ticker = Ticker("AAPL", SecurityType.STOCK, currency="USD")
        return

    def test_reference_lookup_unknown_and_provenance(self):
        reference = self.provider.fetch_reference(Ticker(" aapl "))
        self.assertIsInstance(reference, TickerReference)
        self.assertIs(reference.ticker.security_type, SecurityType.STOCK)
        self.assertEqual(reference.ticker.name, "Example Company")
        self.assertEqual(reference.ticker.exchange, "NMS")
        self.assertEqual(reference.ticker.currency, "USD")
        self.assertEqual(reference.source, "yahoo-finance")
        self.assertEqual(reference.verified_at, NOW)
        self.loader.assert_called_once_with("AAPL")
        return

    def test_reference_lookup_security_types(self):
        for yahoo, expected in (("ETF", SecurityType.ETF), ("MUTUALFUND", SecurityType.MUTUAL_FUND),
                                ("OPTION", SecurityType.OPTION), ("INDEX", SecurityType.INDEX),
                                ("CRYPTOCURRENCY", SecurityType.OTHER)):
            self.info["quoteType"] = yahoo
            with self.subTest(quote_type=yahoo):
                reference = self.provider.fetch_reference(Ticker("AAPL"))
                self.assertIs(reference.ticker.security_type, expected)
        self.info["quoteType"] = "UNRECOGNIZED"
        self.assertIsNone(self.provider.fetch_reference(Ticker("AAPL")))
        return

    def test_quote_regular_market_mapping(self):
        result = self.provider.fetch_quote(self.ticker)
        self.assertEqual(result.symbol, "AAPL")
        self.assertEqual(result.source, self.provider.name)
        self.assertEqual(result.fetched_at, NOW)
        self.assertEqual(result.as_of, OBSERVED)
        self.assertEqual(result.price, 90)
        self.assertEqual(result.previous_close, 100)
        self.assertEqual(result.open_price, 95)
        self.assertEqual(result.day_high, 105)
        self.assertEqual(result.day_low, 88)
        self.assertEqual(result.volume, 200)
        self.assertEqual(result.average_volume, 100)
        self.assertEqual(result.high_52_week, 120)
        self.assertEqual(result.low_52_week, 75)
        self.assertEqual(result.average_50_day, 95)
        self.assertEqual(result.average_200_day, 100)
        self.assertEqual(result.bid, 89)
        self.assertEqual(result.ask, 91)
        self.assertEqual(result.currency, "USD")
        self.assertEqual(result.day_change_pct(), -10)
        return

    def test_current_price_alternative_never_previous_close(self):
        self.info.pop("regularMarketPrice")
        result = self.provider.fetch_quote(self.ticker)
        self.assertEqual(result.price, 91)
        self.assertIsNone(result.as_of)
        self.info.pop("currentPrice")
        self.assertIsNone(self.provider.fetch_quote(self.ticker))
        return

    def test_missing_nan_and_zero_handling(self):
        self.info.update(regularMarketPrice=0, regularMarketVolume="0", bid=float("nan"),
                         ask=True, averageVolume="2.5", regularMarketDayHigh=-1,
                         regularMarketDayLow="N/A")
        quote = self.provider.fetch_quote(self.ticker)
        self.assertEqual(quote.price, 0)
        self.assertEqual(quote.volume, 0)
        self.assertIsNone(quote.bid)
        self.assertIsNone(quote.ask)
        self.assertIsNone(quote.average_volume)
        self.assertIsNone(quote.day_high)
        self.assertIsNone(quote.day_low)
        return

    def test_inverted_ranges_are_omitted(self):
        self.info.update(regularMarketDayLow=200, fiftyTwoWeekLow=200)
        result = self.provider.fetch_quote(self.ticker)
        self.assertIsNone(result.day_low)
        self.assertIsNone(result.day_high)
        self.assertIsNone(result.low_52_week)
        self.assertIsNone(result.high_52_week)
        return

    def test_bad_or_future_timestamp(self):
        for value in (None, "N/A", int(OBSERVED.timestamp()*1000), 0):
            self.info["regularMarketTime"] = value
            self.assertIsNone(self.provider.fetch_quote(self.ticker).as_of)
        self.info["regularMarketTime"] = int((NOW + timedelta(minutes=1)).timestamp())
        with self.assertRaises(MarketDataProviderError):
            self.provider.fetch_quote(self.ticker)
        return

    def test_fundamentals_unit_mapping_and_large_integer(self):
        result = self.provider.fetch_fundamentals(self.ticker)
        self.assertEqual(result.trailing_pe, 15)
        self.assertEqual(result.forward_pe, 14)
        self.assertEqual(result.peg_ratio, 1.2)
        self.assertEqual(result.trailing_peg_ratio, 1.3)
        self.assertEqual(result.dividend_yield_pct, 2)
        self.assertEqual(result.return_on_equity_pct, 15)
        self.assertAlmostEqual(result.debt_to_equity, .755)
        self.assertEqual(result.market_cap, 9007199254740993)
        self.assertEqual(result.beta, 1.1)
        self.assertEqual(result.profit_margin_pct, 12)
        self.assertEqual(result.operating_margin_pct, 20)
        self.assertEqual(result.revenue_growth_pct, 5)
        self.assertEqual(result.earnings_growth_pct, -10)
        self.assertEqual(result.book_value_per_share, 7.5)
        self.assertEqual(result.sector, "Technology")
        self.assertEqual(result.industry, "Example Industry")
        self.assertIsNone(result.as_of)
        return

    def test_ambiguous_dividend_yield_not_guessed(self):
        self.info.pop("trailingAnnualDividendYield")
        self.assertIsNone(self.provider.fetch_fundamentals(self.ticker).dividend_yield_pct)
        self.info["trailingAnnualDividendYield"] = 0
        self.assertEqual(self.provider.fetch_fundamentals(self.ticker).dividend_yield_pct, 0)
        return

    def test_unsupported_no_network(self):
        for kind in (SecurityType.UNKNOWN, SecurityType.OPTION, SecurityType.MUTUAL_FUND,
                     SecurityType.CASH, SecurityType.INDEX, SecurityType.OTHER):
            ticker = Ticker("ABC", kind)
            self.assertIsNone(self.provider.fetch_quote(ticker))
            self.assertIsNone(self.provider.fetch_fundamentals(ticker))
        self.assertIsNone(self.provider.fetch_fundamentals(Ticker("SPY", SecurityType.ETF)))
        self.loader.assert_not_called()
        self.assertTrue(self.provider.supports_quote(Ticker("SPY", SecurityType.ETF)))
        return

    def test_identity_and_classification_mismatch(self):
        for changes in ({"symbol": "MSFT"}, {"quoteType": "ETF"}, {"currency": "EUR"}):
            self.loader.return_value = dict(example_info(), **changes)
            with self.subTest(changes=changes), self.assertRaises(MarketDataProviderError):
                self.provider.fetch_quote(self.ticker)
        return

    def test_aliases_explicit_and_canonical(self):
        aliases = {"brk.b": "brk-b"}
        self.loader.return_value = dict(example_info(), symbol="BRK-B")
        provider = YahooFinanceProvider(info_loader=self.loader, symbol_aliases=aliases, clock=lambda: NOW)
        aliases["brk.b"] = "BAD"
        ticker = Ticker("BRK.B", SecurityType.STOCK)
        result = provider.fetch_quote(ticker)
        self.assertEqual(result.symbol, "BRK.B")
        self.loader.assert_called_once_with("BRK-B")
        self.assertEqual(provider.fetch_reference(ticker).ticker.symbol, "BRK.B")
        return

    def test_pence_not_conflated_with_pounds(self):
        self.info["currency"] = "GBp"
        ticker = Ticker("AAPL", SecurityType.STOCK)
        self.assertEqual(self.provider.fetch_quote(ticker).currency, "GBX")
        self.assertEqual(self.provider.fetch_reference(ticker).ticker.currency, "GBX")
        with self.assertRaises(MarketDataProviderError):
            self.provider.fetch_quote(Ticker("AAPL", SecurityType.STOCK, currency="GBP"))
        return

    def test_no_data_and_missing_identity(self):
        for payload in (None, {}, {"regularMarketPrice": 90}, {"symbol": "AAPL", "currency": "USD"}):
            self.loader.return_value = payload
            self.assertIsNone(self.provider.fetch_quote(self.ticker))
            self.assertIsNone(self.provider.fetch_fundamentals(self.ticker))
        self.loader.return_value = []
        with self.assertRaises(MarketDataProviderError):
            self.provider.fetch_quote(self.ticker)
        return

    def test_rate_limit_cooldown_blocks_all_later_component_requests(self):
        self.loader.side_effect = YahooRateLimitError("rate limit")
        with self.assertRaises(YahooRateLimitError):
            self.provider.fetch_quote(self.ticker)
        self.loader.side_effect = None
        with self.assertRaises(YahooRateLimitError):
            self.provider.fetch_fundamentals(self.ticker)
        self.assertEqual(self.loader.call_count, 1)
        self.tick += 30
        result = self.provider.fetch_quote(self.ticker)
        self.assertEqual(result.price, 90)
        self.assertEqual(self.loader.call_count, 2)
        return

    def test_transport_error_sanitized_and_unexpected_bug_propagates(self):
        self.loader.side_effect = TimeoutError("secret URL")
        with self.assertRaises(MarketDataProviderError) as caught:
            self.provider.fetch_quote(self.ticker)
        self.assertNotIn("secret", str(caught.exception))
        self.loader.side_effect = RuntimeError("programming error")
        with self.assertRaises(RuntimeError):
            self.provider.fetch_quote(self.ticker)
        return

    def test_service_integration_cache_and_rate_limit(self):
        client = MemoryRedis()
        repository = RedisMarketDataRepository(client)
        service = MarketDataService(self.provider, repository, clock=lambda: NOW)
        first = service.get_market_data(self.ticker)
        second = service.get_market_data(self.ticker)
        self.assertEqual(first.market_data.price, 90)
        self.assertEqual(first.quote_result.status, RefreshStatus.REFRESHED)
        self.assertEqual(second.quote_result.status, RefreshStatus.CACHE_HIT)
        self.assertEqual(second.fundamentals_result.status, RefreshStatus.CACHE_HIT)
        self.assertEqual(self.loader.call_count, 2)
        self.loader.side_effect = YahooRateLimitError("rate limit")
        failure = service.get_market_data(self.ticker, force=True)
        self.assertEqual(failure.quote_result.status, RefreshStatus.PROVIDER_ERROR)
        self.assertEqual(failure.fundamentals_result.status, RefreshStatus.PROVIDER_ERROR)
        self.assertIsNone(failure.market_data.quote)
        self.assertEqual(self.loader.call_count, 3)
        self.assertEqual(repository.get_quote(self.ticker).price, 90)
        return


class LoaderTests(unittest.TestCase):
    def setUp(self):
        class YFException(Exception): pass
        class YFRateLimitError(YFException): pass
        class YFTickerMissingError(YFException): pass
        self.yf = ModuleType("yfinance")
        self.yf.exceptions = SimpleNamespace(YFException=YFException,
                                             YFRateLimitError=YFRateLimitError,
                                             YFTickerMissingError=YFTickerMissingError)
        self.yf.Ticker = Mock()
        self.get_info = self.yf.Ticker.return_value.get_info
        self.patcher = patch.dict(sys.modules, {"yfinance": self.yf})
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        return

    def test_uses_public_ticker_get_info(self):
        self.get_info.return_value = example_info()
        result = _load_yahoo_info("AAPL")
        self.yf.Ticker.assert_called_once_with("AAPL")
        self.get_info.assert_called_once_with()
        self.assertEqual(result["symbol"], "AAPL")
        return

    def test_invalid_isin_constructor_is_symbol_local(self):
        symbol = "AAL261231C13"
        self.yf.Ticker.side_effect = ValueError(f"Invalid ISIN number: {symbol}")
        self.assertIsNone(_load_yahoo_info(symbol))
        self.get_info.assert_not_called()
        return

    def test_unexpected_value_error_still_propagates(self):
        self.yf.Ticker.side_effect = ValueError("unrelated failure")
        with self.assertRaisesRegex(ValueError, "unrelated failure"):
            _load_yahoo_info("AAPL")
        self.yf.Ticker.side_effect = None
        self.get_info.side_effect = ValueError("Invalid ISIN number: AAPL")
        with self.assertRaisesRegex(ValueError, "Invalid ISIN"):
            _load_yahoo_info("AAPL")
        return

    def test_classification_continues_after_rejected_option_identifier(self):
        from test_ts_redis_ticker_1b1 import FakeRedis
        from ts.reference.redis_ticker_repository import RedisTickerRepository
        from ts.reference.ticker_universe import TickerUniverse
        from ts.reference.ticker_universe_service import TickerUniverseService, ReferenceStatus

        symbol = "AAL261231C13"
        def construct(value):
            if value == symbol:
                raise ValueError(f"Invalid ISIN number: {symbol}")
            result = Mock()
            result.get_info.return_value = dict(example_info(), symbol=value)
            return result

        self.yf.Ticker.side_effect = construct
        master = RedisTickerRepository(FakeRedis())
        service = TickerUniverseService(master, YahooFinanceProvider(clock=lambda: NOW))
        result = service.sync_security_master(TickerUniverse({"mine": [symbol, "AAPL"]}),
                                              reference_limit=2)
        self.assertEqual(result.reference_attempts, 2)
        self.assertEqual(result.symbols_with_status(ReferenceStatus.NO_DATA), [symbol])
        self.assertEqual(result.symbols_with_status(ReferenceStatus.RESOLVED), ["AAPL"])
        self.assertIs(master.get(symbol).security_type, SecurityType.UNKNOWN)
        self.assertIs(master.get("AAPL").security_type, SecurityType.STOCK)
        return

    def test_yfinance_rate_limit_and_missing_errors(self):
        self.get_info.side_effect = self.yf.exceptions.YFRateLimitError("secret")
        with self.assertRaises(YahooRateLimitError) as caught:
            _load_yahoo_info("AAPL")
        self.assertNotIn("secret", str(caught.exception))
        self.get_info.side_effect = self.yf.exceptions.YFTickerMissingError("maybe missing")
        self.assertIsNone(_load_yahoo_info("AAPL"))
        return

    def test_http_429_and_external_errors(self):
        error = OSError("secret")
        error.response = SimpleNamespace(status_code=429)
        self.get_info.side_effect = error
        with self.assertRaises(YahooRateLimitError):
            _load_yahoo_info("AAPL")
        self.get_info.side_effect = self.yf.exceptions.YFException("secret")
        with self.assertRaises(MarketDataProviderError) as caught:
            _load_yahoo_info("AAPL")
        self.assertNotIn("secret", str(caught.exception))
        return


class DemoTests(unittest.TestCase):
    def test_offline_without_yfinance_import(self):
        code = """
import sys
from importlib.abc import MetaPathFinder
class Block(MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in ('redis', 'yfinance', 'tp', 'common_include'):
            raise AssertionError(fullname)
        return None
sys.meta_path.insert(0, Block())
from ts.market.yahoo_finance_provider import main
main([])
"""
        result = subprocess.run([sys.executable, "-c", code], cwd=ROOT,
                                capture_output=True, text=True, timeout=45)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("OFFLINE synthetic demonstration", result.stdout)
        self.assertIn("Trailing PE: 15.0", result.stdout)
        return

    def test_reference_main(self):
        result = subprocess.run([sys.executable, "-m", "ts.reference.ticker_reference_provider"],
                                cwd=ROOT, capture_output=True, text=True, timeout=45)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Synthetic reference", result.stdout)
        return


if __name__ == "__main__":
    unittest.main()
