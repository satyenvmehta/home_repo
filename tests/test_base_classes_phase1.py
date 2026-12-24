"""Regression tests for the Phase 1 core changes (unittest and pytest compatible)."""
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Optional
import unittest

import pandas as pd
from base_lib.core.base_classes import (
    BaseBool, BaseDate, BaseFloat, BaseInt, BaseMoney, BaseObject,
    BasePercentage, BasePrice, BaseString, Trade,
)


@dataclass
class Record(BaseObject):
    quantity: BaseInt
    price: Optional[BaseFloat] = None
    active: BaseBool = field(default_factory=lambda: BaseBool(True))
    label: BaseString = field(default_factory=lambda: BaseString("default"))
    calculated: int = field(init=False, default=7)


class TestCoreTypes(unittest.TestCase):
    def test_float_equality_raw(self):
        self.assertTrue(BaseFloat(2.5) == 2.5)
        self.assertFalse(BaseFloat(2.5) == 3)

    def test_float_inequality_raw(self):
        self.assertTrue(BaseFloat(2.5) != 3)
        self.assertFalse(BaseFloat(2.5) != 2.5)

    def test_float_equality_wrapped(self):
        self.assertEqual(BaseFloat(2.5), BaseFloat(2.5))
        self.assertNotEqual(BaseFloat(2.5), BaseFloat(3))
        self.assertEqual(BaseFloat(2), BaseInt(2))

    def test_float_arithmetic_remains_wrapped(self):
        self.assertEqual((BaseFloat(2) + 3).getBase(), 5)
        self.assertEqual((BaseFloat(2) / 4).getBase(), 0.5)

    def test_integer_division_legacy(self):
        self.assertEqual((BaseInt(5) / 2).getBase(), 2)

    def test_string_equality(self):
        self.assertEqual(BaseString("abc"), "abc")
        self.assertEqual(BaseString("abc"), BaseString("abc"))
        self.assertNotEqual(BaseString("abc"), "xyz")

    def test_wrapper_metadata_initialized(self):
        for wrapped in (BaseInt(0), BaseBool(False), BaseString("")):
            with self.subTest(wrapped=wrapped):
                self.assertFalse(wrapped.getDebug())
                wrapped.setHeader(["Value"])
                self.assertEqual(wrapped.getHeader(), ["Value"])

    def test_scalar_from_dict(self):
        self.assertEqual(BaseInt.from_dict({"_item": "1,234"}).getBase(), 1234)
        self.assertEqual(BaseFloat.from_dict({"_item": "2.5"}).getBase(), 2.5)
        self.assertFalse(BaseBool.from_dict({"_item": "false"}).getBase())

    def test_money_accounting_negative(self):
        self.assertEqual(BaseMoney.from_value("($1,234.50)").getBase(), -1234.5)
        self.assertEqual(BaseMoney("($1,234.50)").getBase(), -1234.5)

    def test_money_missing(self):
        for value in (None, pd.NA, float("nan"), "--", ""):
            with self.subTest(value=value):
                self.assertIsNone(BaseMoney.from_value(value))

    def test_price_rounding_and_percentage_conventions(self):
        self.assertEqual(BasePrice(2.2525).getBase(), 2.25)
        self.assertEqual(BasePercentage.from_value("0.25").getBase(), 0.25)


class TestDates(unittest.TestCase):
    def test_date_constructor_accepts_dates(self):
        self.assertEqual(BaseDate(date(2026, 12, 23)).getBase(), datetime(2026, 12, 23))
        self.assertEqual(BaseDate(datetime(2026, 12, 23, 8)).getBase(), datetime(2026, 12, 23, 8))

    def test_date_comparison(self):
        value = BaseDate("12/23/2026")
        self.assertEqual(value, date(2026, 12, 23))
        self.assertEqual(value, datetime(2026, 12, 23))
        self.assertEqual(value, "12/23/2026")
        self.assertLess(value, date(2026, 12, 24))
        self.assertGreater(value, "12/22/2026")
        self.assertNotEqual(value, "bad")

    def test_date_today(self):
        self.assertTrue(BaseDate(date.today()).isToday())
        self.assertFalse(BaseDate("invalid").isToday())

    def test_legacy_date_sentinel(self):
        self.assertEqual(str(BaseDate("--")), "01/01/1900")

    def test_date_error_message(self):
        with self.assertRaisesRegex(ValueError, "MM/DD/YYYY"):
            BaseDate("12/23/2026").to_dd_mm_yy("invalid")


class TestObjectMapping(unittest.TestCase):
    def test_any_annotation_preserves_value(self):
        @dataclass
        class Flexible(BaseObject):
            payload: Any
        self.assertEqual(Flexible.from_dict({"payload": 42}).payload, 42)

    def test_optional_wrappers_and_defaults(self):
        obj = Record.from_dict({"quantity": "-25", "price": "12.50", "extra": 99})
        self.assertIsInstance(obj.quantity, BaseInt)
        self.assertEqual(obj.quantity.getBase(), -25)
        self.assertIsInstance(obj.price, BaseFloat)
        self.assertEqual(obj.price.getBase(), 12.5)
        self.assertTrue(obj.active.getBase())
        self.assertEqual(obj.label.getBase(), "default")
        self.assertEqual(obj.calculated, 7)

    def test_already_wrapped_and_explicit_null(self):
        quantity = BaseInt(3)
        obj = Record.from_dict({"quantity": quantity, "active": None, "price": pd.NA})
        self.assertIs(obj.quantity, quantity)
        self.assertIsNone(obj.active)
        self.assertIsNone(obj.price)

    def test_defaults_not_shared(self):
        one = Record.from_dict({"quantity": 1})
        two = Record.from_dict({"quantity": 2})
        one.label.setBase("changed")
        self.assertEqual(two.label.getBase(), "default")

    def test_dataframe_preserves_primitive_values(self):
        obj = Record(BaseInt(0), BaseFloat(-25), BaseBool(False), BaseString(""))
        df, display = obj.toDF()
        self.assertEqual(df.loc[0, "quantity"], 0)
        self.assertEqual(df.loc[0, "price"], -25)
        self.assertFalse(df.loc[0, "active"])
        self.assertEqual(df.loc[0, "label"], "")
        self.assertIn("0:", display)
        self.assertIn("False:", display)

    def test_short_custom_header(self):
        df, display = Record(BaseInt(2)).toDF(header=["Quantity"])
        self.assertEqual(list(df.columns), ["Quantity"])
        self.assertEqual(df.loc[0, "Quantity"], 2)
        self.assertEqual(display, "2:")

    def test_original_trade_example(self):
        t = Trade.from_dict({"trade_id": "AAAA", "customer_id": "100", "amount": "$50.25", "active": "Y"})
        self.assertEqual(t.to_dict(), {"trade_id": "AAAA", "customer_id": 100, "amount": 50.25, "active": True})


if __name__ == "__main__":
    unittest.main()

