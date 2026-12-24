"""Phase 2 container regression tests; unittest and pytest compatible."""
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import pandas as pd
from pandas.testing import assert_frame_equal
from base_lib.core.base_classes import BaseObject, BaseInt, BaseFloat, BaseString
from base_lib.core.base_container_classes import (
    BaseContainer, BaseList, BaseDict, BaseSet, BaseTuple,
    BuySellSet, BaseDF, BaseFileObject, BaseReaderWriter,
)


@dataclass
class Record(BaseObject):
    Symbol: BaseString
    Quantity: BaseInt
    Price: BaseFloat
    Active: bool = False


class TestContainers(unittest.TestCase):
    def test_independent_storage_and_metadata(self):
        for cls in (BaseContainer, BaseList, BaseDict, BaseSet, BaseTuple, BaseDF):
            with self.subTest(cls=cls):
                first, second = cls(), cls()
                if cls is not BaseTuple:  # Empty tuples are immutable singletons.
                    self.assertIsNot(first.getBase(), second.getBase())
                self.assertTrue(first.isEmpty())
                self.assertFalse(first.getDebug())
                first.setHeader(["Value"])
                self.assertEqual(first.getHeader(), ["Value"])
        a, b = BaseList(), BaseList()
        a.append("x")
        self.assertTrue(b.isEmpty())

    def test_list_preserves_wrapper_convention(self):
        values = BaseList()
        values.append("x")
        item = BaseInt(3)
        values.append(item)
        self.assertIsInstance(values.getFirst(), BaseString)
        self.assertIs(list(values)[1], item)
        self.assertEqual(values.size(), 2)

    def test_remove_all_list_occurrences(self):
        values = BaseList()
        for v in ("x", "y", "x"):
            values.append(v)
        original = values.getBase()
        values.remove("x")
        self.assertIs(values.getBase(), original)
        self.assertEqual([v.getBase() for v in values], ["y"])

    def test_sort_does_not_mutate_and_explicit_empty(self):
        values = BaseList()
        values.append(BaseInt(3))
        values.append(BaseInt(1))
        self.assertEqual([v.getBase() for v in values.sort()], [1, 3])
        self.assertEqual([v.getBase() for v in values], [3, 1])
        self.assertEqual(values.sort(data=[]), [])
        self.assertIsNone(BaseList().sort())

    def test_dict_normalizes_wrapped_keys(self):
        values = BaseDict()
        values.append(BaseString("ABC"), 1)
        self.assertEqual(values.getValue("ABC"), 1)
        values.setKeyValue(BaseInt(7), "seven")
        self.assertEqual(values.getValue(BaseInt(7)), "seven")
        self.assertTrue(values._exists(BaseString("ABC")))
        self.assertEqual(values.getKeyList(), ["ABC", 7])
        values.remove(BaseString("ABC"))
        self.assertIsNone(values.getValue("ABC"))

    def test_dict_conversion_and_missing_nonstring_key(self):
        values = BaseDict().convertContainerToThis({"a": 1})
        values.convertContainerToThis(["b"])
        self.assertEqual(values.getBase(), {"a": 1, "b": None})
        self.assertIsNone(values.getValue(999, printErr=True))

    def test_set_duplicate_count_convention(self):
        values = BaseSet()
        self.assertTrue(values.append(7))
        self.assertFalse(values.append(7))
        self.assertFalse(values.append("7"))
        self.assertEqual(values.getCounts(7), 2)
        self.assertTrue(values.has([7]))
        self.assertTrue(values.hasOnly(7))
        self.assertEqual(values.getFirst(), "7")

    def test_set_multichar_membership_and_remove(self):
        values = BaseSet()
        values.append("ABC")
        values.append("ABC")
        self.assertTrue(values.has("ABC"))
        self.assertFalse(values.has("A"))
        values.remove("ABC")
        self.assertIsNone(values.getCounts("ABC"))
        self.assertTrue(values.isEmpty())
        self.assertTrue(values.append("ABC"))
        self.assertEqual(values.getCounts("ABC"), 0)

    def test_buy_sell_set_legacy(self):
        values = BuySellSet()
        values.append("B")
        self.assertTrue(values.isBuyOnly())
        self.assertFalse(values.multiBuyCounts())
        values.append("B")
        values.append("S")
        self.assertTrue(values.multiBuyCounts())
        self.assertTrue(values.isBuyAndSellSet())
        self.assertFalse(values.multiSellCounts())

    def test_tuple_append_and_remove(self):
        values = BaseTuple()
        values.append("a")
        old = values.getBase()
        values.append("b")
        values.append("a")
        self.assertEqual(old, ("a",))
        self.assertEqual(values.getBase(), ("a", "b", "a"))
        values.remove("a")
        self.assertEqual(values.getBase(), ("b",))


