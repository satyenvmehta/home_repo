# base_lib import guidelines

## 1. Dependency direction

Application (tp, common_include)
    -> optional base_lib.common facade modules
    -> reusable ETL / Excel / core modules

Core modules should not eagerly import ETL/Excel; ETL and Excel should
not eagerly import each other. Each may depend on core and common.std.
Convenience facade modules are for callers, not implementation-to-
implementation imports. Do not put trading configuration in the facades.

## 2. Use direct imports for normal dependencies

    from base_lib.core.base_classes import BaseObject

Explicit names are preferable to wildcard imports. Existing public and
incidental re-export names must not be removed without checking callers.

## 3. Local import for an intentional deferred dependency

    def _saveResults(self, listOfInterest, fileName, custom_formatter_method=None):
        # This import must remain local to avoid an eager core/Excel cycle.
        from base_lib.excel_utils.excel_creator import create_excel

        create_excel(fileName, listOfInterest, custom_formatter_method)
        return

The snippet shows import placement only; keep the existing handling of
empty input, exceptions, traceback and logging in the actual method.
Do not use local imports everywhere to hide architectural problems.
Do not call the function during module initialization.

## 4. Type-only imports

    from __future__ import annotations
    from typing import TYPE_CHECKING

    if TYPE_CHECKING:
        from base_lib.excel_utils.excel_creator import ExcelCreator

    def apply_formatter(excel: ExcelCreator):
        # Example formatter boundary.
        return

TYPE_CHECKING is false at runtime; this works when the type is used for
static checking only. If runtime get_type_hints(), dataclass conversion,
isinstance(), or another runtime feature needs the class, import it through
a genuinely safe dependency path instead.

## 5. Lightweight initializers and safe demos

Keep base_lib/__init__.py and base_lib/common/__init__.py free from eager
application and third-party imports. The convenience modules are opt-in.

    from base_lib.common import std as S
    from base_lib.common import base as B

    @S.dataclass
    class Record(B.BaseObject):
        Symbol: B.BaseString

Run demonstration code only under:

    if __name__ == "__main__":
        # Example usage here.
        pass

Avoid opening files, starting services and executing examples at import time.

## 6. Check before every commit

    python -m base_lib.common.dependency_check --show-deferred
    python -m unittest discover -s tests -p "test_*.py" -v

A cycle diagnostic includes the module and source line for each edge.
For example, if a module imports another that imports it back:

    Circular import: base_lib.a:1 -> base_lib.b:1 -> base_lib.a

Possible remedies: move shared functionality to a lower-level module,
pass in a callable/instance (dependency injection), or use a type-only
import if the dependency is truly only an annotation. A deliberate local
import is appropriate for an optional operation that is called only
after initialization (as in _saveResults).

The static checker detects source-level eager import cycles; it cannot
guarantee that dynamic imports, plugin loading or all runtime call
sequences are cycle-free. Run the normal application tests as well.
