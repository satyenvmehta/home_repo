"""Workbook-level regression tests for Phase 5 Excel utilities."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import warnings

import pandas as pd
from openpyxl import load_workbook

from base_lib.excel_utils.excel_base import Condition, ConditionOp, FillColor, FileFont
from base_lib.excel_utils.excel_creator import ExcelCreator, create_excel
from base_lib.excel_utils.excel_updater import ExcelUpdater


class ExcelPhase5Tests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "report.xlsx"
        self.df = pd.DataFrame({"Symbol": ["AAPL", "MSFT"],
                                "Action": ['B_1_Buy', 'A"B'],
                                "Amount": [12.5, 25.0]})

    def read_workbook(self):
        wb = load_workbook(self.path)
        self.addCleanup(wb.close)
        return wb

    @staticmethod
    def rules(ws, cell_range):
        result = ws.conditional_formatting[cell_range]
        return result

    def create_source(self):
        create_excel(self.path, {"Results": self.df})
        return

    def test_multisheet_with_empty_middle_tab_and_callbacks(self):
        called = []

        def formatter(excel, df, sheet):
            called.append((sheet, list(excel.sheets)))
            excel.get_sheet(sheet)
            excel.conditional_format(sheet, "C2:C3",
                                     Condition(ConditionOp.GT, 10, FillColor.GREEN))
            return

        result = create_excel(self.path, {"Results": self.df,
                                         "Empty": self.df.iloc[:0],
                                         "History": self.df}, formatter)
        self.assertEqual(result, self.path)
        self.assertEqual(called, [("Results", ["Results"]),
                                  ("History", ["Results", "History"])])
        wb = self.read_workbook()
        self.assertEqual(wb.sheetnames, ["Results", "History"])
        for ws in wb:
            self.assertEqual(ws["C2"].value, 12.5)
            self.assertEqual(ws.freeze_panes, "B2")
            self.assertEqual(ws.auto_filter.ref, "A1:C3")
            self.assertEqual(self.rules(ws, "C2:C3")[0].operator, "greaterThan")
        return

    def test_all_empty_does_not_call_formatter(self):
        def formatter(*args):
            self.fail("Empty sheet must not call formatter")
            return
        create_excel(self.path, {"Empty": self.df.iloc[:0]}, formatter)
        wb = self.read_workbook()
        self.assertEqual(wb.sheetnames, ["Sheet1"])
        return

    def test_creator_fill_cell_preserves_value_formula_and_number_format(self):
        with pd.ExcelWriter(self.path, engine="xlsxwriter") as writer:
            excel = ExcelCreator(self.path, writer=writer)
            excel.add_sheet("Results", self.df)
            ws = excel.get_sheet("Results")
            fmt = excel.workbook.add_format({"num_format": "0.00"})
            ws.write_number("C2", 12.5, fmt)
            ws.write_formula("D2", "=C2*2")
            excel.fill_cell("Results", "C2", FillColor.GREEN)
            excel.fill_cell("Results", "D2", FillColor.YELLOW)
        wb = self.read_workbook()
        ws = wb["Results"]
        self.assertEqual(ws["C2"].value, 12.5)
        self.assertEqual(ws["C2"].number_format, "0.00")
        self.assertEqual(ws["D2"].value, "=C2*2")
        self.assertEqual(self.rules(ws, "C2")[0].formula, ["TRUE"])
        return

    def test_row_and_column_conditions_use_excel_coordinates(self):
        df = pd.DataFrame([[1] * 28, [2] * 28], columns=[f"col{i}" for i in range(28)])
        condition = Condition(ConditionOp.GT, 0, FillColor.GREEN)
        with warnings.catch_warnings():
            warnings.simplefilter("error", UserWarning)
            with pd.ExcelWriter(self.path, engine="xlsxwriter") as writer:
                excel = ExcelCreator(self.path, writer=writer)
                excel.add_sheet("Wide", df)
                excel.condition_format_row("Wide", df, 2, condition)
                excel.condition_format_col("Wide", df, "col27", condition)
        ws = self.read_workbook()["Wide"]
        self.assertEqual(self.rules(ws, "A2:AB2")[0].operator, "greaterThan")
        self.assertEqual(self.rules(ws, "AB2:AB3")[0].operator, "greaterThan")
        return

    def test_both_engines_support_every_condition(self):
        operations = [
            (ConditionOp.GT, 10, "greaterThan", ["10"]),
            (ConditionOp.LT, 10, "lessThan", ["10"]),
            (ConditionOp.GTE, 10, "greaterThanOrEqual", ["10"]),
            (ConditionOp.LTE, 10, "lessThanOrEqual", ["10"]),
            (ConditionOp.EQ, 10, "equal", ["10"]),
            (ConditionOp.BETWEEN, (10, 20), "between", ["10", "20"]),
            (ConditionOp.CONTAINS, 'A"B*', None, ['ISNUMBER(SEARCH("A""B*",B2))']),
            (ConditionOp.NOT_CONTAINS, 'A"B*', None, ['ISERROR(SEARCH("A""B*",B2))']),
            (ConditionOp.REGEX, '^A"B$', None, ['_xlfn.REGEXTEST(B2,"^A""B$")']),
        ]

        def populate(excel):
            for op, value, _, _ in operations:
                excel.conditional_format("Results", "B2:B3",
                                         Condition(op, value, FillColor.GREEN, FileFont.BOLD_ITALIC))
            return

        def check():
            wb = load_workbook(self.path)
            try:
                rules = self.rules(wb["Results"], "B2:B3")
                self.assertEqual(len(rules), len(operations))
                for rule, (_, _, operator, formulas) in zip(rules, operations):
                    self.assertEqual(rule.operator, operator)
                    self.assertEqual(rule.formula, formulas)
                    self.assertTrue(rule.dxf.font.b)
                    self.assertTrue(rule.dxf.font.i)
            finally:
                wb.close()
            return

        with pd.ExcelWriter(self.path, engine="xlsxwriter") as writer:
            excel = ExcelCreator(self.path, writer=writer)
            excel.add_sheet("Results", self.df)
            populate(excel)
        check()
        # Make a fresh workbook before testing updater rules.
        self.create_source()
        updater = ExcelUpdater(self.path)
        try:
            populate(updater)
            updater.save()
        finally:
            updater.workbook.close()
        check()
        return

    def test_each_font_style_both_engines(self):
        expected = [(FileFont.NORMAL, False, False), (FileFont.BOLD, True, False),
                    (FileFont.ITALIC, False, True), (FileFont.BOLD_ITALIC, True, True)]

        def populate(excel):
            for font, _, _ in expected:
                excel.conditional_format("Results", "C2:C3",
                                         Condition(ConditionOp.GT, 0, FillColor.RED, font))
            return

        def check():
            wb = load_workbook(self.path)
            try:
                rules = self.rules(wb["Results"], "C2:C3")
                self.assertEqual(len(rules), 4)
                for rule, (_, bold, italic) in zip(rules, expected):
                    font = rule.dxf.font
                    self.assertEqual(bool(font and font.b), bold)
                    self.assertEqual(bool(font and font.i), italic)
            finally:
                wb.close()
            return

        with pd.ExcelWriter(self.path, engine="xlsxwriter") as writer:
            excel = ExcelCreator(self.path, writer=writer)
            excel.add_sheet("Results", self.df)
            populate(excel)
        check()
        self.create_source()
        updater = ExcelUpdater(self.path)
        try:
            populate(updater)
            updater.save()
        finally:
            updater.workbook.close()
        check()
        return

    def test_updater_fill_range_single_cell_and_border_preserve_data(self):
        self.create_source()
        updater = ExcelUpdater(self.path)
        try:
            updater.fill_range("Results", "B2", FillColor.YELLOW)
            updater.fill_range("Results", "C2:C3", FillColor.GREEN)
            updater.border_used_range("Results")
            updater.save()
        finally:
            updater.workbook.close()
        ws = self.read_workbook()["Results"]
        self.assertEqual(ws["B2"].value, "B_1_Buy")
        self.assertEqual(ws["B2"].fill.fgColor.rgb, "FFFFFF00")
        self.assertEqual(ws["C3"].value, 25)
        self.assertEqual(ws["C3"].fill.fgColor.rgb, "FFCCFFCC")
        self.assertEqual(ws["C3"].border.bottom.style, "thin")
        return

    def test_direct_creation_of_header_only_and_zero_column_sheets(self):
        with pd.ExcelWriter(self.path, engine="xlsxwriter") as writer:
            excel = ExcelCreator(self.path, writer=writer)
            excel.add_sheet("Headers", self.df.iloc[:0])
            excel.add_sheet("NoColumns", pd.DataFrame())
            excel.border_all_sheets()
        wb = self.read_workbook()
        self.assertEqual(wb.sheetnames, ["Headers", "NoColumns"])
        self.assertEqual(wb["Headers"]["A1"].value, "Symbol")
        return

    def test_standalone_creator_save(self):
        excel = ExcelCreator(self.path)
        excel.add_sheet("Results", self.df)
        excel.add_sheet("History", self.df)
        excel.save()
        wb = self.read_workbook()
        self.assertEqual(wb.sheetnames, ["Results", "History"])
        return


if __name__ == "__main__":
    unittest.main()
