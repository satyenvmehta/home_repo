"""Static import checks for base_lib. Uses only the Python standard library.

Run from the repository root:
    python -m base_lib.common.dependency_check

The source tree is inspected with ast, never imported by the scanner.
"""

from __future__ import annotations

import argparse
import ast
from dataclasses import dataclass, field
from importlib.util import resolve_name
from pathlib import Path
import sys
import tokenize
from typing import Optional


@dataclass(frozen=True)
class ImportEdge:
    source: str
    target: str
    line: int
    kind: str = "eager"  # eager, local, type_only, script


@dataclass
class DependencyReport:
    module_count: int = 0
    imports: list[ImportEdge] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        result = not self.errors
        return result


class _ImportVisitor(ast.NodeVisitor):
    """Collect explicit imports and classify when their statements execute."""

    def __init__(self, module: str, is_package: bool, modules: set[str]):
        self.module = module
        self.package = module if is_package else module.rpartition(".")[0]
        self.modules = modules
        self.kind = "eager"
        self.edges: list[ImportEdge] = []
        self.warnings: list[str] = []
        self.errors: list[str] = []
        self.type_checking_names: set[str] = set()
        self.typing_names: set[str] = set()
        return

    def _record(self, target: str, line: int) -> None:
        self.edges.append(ImportEdge(self.module, target, line, self.kind))
        return

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self._record(alias.name, node.lineno)
            if alias.name in ("typing", "typing_extensions"):
                self.typing_names.add(alias.asname or alias.name)
        return

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.level:
            try:
                parent = resolve_name("." * node.level + (node.module or ""), self.package)
            except (ImportError, ValueError) as ex:
                self.errors.append(f"{self.module}:{node.lineno}: invalid relative import: {ex}")
                return
        else:
            parent = node.module or ""

        for alias in node.names:
            if alias.name == "*":
                self.warnings.append(f"{self.module}:{node.lineno}: wildcard import from {parent}")
            if parent in ("typing", "typing_extensions") and alias.name == "TYPE_CHECKING":
                self.type_checking_names.add(alias.asname or alias.name)

            # 'from package import module' can mean a real child module,
            # whereas 'from module import Class' means the containing module.
            child = f"{parent}.{alias.name}"
            target = child if child in self.modules else parent
            self._record(target, node.lineno)
        return

    def _visit_body(self, body: list[ast.stmt], kind: str) -> None:
        previous = self.kind
        self.kind = kind
        try:
            for item in body:
                self.visit(item)
        finally:
            self.kind = previous
        return

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        # Function bodies execute only when called. A nested function inside
        # a type-only or script guard must not reclassify that guard.
        kind = "local" if self.kind == "eager" else self.kind
        self._visit_body(node.body, kind)
        return

    visit_AsyncFunctionDef = visit_FunctionDef

    def _guard(self, test: ast.expr) -> tuple[Optional[str], bool]:
        """Recognize conventional TYPE_CHECKING and __main__ guards."""
        if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
            kind, positive = self._guard(test.operand)
            return kind, not positive
        if isinstance(test, ast.Name) and test.id in self.type_checking_names:
            return "type_only", True
        if (isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
                and isinstance(test.value, ast.Name) and test.value.id in self.typing_names):
            return "type_only", True
        if isinstance(test, ast.Compare) and len(test.ops) == 1:
            left, right = test.left, test.comparators[0]
            pairs = ((left, right), (right, left))
            if any(isinstance(a, ast.Name) and a.id == "__name__"
                   and isinstance(b, ast.Constant) and b.value == "__main__"
                   for a, b in pairs):
                if isinstance(test.ops[0], (ast.Eq, ast.NotEq)):
                    return "script", isinstance(test.ops[0], ast.Eq)
        return None, True

    def visit_If(self, node: ast.If) -> None:
        guard, positive = self._guard(node.test)
        if guard is None:
            # Unknown conditions may be true at import time, so conservatively
            # treat both branches as dependencies of the current kind.
            self.generic_visit(node)
            return
        ordinary = self.kind
        guarded = guard if ordinary == "eager" else ordinary
        self._visit_body(node.body, guarded if positive else ordinary)
        self._visit_body(node.orelse, ordinary if positive else guarded)
        return


def _module_name(package_dir: Path, path: Path, package_name: str) -> str:
    parts = path.relative_to(package_dir).with_suffix("").parts
    if parts[-1] == "__init__":
        parts = parts[:-1]
    name = ".".join((package_name, *parts))
    return name


def _eager_graph(modules: set[str], imports: list[ImportEdge]) -> dict[str, dict[str, int]]:
    """Map eagerly imported internal modules to their first import line.

    When importing a child from outside its package, Python also executes
    that package's initializer. Do not add artificial parent edges for
    imports within the same package (it is already being initialized).
    """
    graph: dict[str, dict[str, int]] = {name: {} for name in sorted(modules)}
    for edge in imports:
        if edge.kind != "eager" or edge.target not in modules:
            continue
        targets = [edge.target]
        parent = edge.target.rpartition(".")[0]
        while parent:
            if (parent in modules and edge.source != parent
                    and not edge.source.startswith(parent + ".")):
                targets.append(parent)
            parent = parent.rpartition(".")[0]
        for target in targets:
            if target != edge.source:
                graph[edge.source].setdefault(target, edge.line)
    return graph