class TestDataFrames(unittest.TestCase):
    def test_record_export_preserves_primitives_and_order(self):
        values = BaseList()
        values.append(Record(BaseString("A"), BaseInt(0), BaseFloat(-25)))
        values.append(Record(BaseString("B"), BaseInt(2), BaseFloat(10)))
        df = values.export_class_data_to_df()
        self.assertEqual(df["Symbol"].tolist(), ["A", "B"])
        self.assertEqual(df["Quantity"].tolist(), [0, 2])
        self.assertEqual(df["Price"].tolist(), [-25.0, 10.0])
        self.assertEqual(df["Active"].tolist(), [False, False])
        self.assertEqual(df.index.tolist(), [0, 1])

    def test_empty_container_export(self):
        self.assertTrue(BaseList().export_class_data_to_df().empty)

    def test_plain_container_export_index(self):
        c = BaseContainer()
        c.append({"a": 1})
        c.append({"a": 2})
        self.assertEqual(c.export_class_data_to_df().index.tolist(), [0, 1])

    def test_dataframe_export_copy_and_append(self):
        c = BaseDF()
        c.setBase(pd.DataFrame({"a": [1]}))
        exported = c.export_class_data_to_df()
        exported.loc[0, "a"] = 9
        self.assertEqual(c.getFirst()["a"], 1)
        c.append({"a": 2})
        c.append(pd.DataFrame({"a": [3, 4]}))
        self.assertEqual(c.getBase()["a"].tolist(), [1, 2, 3, 4])

    def test_dataframe_remove_requires_index(self):
        c = BaseDF()
        with self.assertRaisesRegex(TypeError, "explicit row index"):
            c.remove(1)

    def test_list_backed_dataframe_and_symbol_search(self):
        c = BaseDF()
        item = Record(BaseString("A"), BaseInt(3), BaseFloat(2))
        c.setBase([item])
        self.assertIs(c.getDetailsBySymbol("A", Record), item)
        self.assertEqual(c.getDetailListBySymbol("A", Record).size(), 1)
        self.assertEqual(c.export_class_data_to_df().loc[0, "Quantity"], 3)
        c.append(item)
        self.assertEqual(c.size(), 2)

    def test_csv_export_preserves_existing_file_on_bad_header(self):
        c = BaseContainer()
        c.append({"a": 1})
        with TemporaryDirectory() as d:
            path = Path(d) / "test.csv"
            path.write_text("original", encoding="utf-8")
            with self.assertRaises(ValueError):
                c.saveToCSV(path, header=["a", "b"])
            self.assertEqual(path.read_text(encoding="utf-8"), "original")
            c.saveToCSV(path)
            self.assertEqual(pd.read_csv(path)["a"].tolist(), [1])


