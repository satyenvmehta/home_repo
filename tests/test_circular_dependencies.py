"""Regression tests for the standard-library import dependency checker."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from base_lib.common.dependency_check import check_dependencies


ROOT = Path(__file__).resolve().parent.parent


class DependencyCheckerTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.package = Path(temp.name) / "base_lib"
        self.package.mkdir()
        self.write("__init__.py", "")
        return

    def write(self, name, source):
        path = self.package / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
        return

    def check(self):
        result = check_dependencies(self.package)
        return result

    def test_absolute_three_module_cycle_reports_path_and_lines(self):
        self.write("a.py", "from base_lib.b import B\n")
        self.write("b.py", "import base_lib.c\n")
        self.write("c.py", "from base_lib.a import A\n")
        result = self.check()
        self.assertFalse(result.is_valid)
        self.assertIn("Circular import: base_lib.a:1 -> base_lib.b:1 -> base_lib.c:1 -> base_lib.a",
                      result.errors)
        return

    def test_relative_import_cycle_from_package(self):
        self.write("group/__init__.py", "")
        self.write("group/a.py", "from . import b\n")
        self.write("group/b.py", "from .a import A\n")
        result = self.check()
        self.assertIn("Circular import: base_lib.group.a:1 -> base_lib.group.b:1 -> base_lib.group.a",
                      result.errors)
        return

    def test_local_async_script_and_type_imports_not_eager(self):
        self.write("a.py", """from typing import TYPE_CHECKING as CHECK
import typing as t
if CHECK:
    from .b import B
if t.TYPE_CHECKING:
    import base_lib.b
def load():
    from . import b
    return
async def load_async():
    import base_lib.b
    return
if __name__ == '__main__':
    import base_lib.b
