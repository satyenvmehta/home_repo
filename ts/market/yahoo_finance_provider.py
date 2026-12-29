"""Yahoo Finance adapter. No yfinance import or external calls until requested."""

import argparse
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
import json
import math
import time
from types import MappingProxyType

from base_lib.common import std as S
from ts.core.ticker import SecurityType, Ticker, normalize_symbol
from ts.market.market_data import QuoteData, FundamentalsData
from ts.market.market_data_provider import MarketDataProvider, MarketDataProviderError
from ts.reference.ticker_reference_provider import TickerReference


class YahooRateLimitError(MarketDataProviderError):
    """Rate limited by Yahoo, or this provider instance is cooling down."""


def utc_now() -> S.datetime:
    result = S.datetime.now(S.timezone.utc)
    return result


def _load_yahoo_info(symbol: str) -> S.Optional[Mapping]:
    """Only production I/O boundary. Use public yfinance.Ticker.get_info()."""
    try:
        import yfinance as yf
        from yfinance import exceptions as yf_errors
    except ImportError:
        raise MarketDataProviderError("yfinance or one of its dependencies is missing") from None

    try:
        try:
            ticker = yf.Ticker(symbol)
        except ValueError as exc:
            # yfinance can interpret a 12-character local option identifier
            # as an ISIN. Its specific validation error is symbol-local,
            # not a provider outage. Do not infer or rewrite security identity.
            if str(exc) == f"Invalid ISIN number: {symbol}":
                return None
            raise
        result = ticker.get_info()
    except yf_errors.YFRateLimitError:
        raise YahooRateLimitError("Yahoo Finance rate limit; wait before retrying") from None
    except yf_errors.YFTickerMissingError:
        # This is not proof the security is delisted.
        return None
    except yf_errors.YFException:
        raise MarketDataProviderError("Yahoo Finance could not retrieve ticker information") from None
    except (OSError, json.JSONDecodeError) as exc:
        # requests and curl_cffi transport failures are OSError subclasses.
        response = getattr(exc, "response", None)
        if getattr(response, "status_code", None) == 429:
            raise YahooRateLimitError("Yahoo Finance rate limit; wait before retrying") from None
        raise MarketDataProviderError("Yahoo Finance transport or response error") from None
    return result


def _decimal(value):
    """Parse known scalar representations; reject booleans and non-finite values."""
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        return None
    try:
        result = Decimal(str(value).strip())
        if not result.is_finite():
            return None
    except (InvalidOperation, ValueError):
        return None
    return result


def _number(value, *, integer=False, nonnegative=False):
    parsed = _decimal(value)
    if parsed is None or (nonnegative and parsed < 0):
        return None
    if integer:
        # Reject fractional numbers, and unreasonably large count fields.
        if parsed != parsed.to_integral_value() or abs(parsed) > Decimal("1e30"):
            return None
        result = int(parsed)
    else:
        result = float(parsed)
        if not math.isfinite(result):
            return None
    return result


def _pick(info: Mapping, *keys, integer=False, nonnegative=False):
    """Use the first valid field, including an actual reported zero."""
    result = None
    for key in keys:
        result = _number(info.get(key), integer=integer, nonnegative=nonnegative)
        if result is not None:
            break
    return result


def _scaled(value, factor: float, *, nonnegative=False):
    result = _number(value, nonnegative=nonnegative)
    if result is not None:
        result = result * factor
        if not math.isfinite(result):
            result = None
    return result


def _text(value) -> S.Optional[str]:
    result = None
    if isinstance(value, str):
        value = value.strip()
        if value and value.casefold() not in ("none", "nan", "n/a", "null"):
            result = value
    return result


def _currency(value) -> S.Optional[str]:
    text = _text(value)
    # Yahoo's GBp is pence, not pounds. Preserve the distinction as GBX.
    result = "GBX" if text == "GBp" else text.upper() if text is not None else None
    return result