def _cycle_errors(graph: dict[str, dict[str, int]]) -> list[str]:
    """Depth-first search; report deterministic cycle paths with line numbers."""
    active: list[str] = []
    active_set: set[str] = set()
    done: set[str] = set()
    errors: list[str] = []

    def visit(module: str) -> None:
        active.append(module)
        active_set.add(module)
        for target in sorted(graph[module]):
            if target in active_set:
                cycle = active[active.index(target):] + [target]
                locations = [f"{a}:{graph[a][b]}" for a, b in zip(cycle, cycle[1:])]
                locations.append(target)
                errors.append("Circular import: " + " -> ".join(locations))
            elif target not in done:
                visit(target)
        active.pop()
        active_set.remove(module)
        done.add(module)
        return

    for module in graph:
        if module not in done:
            visit(module)
    return errors


def _layer(module: str, package_name: str) -> Optional[str]:
    # These older application entry/configuration modules remain in place
    # for compatibility, but are not part of the reusable core layer.
    if module in (f"{package_name}.core.main", f"{package_name}.core.files_include"):
        return None
    for group in ("core", "etl", "excel_utils", "common"):
        prefix = f"{package_name}.{group}"
        if module == prefix or module.startswith(prefix + "."):
            return group
    return None


def _architecture_errors(imports: list[ImportEdge], package_name: str) -> list[str]:
    """Enforce the Phase 6 boundary for the reusable module groups."""
    errors: list[str] = []
    std = f"{package_name}.common.std"
    config = f"{package_name}.core.files_include"
    for edge in imports:
        source_group = _layer(edge.source, package_name)
        target_group = _layer(edge.target, package_name)
        location = f"{edge.source}:{edge.line} -> {edge.target}"
        # The package initializers must be lightweight import boundaries.
        if (edge.kind == "eager" and edge.source in (package_name, f"{package_name}.common")
                and edge.target.split(".")[0] not in sys.stdlib_module_names):
            errors.append(f"Eager package import: {location}")
        if source_group is None or edge.kind in ("type_only", "script"):
            continue
        # Even local application imports would make a reusable method depend
        # on the trading application at runtime.
        if edge.target.split(".")[0] in ("tp", "common_include") or edge.target == config:
            errors.append(f"Application dependency: {location}")
            continue
        if edge.source == std:
            root = edge.target.split(".")[0]
            if root not in sys.stdlib_module_names:
                errors.append(f"Standard-library group depends on non-stdlib: {location}")
        if edge.kind != "eager":
            continue
        if source_group == "core" and target_group in ("etl", "excel_utils"):
            errors.append(f"Upward dependency: {location}")
        elif source_group in ("etl", "excel_utils") and target_group in ("etl", "excel_utils"):
            if source_group != target_group:
                errors.append(f"Cross-layer dependency: {location}")
        if (source_group in ("core", "etl", "excel_utils")
                and target_group == "common" and edge.target != std):
            errors.append(f"Implementation imports convenience group: {location}")
    return errors


def check_dependencies(package_dir: Path | str, package_name: str = "base_lib") -> DependencyReport:
    """Inspect a package, returning cycle/architecture errors and warnings.

    No application modules are imported. The architecture rules apply to the
    reusable core, etl, excel_utils and common groups; cycles are checked in
    all discovered Python files, including legacy examples.
    """
    root = Path(package_dir)
    report = DependencyReport()
    if not root.is_dir():
        report.errors.append(f"Package directory not found: {root}")
        return report

    paths = sorted(path for path in root.rglob("*.py")
                   if "__pycache__" not in path.parts)
    modules = {_module_name(root, path, package_name) for path in paths}
    report.module_count = len(modules)
    if not modules:
        report.errors.append(f"No Python modules found: {root}")
        return report

    for path in paths:
        name = _module_name(root, path, package_name)
        try:
            # Honors UTF-8 BOM and Python source-encoding declarations.
            with tokenize.open(path) as source:
                tree = ast.parse(source.read(), filename=str(path))
        except (OSError, SyntaxError, UnicodeError) as ex:
            report.errors.append(f"Cannot parse {name}: {ex}")
            continue
        visitor = _ImportVisitor(name, path.name == "__init__.py", modules)
        visitor.visit(tree)
        report.imports.extend(visitor.edges)
        report.errors.extend(visitor.errors)
        report.warnings.extend(visitor.warnings)

    graph = _eager_graph(modules, report.imports)
    report.errors.extend(_cycle_errors(graph))
    report.errors.extend(_architecture_errors(report.imports, package_name))
    # Importing several names from the same module can yield identical issues.
    report.errors = list(dict.fromkeys(report.errors))
    report.warnings = list(dict.fromkeys(report.warnings))
    return report


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package-dir", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--show-deferred", action="store_true",
                        help="List internal local, type-only and script imports")
    args = parser.parse_args(argv)
    report = check_dependencies(args.package_dir)
    print(f"Checked {report.module_count} Python modules.")
    for message in report.errors:
        print(f"ERROR: {message}")
    for message in report.warnings:
        print(f"WARNING: {message}")
    if args.show_deferred:
        for edge in report.imports:
            if edge.kind != "eager" and edge.target.startswith("base_lib."):
                print(f"{edge.kind}: {edge.source}:{edge.line} -> {edge.target}")
    print(f"Result: {len(report.errors)} error(s), {len(report.warnings)} warning(s)")
    result = 0 if report.is_valid else 1
    return result


if __name__ == "__main__":
    raise SystemExit(main())