""")
        self.write("b.py", "from .a import A\n")
        result = self.check()
        self.assertTrue(result.is_valid, result.errors)
        kinds = [edge.kind for edge in result.imports
                 if edge.source == "base_lib.a" and edge.target == "base_lib.b"]
        self.assertEqual(kinds, ["type_only", "type_only", "local", "local", "script"])
        return

    def test_type_checking_else_branch_is_eager(self):
        self.write("a.py", "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    pass\nelse:\n    from . import b\n")
        self.write("b.py", "from . import a\n")
        result = self.check()
        self.assertTrue(any("Circular import" in issue for issue in result.errors))
        return

    def test_class_body_and_unknown_condition_can_execute_on_import(self):
        self.write("a.py", "class Example:\n    from . import b\n")
        self.write("b.py", "if some_condition:\n    from . import a\n")
        result = self.check()
        self.assertTrue(any("Circular import" in issue for issue in result.errors))
        return

    def test_parent_initializer_is_considered_without_artificial_cycle(self):
        self.write("group/__init__.py", "from . import child\n")
        self.write("group/child.py", "from . import sibling\n")
        self.write("group/sibling.py", "value = 1\n")
        self.write("a.py", "import base_lib.group.child\n")
        result = self.check()
        self.assertTrue(result.is_valid, result.errors)
        # An external import of a child also executes its parent initializer.
        self.write("group/__init__.py", "from base_lib.a import A\n")
        result = self.check()
        self.assertTrue(any("Circular import" in issue for issue in result.errors))
        return

    def test_eager_upward_dependency_but_local_excel_import_allowed(self):
        self.write("core/example.py", "from base_lib.excel_utils import creator\n")
        self.write("excel_utils/creator.py", "value = 1\n")
        result = self.check()
        self.assertTrue(any("Upward dependency" in issue for issue in result.errors))
        self.write("core/example.py", "def save():\n    from base_lib.excel_utils import creator\n    return\n")
        result = self.check()
        self.assertTrue(result.is_valid, result.errors)
        return

    def test_runtime_application_dependencies_even_when_deferred(self):
        self.write("core/example.py", "def save():\n    import common_include as C\n    return\n")
        self.write("etl/loader.py", "from tp.lib import Trade\n")
        self.write("excel_utils/reader.py", "from base_lib.core.files_include import output_file\n")
        result = self.check()
        self.assertEqual(sum("Application dependency" in issue for issue in result.errors), 3)
        return

    def test_std_group_is_standard_library_only(self):
        self.write("common/std.py", "from dataclasses import dataclass\nimport pandas\n")
        result = self.check()
        self.assertTrue(any("Standard-library group depends" in issue for issue in result.errors))
        return

    def test_implementation_does_not_import_eager_convenience_group(self):
        self.write("common/base.py", "value = 1\n")
        self.write("common/std.py", "from dataclasses import dataclass\n")
        self.write("core/example.py", "from base_lib.common import base, std\n")
        result = self.check()
        self.assertEqual(sum("Implementation imports convenience group" in issue
                             for issue in result.errors), 1)
        return

    def test_eager_package_import_and_cross_layer_detected(self):
        self.write("common/__init__.py", "from . import base\n")
        self.write("common/base.py", "value = 1\n")
        self.write("__init__.py", "import pandas\n")
        self.write("etl/loader.py", "from base_lib.excel_utils import reader\n")
        self.write("excel_utils/reader.py", "value = 1\n")
        result = self.check()
        self.assertEqual(sum("Eager package import" in issue for issue in result.errors), 2)
        self.assertTrue(any("Cross-layer dependency" in issue for issue in result.errors))
        return

    def test_wildcards_reported_without_failure_and_invalid_source_fails(self):
        self.write("a.py", "from .b import *\n")
        self.write("b.py", "value = 1\n")
        result = self.check()
        self.assertTrue(result.is_valid)
        self.assertEqual(result.warnings, ["base_lib.a:1: wildcard import from base_lib.b"])
        self.write("bad.py", "def invalid(\n")
        result = self.check()
        self.assertFalse(result.is_valid)
        self.assertTrue(any("Cannot parse base_lib.bad" in issue for issue in result.errors))
        return

    def test_missing_package_is_invalid(self):
        result = check_dependencies(self.package / "missing")
        self.assertFalse(result.is_valid)
        self.assertIn("Package directory not found", result.errors[0])
        return

    def test_cli_exit_code_changes_on_cycle(self):
        command = [sys.executable, "-m", "base_lib.common.dependency_check",
                   "--package-dir", str(self.package)]
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.write("a.py", "from . import b\n")
        self.write("b.py", "from . import a\n")
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("Circular import", result.stdout)
        return


class RepositoryDependencyTests(unittest.TestCase):
    def test_repository_import_graph(self):
        result = check_dependencies(ROOT / "base_lib")
        self.assertTrue(result.is_valid, "\n".join(result.errors))
        return

    def test_core_excel_and_etl_import_in_different_orders(self):
        # Fresh interpreters ensure sys.modules cannot hide import-order problems.
        orders = [
            ["base_lib.core.base_classes", "base_lib.core.base_container_classes",
             "base_lib.excel_utils.excel_creator", "base_lib.etl.prim_etl",
             "base_lib.common.base", "base_lib.common.excellib", "base_lib.common.etllib"],
            ["base_lib.common.excellib", "base_lib.common.etllib",
             "base_lib.common.base", "base_lib.etl.prim_etl",
             "base_lib.core.base_classes", "base_lib.core.base_container_classes"],
            ["base_lib.etl.prim_etl", "base_lib.core.base_container_classes",
             "base_lib.common.etllib", "base_lib.common.excellib", "base_lib.common.base"],
        ]
        for order in orders:
            with self.subTest(first_import=order[0]):
                code = """import importlib, sys
from importlib.abc import MetaPathFinder
class BlockApplication(MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in ('common_include', 'tp'):
            raise AssertionError('Application imported: ' + fullname)
        return None
sys.meta_path.insert(0, BlockApplication())
for name in """ + repr(order) + """:
    importlib.import_module(name)
"""
                result = subprocess.run([sys.executable, "-c", code], cwd=ROOT,
                                        capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return


if __name__ == "__main__":
    unittest.main()
