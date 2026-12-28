"""Load configurable CSV/Excel ticker sources without changing original files."""

from collections.abc import Iterable
from functools import partial
from tempfile import TemporaryDirectory

import pandas as pd

from base_lib.common import std as S
from base_lib import etl as E
from ts.core.ticker import Ticker, normalize_symbol
from ts.reference.ticker_universe import TickerUniverse


class TickerFileError(ValueError):
    """Source file could not be loaded/validated; do not sync a partial universe."""


@S.dataclass(frozen=True)
class TickerSource:
    """One source, with a column name or zero-based column position."""

    name: str
    path: S.Path
    column: str | int = 0
    sheet_name: str | int = 0
    has_header: bool = True

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Source name must be non-empty text")
        object.__setattr__(self, "name", self.name.strip())
        path = S.Path(self.path)
        object.__setattr__(self, "path", path)
        if type(self.column) is not int and not isinstance(self.column, str):
            raise TypeError("Column must be a column name or zero-based integer")
        if (type(self.column) is int and self.column < 0) or (
            isinstance(self.column, str) and not self.column.strip()
        ):
            raise ValueError("Invalid ticker column")
        if type(self.has_header) is not bool:
            raise TypeError("has_header must be a boolean")
        if not self.has_header and isinstance(self.column, str):
            raise ValueError("Named columns require a header")
        if (type(self.sheet_name) is not int and not isinstance(self.sheet_name, str)
                or type(self.sheet_name) is int and self.sheet_name < 0
                or isinstance(self.sheet_name, str) and not self.sheet_name.strip()):
            raise ValueError("Invalid Excel sheet name/index")
        return


@S.dataclass(frozen=True)
class TickerRowIssue:
    row_number: int
    reason: str


@S.dataclass(frozen=True)
class TickerSourceReport:
    source: TickerSource
    rows_read: int
    symbols: tuple[str, ...]
    duplicates: int
    ignored: int
    issues: tuple[TickerRowIssue, ...]
    tickers: tuple[Ticker, ...] = S.field(default=(), kw_only=True, compare=False, repr=False)

    @property
    def unique_count(self) -> int:
        result = len(self.symbols)
        return result


@S.dataclass(frozen=True)
class TickerLoadResult:
    universe: TickerUniverse
    reports: tuple[TickerSourceReport, ...]
    etl_report: S.Optional[E.ETLReport] = S.field(default=None, kw_only=True, compare=False, repr=False)

    @property
    def issue_count(self) -> int:
        result = sum(len(report.issues) for report in self.reports)
        return result

    def tickers(self, source: S.Optional[str] = None) -> list[Ticker]:
        """Return sorted unique typed identities; reuse loaded record instances."""
        by_symbol = {}
        for report in self.reports:
            if source is None or report.source.name == source:
                for ticker in report.tickers:
                    by_symbol.setdefault(ticker.symbol, ticker)
        # Older callers can still manually construct a report using symbols only.
        result = []
        for symbol in self.universe.symbols(source):
            ticker = by_symbol.get(symbol)
            if ticker is None:
                ticker = Ticker.from_value(symbol)
            result.append(ticker)
        return result