def _observed_at(value, fetched_at: S.datetime) -> S.Optional[S.datetime]:
    """Yahoo regularMarketTime is Unix seconds, not milliseconds."""
    epoch = _number(value, nonnegative=True)
    if epoch is None or epoch == 0:
        return None
    try:
        result = S.datetime.fromtimestamp(epoch, tz=S.timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None
    if result > fetched_at:
        raise MarketDataProviderError("Yahoo reported a future regular-market timestamp")
    return result


@S.dataclass
class YahooFinanceProvider(MarketDataProvider):
    """Map Yahoo info into TS models; use configured aliases only.

    Reference lookup is a separate operation and never writes the master.
    Holds an instance-local cooldown following a recognized rate limit.
    No automatic retry or background scheduling.
    """

    info_loader: S.Callable[[str], S.Optional[Mapping]] = _load_yahoo_info
    symbol_aliases: S.Mapping[str, str] = S.field(default_factory=dict)
    clock: S.Callable[[], S.datetime] = utc_now
    monotonic_clock: S.Callable[[], float] = time.monotonic
    rate_limit_cooldown_seconds: float = 60.0
    _blocked_until: float = S.field(default=0.0, init=False, repr=False)

    def __post_init__(self):
        if not isinstance(self.symbol_aliases, Mapping):
            raise TypeError("symbol_aliases must be a mapping")
        aliases = {}
        for original, yahoo in self.symbol_aliases.items():
            key = normalize_symbol(original)
            value = normalize_symbol(yahoo)
            if key in aliases and aliases[key] != value:
                raise ValueError("Conflicting normalized symbol aliases")
            aliases[key] = value
        self.symbol_aliases = MappingProxyType(aliases)
        duration = self.rate_limit_cooldown_seconds
        if type(duration) not in (int, float) or not 0 < duration < float("inf"):
            raise ValueError("Cooldown must be a positive finite duration")
        return

    @property
    def name(self) -> str:
        result = "yahoo-finance"
        return result

    def supports_quote(self, ticker: Ticker) -> bool:
        result = ticker.security_type in (SecurityType.STOCK, SecurityType.ETF)
        return result

    def supports_fundamentals(self, ticker: Ticker) -> bool:
        result = ticker.security_type is SecurityType.STOCK
        return result

    def yahoo_symbol(self, ticker: Ticker) -> str:
        if not isinstance(ticker, Ticker):
            raise TypeError("ticker must be a Ticker")
        result = self.symbol_aliases.get(ticker.symbol, ticker.symbol)
        return result

    def _security_type(self, info: Mapping) -> SecurityType:
        value = _text(info.get("quoteType"))
        types = {
            "EQUITY": SecurityType.STOCK, "ETF": SecurityType.ETF,
            "MUTUALFUND": SecurityType.MUTUAL_FUND, "OPTION": SecurityType.OPTION,
            "INDEX": SecurityType.INDEX, "CURRENCY": SecurityType.OTHER,
            "CRYPTOCURRENCY": SecurityType.OTHER, "FUTURE": SecurityType.OTHER,
        }
        result = types.get(value.upper(), SecurityType.UNKNOWN) if value is not None else SecurityType.UNKNOWN
        return result

    def _read_info(self, ticker: Ticker):
        symbol = self.yahoo_symbol(ticker)
        if self.monotonic_clock() < self._blocked_until:
            raise YahooRateLimitError("Yahoo Finance cooldown active; no request sent")
        try:
            info = self.info_loader(symbol)
        except YahooRateLimitError:
            self._blocked_until = self.monotonic_clock() + self.rate_limit_cooldown_seconds
            raise
        except (TimeoutError, ConnectionError):
            raise MarketDataProviderError("Yahoo Finance connection or timeout error") from None
        if info is None:
            return None
        if not isinstance(info, Mapping):
            raise MarketDataProviderError("Yahoo Finance returned an invalid info response")
        if not info:
            return None

        # Do not accept another security's data or infer identity from the request.
        reported = _text(info.get("symbol"))
        if reported is None:
            # Yahoo may return an info-only placeholder for unavailable symbols.
            return None
        try:
            canonical = normalize_symbol(reported)
        except (ValueError, TypeError):
            raise MarketDataProviderError("Yahoo Finance returned an invalid symbol") from None
        if canonical != symbol:
            raise MarketDataProviderError("Yahoo Finance returned a different symbol")

        classification = self._security_type(info)
        if (ticker.security_type is not SecurityType.UNKNOWN
                and classification is not SecurityType.UNKNOWN
                and classification is not ticker.security_type):
            raise MarketDataProviderError("Yahoo security classification differs from Security Master")
        currency = _currency(info.get("currency"))
        if ticker.currency is not None and currency is not None and ticker.currency != currency:
            raise MarketDataProviderError("Yahoo currency differs from Security Master")
        now = self.clock()
        if not isinstance(now, S.datetime) or now.utcoffset() is None:
            raise ValueError("Provider clock must return a timezone-aware datetime")
        fetched_at = now.astimezone(S.timezone.utc)
        result = (info, fetched_at)
        return result

    def fetch_reference(self, ticker: Ticker) -> S.Optional[TickerReference]:
        """Resolve even an UNKNOWN ticker without changing existing master data."""
        payload = self._read_info(ticker)
        if payload is None:
            return None
        info, fetched_at = payload
        security_type = self._security_type(info)
        if security_type is SecurityType.UNKNOWN:
            return None
        resolved = Ticker(
            ticker.symbol, security_type,
            name=_text(info.get("longName")) or _text(info.get("shortName")),
            exchange=_text(info.get("exchange")),
            currency=_currency(info.get("currency")),
        )
        result = TickerReference(resolved, self.name, fetched_at)
        return result

    def fetch_quote(self, ticker: Ticker) -> S.Optional[QuoteData]:
        if not self.supports_quote(ticker):
            return None
        payload = self._read_info(ticker)
        if payload is None:
            return None
        info, fetched_at = payload

        # Prefer regular-session last price. currentPrice is a last-price
        # alternative, not previous close or bid/ask. Its observation time
        # is unknown unless Yahoo supplied regularMarketPrice.
        regular_price = _pick(info, "regularMarketPrice", nonnegative=True)
        price = regular_price
        if price is None:
            price = _pick(info, "currentPrice", nonnegative=True)
        if price is None:
            return None
        as_of = _observed_at(info.get("regularMarketTime"), fetched_at) if regular_price is not None else None
        low = _pick(info, "regularMarketDayLow", "dayLow", nonnegative=True)
        high = _pick(info, "regularMarketDayHigh", "dayHigh", nonnegative=True)
        if low is not None and high is not None and low > high:
            low = high = None
        low_52 = _pick(info, "fiftyTwoWeekLow", nonnegative=True)
        high_52 = _pick(info, "fiftyTwoWeekHigh", nonnegative=True)
        if low_52 is not None and high_52 is not None and low_52 > high_52:
            low_52 = high_52 = None

        result = QuoteData(
            ticker.symbol, self.name, fetched_at, as_of=as_of,
            price=price,
            previous_close=_pick(info, "regularMarketPreviousClose", "previousClose", nonnegative=True),
            open_price=_pick(info, "regularMarketOpen", "open", nonnegative=True),
            day_high=high, day_low=low,
            bid=_pick(info, "bid", nonnegative=True), ask=_pick(info, "ask", nonnegative=True),
            volume=_pick(info, "regularMarketVolume", "volume", integer=True, nonnegative=True),
            average_volume=_pick(info, "averageVolume", "averageDailyVolume3Month", integer=True, nonnegative=True),
            high_52_week=high_52, low_52_week=low_52,
            average_50_day=_pick(info, "fiftyDayAverage", nonnegative=True),
            average_200_day=_pick(info, "twoHundredDayAverage", nonnegative=True),
            currency=_currency(info.get("currency")),
        )
        return result

    def fetch_fundamentals(self, ticker: Ticker) -> S.Optional[FundamentalsData]:
        if not self.supports_fundamentals(ticker):
            return None
        payload = self._read_info(ticker)
        if payload is None:
            return None
        info, fetched_at = payload
        values = dict(
            trailing_pe=_pick(info, "trailingPE"),
            forward_pe=_pick(info, "forwardPE"),
            peg_ratio=_pick(info, "pegRatio"),
            trailing_peg_ratio=_pick(info, "trailingPegRatio"),
            # Explicit trailing annual yield fraction -> percentage points.
            # Avoid dividendYield, whose presentation has varied by version.
            dividend_yield_pct=_scaled(info.get("trailingAnnualDividendYield"), 100, nonnegative=True),
            return_on_equity_pct=_scaled(info.get("returnOnEquity"), 100),
            debt_to_equity=_scaled(info.get("debtToEquity"), 0.01),
            market_cap=_pick(info, "marketCap", integer=True, nonnegative=True),
            beta=_pick(info, "beta"),
            profit_margin_pct=_scaled(info.get("profitMargins"), 100),
            operating_margin_pct=_scaled(info.get("operatingMargins"), 100),
            revenue_growth_pct=_scaled(info.get("revenueGrowth"), 100),
            earnings_growth_pct=_scaled(info.get("earningsGrowth"), 100),
            book_value_per_share=_pick(info, "bookValue"),
            sector=_text(info.get("sector")),
            industry=_text(info.get("industry")),
        )
        if not any(value is not None for value in values.values()):
            return None
        # A single info response has several different fundamental periods.
        result = FundamentalsData(ticker.symbol, self.name, fetched_at, **values)
        return result


def main(argv: S.Optional[list[str]] = None):
    """Offline by default. Explicit --live sends only the chosen symbol to Yahoo."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", metavar="SYMBOL", help="Explicitly request a real Yahoo symbol")
    parser.add_argument("--fundamentals", action="store_true", help="Also retrieve fundamentals")
    parser.add_argument("--yahoo-symbol", help="Explicit provider alias for --live")
    args = parser.parse_args(argv)
    if args.live is None and args.yahoo_symbol is not None:
        parser.error("--yahoo-symbol requires --live")
    if args.live is None:
        sample = {"symbol": "TS-DEMO", "quoteType": "EQUITY", "regularMarketPrice": 90.0,
                  "regularMarketPreviousClose": 100.0, "trailingPE": 15.0,
                  "trailingAnnualDividendYield": 0.02, "currency": "USD"}
        provider = YahooFinanceProvider(info_loader=lambda symbol: sample)
        ticker = Ticker("TS-DEMO")
        print("OFFLINE synthetic demonstration; not live Yahoo data")
    else:
        ticker = Ticker(args.live)
        aliases = {ticker.symbol: args.yahoo_symbol} if args.yahoo_symbol else {}
        provider = YahooFinanceProvider(symbol_aliases=aliases)
        print("Explicit Yahoo Finance lookup:", provider.yahoo_symbol(ticker))

    try:
        reference = provider.fetch_reference(ticker)
        if reference is None:
            print("No verified reference information; ticker remains unclassified.")
            return
        ticker = reference.ticker
        print("Reference:", ticker.symbol, ticker.security_type.value, ticker.name)
        if provider.supports_quote(ticker):
            quote = provider.fetch_quote(ticker)
            if quote is not None:
                print("Price:", quote.price, "Currency:", quote.currency)
                print("Observation time (UTC):", quote.as_of)
                print("Retrieved at (UTC):", quote.fetched_at)
            else:
                print("No usable quote available.")
        else:
            print("Quote retrieval not supported for this security type.")
        if args.fundamentals or args.live is None:
            if provider.supports_fundamentals(ticker):
                fundamentals = provider.fetch_fundamentals(ticker)
                if fundamentals is not None:
                    print("Trailing PE:", fundamentals.trailing_pe)
                    print("Trailing annual dividend yield %:", fundamentals.dividend_yield_pct)
                else:
                    print("No usable fundamentals available.")
            else:
                print("Fundamentals not supported for this security type.")
    except MarketDataProviderError as exc:
        parser.exit(1, f"Provider error: {exc}\n")
    return


if __name__ == "__main__":
    main()
