"""Phase 6 import boundaries and workbook integration."""
import ast
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent

# Fail immediately if a reusable module tries to import an application module,
# even if common_include/tp happen to be installed on the user's machine.
BLOCK_APPLICATION = """
import sys
from importlib.abc import MetaPathFinder
class BlockApplication(MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if (fullname.split('.')[0] in ('common_include', 'tp')
                or fullname == 'base_lib.core.files_include'):
            raise AssertionError('Unexpected application import: ' + fullname)
        return None
sys.meta_path.insert(0, BlockApplication())
"""


class ImportBoundaryTests(unittest.TestCase):
    def run_child(self, code, *, no_site=False):
        command = [sys.executable]
        if no_site:
            command.append("-S")
        command.extend(["-c", code])
        result = subprocess.run(command, cwd=ROOT, capture_output=True,
                                text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def test_std_library_only_without_site_packages(self):
        result = self.run_child("""
import sys
from dataclasses import dataclass
from pathlib import Path
import base_lib.common.std as S
assert S.dataclass is dataclass
assert S.Path is Path
assert len(S.date_now('%Y')) == 4
assert set(S.__all__) <= set(vars(S))
assert not {'pandas', 'openpyxl', 'xlsxwriter', 'tp', 'common_include'} & set(sys.modules)
@S.dataclass
class Example:
    items: list = S.field(default_factory=list)
assert Example().items == []
""", no_site=True)
        self.assertEqual(result.stdout, "")
        return

    def test_common_package_does_not_eagerly_import_groups(self):
        self.run_child("""
import sys
import base_lib.common
assert not any(name.startswith('base_lib.common.') for name in sys.modules)
assert 'pandas' not in sys.modules
""", no_site=True)
        return

    def test_core_facade_exports_original_objects(self):
        result = self.run_child(BLOCK_APPLICATION + """
from base_lib.common import base
from base_lib.core.base_classes import BaseObject, BaseString, Logger
from base_lib.core.base_container_classes import BaseList, BaseReaderWriter
assert base.BaseObject is BaseObject
assert base.BaseString is BaseString
assert base.BaseList is BaseList
assert base.BaseReaderWriter is BaseReaderWriter
assert base.Logger is Logger
assert set(base.__all__) <= set(vars(base))
assert 'base_lib.excel_utils.excel_creator' not in sys.modules
assert 'base_lib.etl.base_load' not in sys.modules
assert 'openpyxl' not in sys.modules
""")
        self.assertEqual(result.stdout, "")
        return

    def test_excel_facade_exports_original_objects(self):
        result = self.run_child(BLOCK_APPLICATION + """
from base_lib.common import excellib as X
from base_lib.excel_utils.excel_base import Condition, FillColor
from base_lib.excel_utils.excel_creator import create_excel
from base_lib.excel_utils.excel_updater import ExcelUpdater
assert X.Condition is Condition
assert X.FillColor is FillColor
assert X.create_excel is create_excel
assert X.ExcelUpdater is ExcelUpdater
assert set(X.__all__) <= set(vars(X))
assert 'base_lib.etl.base_load' not in sys.modules
""")
        self.assertEqual(result.stdout, "")
        return

    def test_etl_facade_preserves_foundation_contract(self):
        result = self.run_child(BLOCK_APPLICATION + """
from base_lib.common import etllib as E
from base_lib.etl.base_load import BaseLoad, DataFrameLoad, CSVLoad
from base_lib.etl.base_etl import LoadResult
assert E.BaseLoad is BaseLoad
assert E.DataFrameLoad is DataFrameLoad
assert E.CSVLoad is CSVLoad
assert E.LoadResult is LoadResult
assert set(E.__all__) <= set(vars(E))
assert 'base_lib.etl.prim_etl' not in sys.modules
assert 'base_lib.excel_utils.excel_creator' not in sys.modules
""")
        self.assertEqual(result.stdout, "")
        return

    def test_save_results_works_when_application_imports_blocked(self):
        self.run_child(BLOCK_APPLICATION + """
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import pandas as pd
from openpyxl import load_workbook
from base_lib.core.base_classes import BaseObject
with TemporaryDirectory() as directory:
    path = Path(directory) / 'report.xlsx'
    called = []
    def formatter(excel, df, sheet):
        excel.get_sheet(sheet)
        called.append(sheet)
        return
    tabs = {'Results': pd.DataFrame({'x': [1]}),
            'Empty': pd.DataFrame({'x': []}),
            'Summary': pd.DataFrame({'y': [2]})}
    with patch('base_lib.core.base_classes.bell', side_effect=AssertionError('Save failed')), patch('base_lib.core.base_classes.time.sleep', side_effect=AssertionError('Save failed')):
        BaseObject()._saveResults(tabs, path, formatter)
    workbook = load_workbook(path)
    try:
        assert workbook.sheetnames == ['Results', 'Summary']
        assert workbook['Results']['A2'].value == 1
        assert called == ['Results', 'Summary']
    finally:
        workbook.close()
""")
        return

    def test_etl_demo_import_does_not_run_or_read_csv(self):
        result = self.run_child(BLOCK_APPLICATION + """
from base_lib.etl import example_load
assert example_load.load.Name == 'Trades12'
assert example_load.load_csv.Name == 'Trades'
assert example_load.load.ObjectList is None
assert example_load.load_csv.ObjectList is None
""")
        self.assertEqual(result.stdout, "")
        return

    def test_graphics_module_import_without_matplotlib(self):
        result = self.run_child(BLOCK_APPLICATION + """
class BlockPlotting(MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] == 'matplotlib':
            raise AssertionError('Unexpected eager plotting import')
        return None
sys.meta_path.insert(0, BlockPlotting())
from base_lib.core.graphics_util import GraphicsUtil
from pandas import DataFrame
assert GraphicsUtil.__annotations__['df'] is DataFrame
assert GraphicsUtil().df is None
""")
        self.assertEqual(result.stdout, "")
        return

    def test_no_application_imports_in_reviewed_modules(self):
        names = [
            "core/base_classes.py", "core/base_container_classes.py",
            "core/graphics_util.py", "core/sys_utils.py", "core/PANDAS_UTILS.py",
            "core/parallel_execution.py", "core/trycatchfinally.py",
            "etl/base_etl.py", "etl/base_load.py", "etl/prim_etl.py", "etl/example_load.py",
            "excel_utils/excel_base.py", "excel_utils/excel_creator.py",
            "excel_utils/excel_updater.py", "common/std.py", "common/base.py",
            "common/etllib.py", "common/excellib.py",
        ]
        for name in names:
            with self.subTest(module=name):
                tree = ast.parse((ROOT / "base_lib" / name).read_text(encoding="utf-8-sig"))
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        modules = [alias.name for alias in node.names]
                    elif isinstance(node, ast.ImportFrom):
                        modules = [node.module or ""]
                    else:
                        continue
                    for module in modules:
                        self.assertNotIn(module.split(".")[0], ("common_include", "tp"))
                        self.assertNotEqual(module, "base_lib.core.files_include")
        return


if __name__ == "__main__":
    unittest.main()
