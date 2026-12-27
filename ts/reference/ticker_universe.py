"""Current ticker membership, independent of permanent reference records."""

from collections.abc import Iterable, Mapping
from types import MappingProxyType

from base_lib.common import std as S
from ts.core.ticker import normalize_symbol


@S.dataclass(frozen=True)
class TickerUniverse:
    """Immutable membership snapshot: source name -> normalized symbols.

    Membership is rebuilt from source files each run. Removing a member
    here does not delete anything from the Security Master.
    """

    by_source: Mapping[str, Iterable[str]]

    def __post_init__(self):
        if not isinstance(self.by_source, Mapping):
            raise TypeError("by_source must be a mapping")
        sources = {}
        for name, symbols in self.by_source.items():
            if not isinstance(name, str) or not name.strip():
                raise ValueError("Source name must be non-empty text")
            name = name.strip()
            if name in sources:
                raise ValueError(f"Duplicate source name: {name}")
            if isinstance(symbols, str):
                raise TypeError("Source symbols must be a collection, not one string")
            sources[name] = frozenset(normalize_symbol(symbol) for symbol in symbols)
        object.__setattr__(self, "by_source", MappingProxyType(sources))
        return

    def source_names(self) -> list[str]:
        result = list(self.by_source)
        return result

    def symbols(self, source: S.Optional[str] = None) -> list[str]:
        """Sorted unique symbols for one source or the combined universe."""
        if source is None:
            values = set()
            for members in self.by_source.values():
                values.update(members)
        else:
            values = self.by_source[source]
        result = sorted(values)
        return result

    def sources_for(self, symbol: str) -> tuple[str, ...]:
        canonical = normalize_symbol(symbol)
        result = tuple(name for name, members in self.by_source.items() if canonical in members)
        return result

    def size(self, source: S.Optional[str] = None) -> int:
        result = len(self.symbols(source))
        return result

    def prioritized_symbols(self, source_priority: Iterable[str] = ()) -> list[str]:
        """Visit explicit priority sources first, then all remaining symbols."""
        if isinstance(source_priority, str):
            raise TypeError("source_priority must be a collection of source names")
        ordered = []
        seen = set()
        for source in source_priority:
            for symbol in self.symbols(source):
                if symbol not in seen:
                    ordered.append(symbol)
                    seen.add(symbol)
        for symbol in self.symbols():
            if symbol not in seen:
                ordered.append(symbol)
                seen.add(symbol)
        return ordered


def main():
    """Synthetic demonstration of overlapping memberships."""
    universe = TickerUniverse({"sp500": ["AAPL", "MSFT"],
                               "my_symbols": [" aapl ", "TS-DEMO"]})
    print("Active symbols:", universe.symbols())
    print("AAPL sources:", universe.sources_for("AAPL"))
    print("Priority order:", universe.prioritized_symbols(["my_symbols"]))
    return


if __name__ == "__main__":
    main()
