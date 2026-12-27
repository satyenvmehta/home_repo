"""Load configurable CSV/Excel ticker sources without changing original files."""

from collections.abc import Iterable
import csv
from tempfile import TemporaryDirectory

from base_lib.common import std as S
from ts.core.ticker import normalize_symbol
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
        if path.suffix.lower() not in (".csv", ".xlsx", ".xlsm"):
            raise ValueError("Ticker sources must be CSV, XLSX or XLSM")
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

    @property
    def unique_count(self) -> int:
        result = len(self.symbols)
        return result


@S.dataclass(frozen=True)
class TickerLoadResult:
    universe: TickerUniverse
    reports: tuple[TickerSourceReport, ...]

    @property
    def issue_count(self) -> int:
        result = sum(len(report.issues) for report in self.reports)
        return result


@S.dataclass(frozen=True)
class TickerFileLoader:
    """Read all sources successfully before returning a membership snapshot.

    CSV preserves ticker text (including leading zeros and NA). XLSX/XLSM
    uses openpyxl in read-only mode; numeric Excel cells are reported,
    not silently converted into symbol strings. Source files are never
    written back. Reports show rejected rows and duplicates per source.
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

    def _collect(self, source: TickerSource, rows: Iterable) -> TickerSourceReport:
        rows = iter(rows)
        header = next(rows, None) if source.has_header else None
        if source.has_header and header is None:
            raise TickerFileError(f"{source.name}: missing expected header")
        index = self._column_index(header, source)
        seen = set()
        duplicates = ignored = count = 0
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
            if symbol in seen:
                duplicates += 1
            else:
                seen.add(symbol)

        result = TickerSourceReport(source, count, tuple(sorted(seen)),
                                    duplicates, ignored, tuple(issues))
        return result

    def load_source(self, source: TickerSource) -> TickerSourceReport:
        if not isinstance(source, TickerSource):
            raise TypeError("source must be TickerSource")
        try:
            if source.path.suffix.lower() == ".csv":
                with source.path.open("r", encoding="utf-8-sig", newline="") as handle:
                    reader = csv.reader(handle, strict=True)
                    result = self._collect(source, reader)
            else:
                # Lazy dependency: importing TS does not open files or workbooks.
                from openpyxl import load_workbook
                workbook = load_workbook(source.path, read_only=True, data_only=True)
                try:
                    names = workbook.sheetnames
                    sheet_name = source.sheet_name
                    if type(sheet_name) is int:
                        if sheet_name >= len(names):
                            raise TickerFileError(f"{source.name}: Excel sheet index out of range")
                        sheet_name = names[sheet_name]
                    if sheet_name not in names:
                        raise TickerFileError(f"{source.name}: Excel sheet not found")
                    sheet = workbook[sheet_name]
                    result = self._collect(source, sheet.iter_rows(values_only=True))
                finally:
                    workbook.close()
        except TickerFileError:
            raise
        except Exception as exc:
            # Completing only some files would incorrectly shrink the universe.
            raise TickerFileError(f"{source.name}: could not read {source.path}: {exc}") from exc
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

        reports = tuple(self.load_source(source) for source in configs)
        memberships = {report.source.name: report.symbols for report in reports}
        universe = TickerUniverse(memberships)
        result = TickerLoadResult(universe, reports)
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
        print("Duplicates:", loaded.reports[0].duplicates)
    return


if __name__ == "__main__":
    main()