@S.dataclass(frozen=True)
class TickerFileLoader:
    """Read all sources successfully before returning a membership snapshot.

    LoadFile produces lists of Ticker objects from supported file types. The application
    only supplies input cleanup for irregular watchlists, then processes the
    collections. No reader subclasses and no collection factory are needed.
    """

    @staticmethod
    def default_sources(directory: str | S.Path) -> tuple[TickerSource, ...]:
        """Current TP files; no hard-coded root or legacy include import."""
        root = S.Path(directory)
        result = (
            TickerSource("sp500", root / "sp_500.xlsx"),
            TickerSource("nasdaq100", root / "nasd_100.xlsx"),
            TickerSource("ticker_file", root / "ticker.csv"),
            TickerSource("my_symbols", root / "MySymbols.xlsx"),
        )
        return result

    def _column_index(self, header, source: TickerSource) -> int:
        if isinstance(source.column, str):
            # Match an explicit header exactly after stripping surrounding spaces.
            matches = [i for i, cell in enumerate(header)
                       if isinstance(cell, str) and cell.strip() == source.column.strip()]
            if len(matches) != 1:
                raise TickerFileError(f"{source.name}: named ticker column missing or ambiguous")
            result = matches[0]
        else:
            result = source.column
            if header is not None and result >= len(header):
                raise TickerFileError(f"{source.name}: ticker column index out of range")
        return result

    def _prepare_symbols(self, df: pd.DataFrame, *, source: TickerSource,
                         stats: dict) -> pd.DataFrame:
        """Select valid symbol values; retain duplicates until after loading.

        The raw reader preserves ragged rows and exact Excel cell types. The
        ticker constructor cannot accept invalid/non-text cells, so this small
        optional input adapter records those issues before generic conversion.
        """
        rows = iter(df["RawRow"])
        header = next(rows, None) if source.has_header else None
        if source.has_header and header is None:
            raise TickerFileError(f"{source.name}: missing expected header")
        index = self._column_index(header, source)
        symbols = []
        ignored = count = 0
        issues = []
        start = 2 if source.has_header else 1

        for row_number, row in enumerate(rows, start=start):
            count += 1
            if index >= len(row):
                if not row or all(cell is None or cell == "" for cell in row):
                    ignored += 1
                else:
                    issues.append(TickerRowIssue(row_number, "Missing ticker column"))
                continue
            value = row[index]
            if value is None or (isinstance(value, str) and
                                 (not value.strip() or value.strip().startswith("#"))):
                ignored += 1
                continue
            # Legacy files sometimes contain repeated header rows.
            if isinstance(value, str) and value.strip().upper() in ("SYMBOL", "TICKER"):
                ignored += 1
                continue
            try:
                symbol = normalize_symbol(value)
            except (TypeError, ValueError) as exc:
                issues.append(TickerRowIssue(row_number, str(exc)))
                continue
            symbols.append(symbol)

        stats[source.name] = (count, ignored, tuple(issues))
        symbols_df = pd.DataFrame({"symbol": symbols})
        return symbols_df

    def _process_tickers(self, source: TickerSource, tickers: list[Ticker],
                         stats: tuple) -> TickerSourceReport:
        """All collection processing happens after BaseLoad creates the objects."""
        count, ignored, issues = stats
        unique = {}
        for ticker in tickers:
            unique.setdefault(ticker.symbol, ticker)
        symbols = tuple(sorted(unique))
        records = tuple(unique[symbol] for symbol in symbols)
        duplicates = len(tickers) - len(records)
        result = TickerSourceReport(source, count, symbols, duplicates, ignored,
                                    issues, tickers=records)
        return result

    def load_source(self, source: TickerSource) -> TickerSourceReport:
        if not isinstance(source, TickerSource):
            raise TypeError("source must be TickerSource")
        loaded = self.load([source])
        result = loaded.reports[0]
        return result

    def load(self, sources: Iterable[TickerSource]) -> TickerLoadResult:
        configs = tuple(sources)
        if not configs:
            raise ValueError("At least one ticker source is required")
        if any(not isinstance(source, TickerSource) for source in configs):
            raise TypeError("Each source must be a TickerSource")
        names = [source.name for source in configs]
        if len(set(names)) != len(names):
            raise ValueError("Ticker source names must be unique")

        # Independent sources do not require an ETL pipeline/context.
        etl_report = E.ETLReport("ticker-sources")
        stats = {}
        reports = []
        for source in configs:
            try:
                loader = E.LoadFile(
                    Name=source.name, FilePath=source.path, SheetName=source.sheet_name,
                    LoadType="ref", TargetClass=Ticker,
                    PreserveRawRows=True, AllowEmptyObjects=True,
                    ObjectDataFactory=partial(self._prepare_symbols, source=source, stats=stats),
                )
                loaded = loader.run()
                if not loaded.IsSuccess:
                    raise ValueError("; ".join(str(error) for error in loaded.Errors))
                etl_report.add_audit(loader.Audit)
            except TickerFileError:
                raise
            except Exception as exc:
                raise TickerFileError(f"{source.name}: could not read {source.path}: {exc}") from exc

            report = self._process_tickers(source, loaded.ObjectList, stats[source.name])
            reports.append(report)

        memberships = {report.source.name: report.symbols for report in reports}
        universe = TickerUniverse(memberships)
        result = TickerLoadResult(universe, tuple(reports), etl_report=etl_report)
        return result


def main():
    """Synthetic CSV example; files are created in a temporary directory."""
    loader = TickerFileLoader()
    with TemporaryDirectory() as directory:
        file = S.Path(directory) / "example.csv"
        file.write_text("Symbol\n aapl \nAAPL\nMSFT\n#comment\nNA\n", encoding="utf-8")
        source = TickerSource("demo", file)
        loaded = loader.load([source])
        print("Loaded symbols:", loaded.universe.symbols())
        print("Typed tickers:", [(ticker.symbol, ticker.security_type.value) for ticker in loaded.tickers()])
        print("Duplicates:", loaded.reports[0].duplicates)
    return


if __name__ == "__main__":
    main()
