"""Load configurable CSV/Excel ticker sources without changing original files."""

from collections.abc import Iterable
from tempfile import TemporaryDirectory

from base_lib.common import std as S
from base_lib.etl.base_load import BaseLoad, CSVLoad, ExcelLoad
from base_lib.etl.prim_etl import BaseETL, ETLReport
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
    etl_report: S.Optional[ETLReport] = S.field(default=None, kw_only=True, compare=False, repr=False)

    @property
    def issue_count(self) -> int:
        result = sum(len(report.issues) for report in self.reports)
        return result


@S.dataclass(frozen=True)
class TickerFileLoader:
    """Read all sources successfully before returning a membership snapshot.

    All sources use the shared BaseETL load stage with CSVLoad/ExcelLoad
    in lossless raw-row mode. Ticker-specific column selection and row
    checks stay here, independent of the file reader. Source files are
    never written back. Reports preserve rejected rows and duplicates.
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

    def _create_load(self, source: TickerSource) -> BaseLoad:
        """Use the standard ETL readers without pandas changing raw rows."""
        if source.path.suffix.lower() == ".csv":
            loader = CSVLoad(
                Name=source.name, FilePath=source.path,
                RequiredColumns=["RawRow"], PreserveRawRows=True,
                ReadCsvKwargs={"encoding": "utf-8-sig", "strict": True},
            )
        else:
            loader = ExcelLoad(
                Name=source.name, FilePath=source.path, SheetName=source.sheet_name,
                RequiredColumns=["RawRow"], PreserveRawRows=True,
                ReadExcelKwargs={"data_only": True},
            )
        return loader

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

        # Each file is a reference load. Run only the load stage: later
        # universe synchronization is separately controlled by the caller.
        pipeline = BaseETL("ticker-sources")
        for source in configs:
            pipeline.add_ref_load(self._create_load(source))
        try:
            pipeline.run_loads()
        except Exception as exc:
            # The failed audit identifies the source. Never return a
            # partially loaded universe if any required file fails.
            failed_step = pipeline.report.audits[-1].step_name if pipeline.report.audits else None
            failed = next((source for source in configs
                           if failed_step == f"reference_loads.{source.name}"), None)
            if failed is not None:
                raise TickerFileError(f"{failed.name}: could not read {failed.path}: {exc}") from exc
            raise TickerFileError(f"Could not load ticker sources: {exc}") from exc

        reports = []
        for source in configs:
            df = pipeline.context.get_ref(source.name)
            try:
                report = self._collect(source, df["RawRow"])
            except TickerFileError:
                raise
            except Exception as exc:
                raise TickerFileError(f"{source.name}: could not read {source.path}: {exc}") from exc
            reports.append(report)

        memberships = {report.source.name: report.symbols for report in reports}
        universe = TickerUniverse(memberships)
        result = TickerLoadResult(universe, tuple(reports), etl_report=pipeline.report)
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
