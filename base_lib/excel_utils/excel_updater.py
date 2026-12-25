# ============================================================
# excel_updater.py
# ============================================================

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.formatting.rule import CellIsRule, FormulaRule
from openpyxl.styles import PatternFill, Border, Side, Font

from base_lib.excel_utils.excel_base import ExcelFileBase, FillColor, Condition, ConditionOp, FileFont


@dataclass
class ExcelUpdater(ExcelFileBase):
    """
    Update-time Excel handler backed by openpyxl.
    Works on existing .xlsx files.
    """

    def __post_init__(self):
        self.workbook = load_workbook(self.path)
        # populate sheets dict
        self.sheets = {name: self.workbook[name] for name in self.workbook.sheetnames}

        # reusable border object
        thin = Side(style="thin")
        self._thin_border = Border(left=thin, right=thin, top=thin, bottom=thin)
        return

    # ----------------------------
    # Helpers
    # ----------------------------
    def _fill(self, color: FillColor) -> PatternFill:
        rgb = f"FF{color.value}"
        fill = PatternFill(start_color=rgb, end_color=rgb, fill_type="solid")
        return fill

    # ----------------------------
    # Base API implementations
    # ----------------------------
    def fill_cell(self, sheet: str, cell: str, color: FillColor) -> None:
        ws = self.get_sheet(sheet)
        ws[cell].fill = self._fill(color)
        return

    def fill_range(self, sheet: str, cell_range: str, color: FillColor) -> None:
        ws = self.get_sheet(sheet)
        fill = self._fill(color)
        cells = ws[cell_range]
        # openpyxl returns a single Cell for a single-cell reference.
        if ":" not in cell_range and not isinstance(cells, tuple):
            cells.fill = fill
        else:
            for row in cells:
                for cell in row:
                    cell.fill = fill
        return

    def fill_row(self, sheet: str, row: int, color: FillColor) -> None:
        ws = self.get_sheet(sheet)
        fill = self._fill(color)
        for c in range(1, ws.max_column + 1):
            ws.cell(row=row, column=c).fill = fill
        return

    def fill_column(self, sheet: str, col: int, color: FillColor) -> None:
        ws = self.get_sheet(sheet)
        fill = self._fill(color)
        for r in range(1, ws.max_row + 1):
            ws.cell(row=r, column=col).fill = fill
        return

    def conditional_format(self, sheet: str, cell_range: str, condition: Condition) -> None:
        ws = self.get_sheet(sheet)
        fill = self._fill(condition.color)

        op_map = {
            ConditionOp.GT: "greaterThan",
            ConditionOp.LT: "lessThan",
            ConditionOp.GTE: "greaterThanOrEqual",
            ConditionOp.LTE: "lessThanOrEqual",
            ConditionOp.EQ: "equal",
        }

        # NORMAL does not override an existing font; other styles are opt-in.
        font = None
        if condition.font != FileFont.NORMAL:
            font = Font(
                bold=condition.font in (FileFont.BOLD, FileFont.BOLD_ITALIC),
                italic=condition.font in (FileFont.ITALIC, FileFont.BOLD_ITALIC),
            )

        if condition.op == ConditionOp.BETWEEN:
            low, high = condition.value
            rule = CellIsRule(operator="between", formula=[str(low), str(high)],
                              fill=fill, font=font)
        elif condition.op in (ConditionOp.CONTAINS, ConditionOp.NOT_CONTAINS, ConditionOp.REGEX):
            formula = self._condition_formula(cell_range, condition)
            rule = FormulaRule(formula=[formula], fill=fill, font=font)
        else:
            rule = CellIsRule(operator=op_map[condition.op], formula=[str(condition.value)],
                              fill=fill, font=font)

        ws.conditional_formatting.add(cell_range, rule)
        return

    def border_used_range(self, sheet: str) -> None:
        ws = self.get_sheet(sheet)
        max_row = ws.max_row
        max_col = ws.max_column
        if max_row <= 0 or max_col <= 0:
            return

        for r in range(1, max_row + 1):
            for c in range(1, max_col + 1):
                ws.cell(row=r, column=c).border = self._thin_border
        return

    def save(self) -> None:
        self.workbook.save(self.path)
        return