class TestReaderWriter(unittest.TestCase):
    def test_reader_initialization_and_dataframe_truth(self):
        c = BaseReaderWriter()
        self.assertIsNone(c.getDF())
        self.assertIsNone(c.column_map)
        self.assertIsNone(c.index_cols)
        empty = pd.DataFrame()
        c.setDataFrame(empty)
        self.assertIs(c.getDF(), empty)
        df = pd.DataFrame({"x": [1]})
        c.setDataFrame(df)
        self.assertIs(c.getDF(), df)

    def test_unique_rows_honors_explicit_columns(self):
        c = BaseReaderWriter()
        c.setDataFrame(pd.DataFrame({"a": [1, 1], "b": [1, 2]}))
        c.uniqueCols = ["a"]
        self.assertEqual(len(c.getUniqueRows()), 1)
        self.assertEqual(len(c.getUniqueRows([])), 1)
        self.assertEqual(len(c.getUniqueRows(["b"])), 2)

    def test_explicit_refresh_preserves_zero_false(self):
        c = BaseReaderWriter()
        c.cls = Record
        first = Record(BaseString("A"), BaseInt(0), BaseFloat(0))
        second = Record(BaseString("B"), BaseInt(2), BaseFloat(1))
        c.setBase([first, second])
        a = c.export_class_data_to_df()
        self.assertEqual(a["Quantity"].tolist(), [0, 2])
        self.assertEqual(a["Active"].tolist(), [False, False])
        self.assertTrue(pd.api.types.is_numeric_dtype(a["Price"]))
        first.Quantity.setBase(9)
        c.setBase([first])
        b = c.export_class_data_to_df(refresh=True)
        self.assertEqual(b["Quantity"].tolist(), [9])
        self.assertEqual(len(a), 2)

    def test_single_row_repeat_export_and_empty(self):
        c = BaseReaderWriter()
        c.cls = Record
        c.setBase([Record(BaseString("A"), BaseInt(1), BaseFloat(2))])
        assert_frame_equal(c.export_class_data_to_df(), c.export_class_data_to_df())
        c.setBase([])
        self.assertTrue(c.export_class_data_to_df(refresh=True).empty)
        self.assertIsNone(c.process(lambda row: row))
        self.assertIsNone(c.getDetailsBySymbol("A"))

    def test_process_returns_last_result(self):
        c = BaseReaderWriter()
        c.setBase([1, 2, 3])
        self.assertEqual(c.process(lambda x: x * 2), 6)

    def test_export_supports_custom_assign_formats_without_return(self):
        class CustomReader(BaseReaderWriter):
            def assignFormats(self):
                self.export_df["a"] = self.export_df["a"] * 2
        c = CustomReader()
        c.setBase(pd.DataFrame({"a": [3]}))
        self.assertEqual(c.export_class_data_to_df()["a"].tolist(), [6])

    def test_preassembled_export_df_is_not_discarded(self):
        reader = BaseReaderWriter()
        prepared = pd.DataFrame({"Symbol": ["A", "B"], "Quantity": [5, 7]})
        reader.export_df = prepared
        self.assertTrue(reader.getBase().empty)
        actual = reader.export_class_data_to_df()
        self.assertIs(actual, prepared)
        self.assertEqual(actual["Quantity"].tolist(), [5, 7])
        return

    def test_preassembled_single_row_without_backing_records(self):
        reader = BaseReaderWriter()
        reader.export_df = pd.DataFrame({"Symbol": ["A"]})
        actual = reader.export_class_data_to_df()
        self.assertEqual(actual["Symbol"].tolist(), ["A"])
        return

    def test_explicit_refresh_discards_preassembled_data(self):
        reader = BaseReaderWriter()
        reader.export_df = pd.DataFrame({"Symbol": ["A", "B"]})
        reader.setBase(pd.DataFrame({"Symbol": ["C"]}))
        self.assertEqual(reader.export_class_data_to_df()["Symbol"].tolist(), ["A", "B"])
        actual = reader.export_class_data_to_df(refresh=True)
        self.assertEqual(actual["Symbol"].tolist(), ["C"])
        return

    def test_multisheet_excel_with_preassembled_results(self):
        from base_lib.excel_utils.excel_creator import create_excel
        from openpyxl import load_workbook

        reader = BaseReaderWriter()
        reader.export_df = pd.DataFrame({"Symbol": ["A", "B"], "Quantity": [5, 7]})
        tabs = {"Results": reader, "Summary": pd.DataFrame({"Total": [12]})}
        calls = []

        def formatter(excel, df, sheet):
            # This reproduces the reported get_sheet call on each tab.
            worksheet = excel.get_sheet(sheet)
            self.assertIsNotNone(worksheet)
            calls.append(sheet)
            return

        with TemporaryDirectory() as d:
            path = Path(d) / "test.xlsx"
            create_excel(path, tabs, formatter)
            workbook = load_workbook(path, read_only=True)
            try:
                self.assertEqual(workbook.sheetnames, ["Results", "Summary"])
                self.assertEqual(list(workbook["Results"].values)[1:], [("A", 5), ("B", 7)])
                self.assertEqual(list(workbook["Summary"].values)[1:], [(12,)])
            finally:
                workbook.close()
        self.assertEqual(calls, ["Results", "Summary"])
        return

    def test_raw_dataframe_export(self):
        c = BaseReaderWriter()
        c.setBase(pd.DataFrame({"a": [1, 2]}))
        assert_frame_equal(c.export_class_data_to_df(), c.getBase())

    def test_file_backup_index_and_conversion(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "test.csv"
            path.write_text("Ticker,Quantity,Price,Active\nA,0,1.5,False\n", encoding="utf-8")
            c = BaseFileObject()
            c.setBase(path)
            c.column_map = {"Ticker": "Symbol"}
            rows = c.read(cls=Record, index_col="Symbol", skipfooter=0)
            self.assertEqual(rows[0].Symbol.getBase(), "A")
            self.assertEqual(rows[0].Quantity.getBase(), 0)
            self.assertEqual(c.df.index.tolist(), ["A"])
            self.assertEqual(Path(c.getOutFileName()).read_bytes(), path.read_bytes())

    def test_reader_read_without_class(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "test.csv"
            path.write_text("a,b\n1,2\n", encoding="utf-8")
            c = BaseReaderWriter()
            self.assertEqual(c.read(0, path, skipfooter=0)["a"].tolist(), [1])
            self.assertEqual(c.getDF()["b"].tolist(), [2])

    def test_reader_read_with_class(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "test.csv"
            path.write_text("Symbol,Quantity,Price,Active\nA,5,2.0,False\n", encoding="utf-8")
            c = BaseReaderWriter()
            c.cls = Record
            rows = c.read(0, path, skipfooter=0)
            self.assertEqual(rows[0].Quantity.getBase(), 5)
            self.assertEqual(c.getDetailsBySymbol("A").Price.getBase(), 2)
            self.assertEqual(c.getDF()["Symbol"].tolist(), ["A"])

    def test_delete_last_line_uses_configured_file(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "test.txt"
            path.write_text("first\nlast\n", encoding="utf-8")
            c = BaseFileObject()
            c.setBase(path)
            c.deleteLastLine()
            self.assertEqual(path.read_text(encoding="utf-8"), "first\n")


if __name__ == "__main__":
    unittest.main()
