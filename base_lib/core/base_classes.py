import inspect
import math

from dataclasses import MISSING, dataclass, field, fields
from pprint import pprint

import pandas as pd
from pandas import DataFrame
from datetime import date, datetime

import time

import os
import logging
from threading import RLock


def bell():
    import tkinter as tk
    root = tk.Tk()
    root.bell()
    return
# ============================================================
# Common missing-value helper
# ============================================================
from types import UnionType
from typing import get_type_hints, Any, Union, get_args, get_origin

def is_missing(value: Any) -> bool:
    """Recognize scalar missing values; ambiguous missing-value checks fall back to False."""
    if value is None:
        return True

    try:
        return bool(pd.isna(value))
    except Exception:
        return False

def getTodayYYYYMMDD():
    # print({"DEBUG:" : type(dt) } )
    dt1 = datetime.today().strftime('%Y%m%d') 
    return dt1

def sleep_sec(s):
    time.sleep(s)
    return

def to_float(v):
    if v in ("", None):
        return None
    return float(v)


def to_int(v):
    if v in ("", None):
        return None
    return int(v)
#
from base_lib.core.sys_utils import Today

@dataclass
class Rectangle:
    height: float
    width: float

@dataclass
class Square(Rectangle):
    side: float

    def __post_init__(self):
        super().__init__(self.side, self.side)


@dataclass
class BaseObject:
    # _item : any = None
    """Foundation for dataclass records, scalar wrappers and reusable utilities.

    A composite record stores its own fields; scalar wrappers store their value
    in _item. Keep getBase/setBase as the common access interface.
    """
    def setBase(self, base_val):
        """Store the underlying value; subclasses may normalize it."""
        self._item = base_val
        return
    def _init_none(self):
        self.setBase(None)
        return

    def setClassMembers(self):
        """Initialize shared debug and header state for each object."""
        self.resetDebug()
        self.setHeader()
        return
    def __post_init__(self):
        self._init_none()
        self.setClassMembers()
        return

    def setHeader(self, head=None):
        self._header = head
        return

    def getBase(self):
        """Return the underlying _item without formatting or conversion."""
        return self._item
    def equals(self, other):
        if isinstance(other, BaseObject):
            other = other.getBase()
        res = self.getBase() == other
        return res

    def isNaN(self):
        from math import isnan
        return isnan(self.getBase())

    def setDebug(self, flag=True):
        self._debug_flag = flag
        return
    def resetDebug(self):
        self.setDebug(False)
        return
    def getDebug(self):
        return self._debug_flag

    def valid_number_value(self):
        if self.getBase() == '--':
            return False
        if str(self.getBase()).upper() == 'NAN':
            return False
        return True
    def remove_commas(self):
        if isinstance(self.getBase(), str):
            self.setBase(self.getBase().replace(",", ""))
        return

    def remove_dollarsign(self):
        if isinstance(self.getBase(), str):
            self.setBase(self.getBase().replace("$", ""))
        return

    def replace_paran_to_neg(self):
        if isinstance(self.getBase(), str):
            self.setBase(self.getBase().replace("(", "-"))
            self.setBase(self.getBase().replace(")", ""))
        return

    def __eq__(self, other):
        if isinstance(other, BaseObject):
            return self.getBase() == other.getBase()
        res = self.getBase() == other
        return res

    def __lt__(self, other):
        if isinstance(other, BaseObject):
            other = other.getBase()
        return self.getBase() < other

    def __add__(self, other):
        if isinstance(other, BaseObject):
            other = other.getBase()
        return self.getBase() + other

    def to_str(self):
        return str(self.getBase())

    def print(self):
        pprint(self)

    def pretty_print_members(self, include_methods=False):
        """Print all members of the class instance in a pretty format."""
        if include_methods:
            # Get all members including methods
            members = inspect.getmembers(self)
            pprint(members)
        else:
            # Print only instance attributes
            pprint(self.to_dict())
        return

    def debug(self, str_val):
        if self.getDebug():
            print(str_val)

    def is_file_locked(self, file_path):
        import psutil
        for proc in psutil.process_iter(['open_files']):
            try:
                for item in proc.info['open_files'] or []:
                    if item.path == file_path:
                        return True
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return False

    def is_file_in_use(self, fullFileName):
        return self.is_file_locked(file_path=fullFileName)

    def _saveResults(self, listOfInterest, fileName, custom_formatter_method=None):
        if listOfInterest is None:
            print("Nothing to save")
            return

        # import common_include as C
        try:
            # C.create_excel(fileName, listOfInterest, custom_formatter_method)
            # Local import avoids circular dependency
            from base_lib.excel_utils.excel_creator import create_excel

            # Existing processing
            create_excel(fileName, listOfInterest, custom_formatter_method)
        except:
            bell()
            print("------------------------------------------------")
            print("Please close file ", fileName)
            print("------------------------------------------------")

            bell()
            time.sleep(15)
        return

    def _toListOfDict(self):
        dictVal = list(self.__dict__.items())
        return dictVal

    def getBaseObjectMembers(self):
        # return ['_item', '_debug_flag', '_header' ]
        return ['_debug_flag', '_header']

    def remove_extra_columns(self, df, extra_cols=None):
        all_extra_cols = self.getBaseObjectMembers()
        if extra_cols:
            all_extra_cols = all_extra_cols + extra_cols
        for col_name in all_extra_cols:
            if col_name in df.columns:
                df.drop(col_name, axis=1, inplace=True)
        return

    def getClassMembers(self, cls):
        members = {f.name: f.type for f in fields(cls)}
        # for member, mtype in self._members.items():
        #     if mtype is BaseTradePrice:
        return members
    # def getClassMembers(self):
    #     return self._members

    def getLocalMembers(self):
        user_defined_members = []
        for name, value in self.__dict__.items():
            if not name.startswith('__'):
                user_defined_members.append(name)
        return user_defined_members

    def toListOfDict(self):
        bo = self.getBaseObjectMembers()
        dictVal = self._toListOfDict()
        for bitem in bo:
            for item in dictVal:
                if item[0] == bitem:
                    dictVal.remove(item)
        return dictVal

    def getHeader(self):
        if self._header:
            return self._header
        return self.classMemberHeader()

    def classMemberHeader(self):
        """Build and cache the default column names from record members."""
        lm = self.toListOfDict()
        header = []
        # self.setHeader()
        for m in lm:
            header.append(m[0])

        self.setHeader(header)
        return header

    def toDF(self, sep=":", header=None):
        """Export one row, using primitive values for wrapped fields."""
        # Preserve custom headers, including the existing short-header behavior.
        if not header:
            header = self.getHeader()
        row = {}
        display = []
        for name, (_, value) in zip(header, self.toListOfDict()):
            # Pandas should receive primitive values, not BaseFloat/BaseInt objects.
            if isinstance(value, BaseObjectItem):
                value = value.getBase()
            row[name] = value
            # Missing data is blank, but zero and False are meaningful values.
            display.append("" if is_missing(value) else str(value))
        message = sep.join(display) + sep if display else ""
        return pd.DataFrame([row]), message

    def _postRowRead(self):  # To Support Reading CVS file reading a row and process each row
        pass

    def export_class_data_to_df(self):
        df = DataFrame()
        df = pd.concat([df, self.toDF()[0]], ignore_index=True)
        return df

    # def to_dict(self):
    #     return {
    #         k: v
    #         for k, v in self.__dict__.items()
    #         if not k.startswith("_")
    #     }
    def to_dict(self) -> dict:
        """Export public attributes, unwrapping scalar fields one level only."""
        return {
            name: (
                value.getBase()
                if isinstance(value, BaseObjectItem)
                else value
            )
            for name, value in self.__dict__.items()
            if not name.startswith("_")
        }

    def to_json(self):
        import json
        return json.dumps(self.to_dict())

    def to_redis_dict(self):
        """Prepare a flat dictionary by replacing None with an empty string."""
        return {
            k: "" if v is None else v
            for k, v in self.to_dict().items()
        }


    # def to_dict(self):
    #     """ Return all attributes of the object as a dictionary """
    #     return vars(self)  # or self.__dict__

    @classmethod
    def from_dict(cls, d: dict):
        """Construct a dataclass from field names, ignoring unknown keys.

        Omitted fields retain declared defaults; explicit missing values become
        None. Wrapper annotations delegate conversion to from_value.
        """
        field_types = get_type_hints(cls)
        mapped = {}
        for f in fields(cls):
            # Non-init fields are computed by the dataclass, not constructor inputs.
            if not f.init:
                continue
            # Let dataclass defaults/default factories run for omitted fields.
            if f.name not in d and (f.default is not MISSING or f.default_factory is not MISSING):
                continue
            mapped[f.name] = cls.convert_value(d.get(f.name), field_types.get(f.name, f.type))
        return cls(**mapped)

    @classmethod
    def convert_value(cls, value: Any, target_type: Any):
        """Convert a value using its target wrapper type when one is available."""
        if is_missing(value):
            return None

        # Handle Optional[T] and T | None without changing other unions.
        args = get_args(target_type)
        if get_origin(target_type) in (Union, UnionType) and type(None) in args:
            non_none = [arg for arg in args if arg is not type(None)]
            if len(non_none) == 1:
                target_type = non_none[0]

        if hasattr(target_type, "from_value"):
            # Avoid converting an object that already has the correct wrapper type.
            if isinstance(target_type, type) and isinstance(value, target_type):
                return value
            return target_type.from_value(value)
        return value

@dataclass
class BaseObjectItem(BaseObject):
    """Base for scalar wrappers around a single underlying _item value.

    Subclasses can customize from_value for parsing and __post_init__ for
    constructor normalization.
    """
    _item: any

    @classmethod
    def from_dict(cls, d: dict):
        """Build a scalar wrapper from its underlying _item value."""
        return cls.from_value(d.get("_item"))
    def __post_init__(self):
        # super().__post_init__()
        self.setClassMembers()
        return

    @classmethod
    def from_value(cls, value):
        """
        Default implementation.
        Most subclasses won't need to override this.
        """
        return cls(value)

    @classmethod
    def get_clean_value(cls, value: Any):
        """Strip common input decorations and recognize blank or '--' input."""
        clean_value = (
            str(value)
            .replace(",", "")
            .replace("$", "")
            .replace("*", "")
            .strip()
        )
        if clean_value == "" or clean_value == "--":
            return None
        return clean_value

    def to_df(self) -> pd.DataFrame:
        return pd.DataFrame(
            [row.to_dict() for row in self.getBase()]
        )

@dataclass
class BaseBool(BaseObjectItem):
    """Boolean wrapper. Use from_value for textual true/false input."""
    def __post_init__(self):
        super().__post_init__()
        self.setBase(bool(self.getBase()))
        return
    def __str__(self):
        return "{:7}".format(self.getBase())

    @classmethod
    def from_value(cls, value: Any):
        """Parse common true/false spellings before falling back to bool(value)."""
        if is_missing(value):
            return None

        if isinstance(value, bool):
            return cls(_item=value)

        clean_value = str(value).strip().lower()

        if clean_value in ("true", "t", "1", "yes", "y"):
            return cls(_item=True)

        if clean_value in ("false", "f", "0", "no", "n"):
            return cls(_item=False)

        return cls(_item=bool(value))

@dataclass
class BaseInt(BaseObjectItem):
    """Integer wrapper with conversion, arithmetic and Excel display metadata."""
    def __post_init__(self):
        super().__post_init__()
        self.remove_commas()
        if not self.valid_number_value():
            self.setBase(0)
            return
        self.remove_dollarsign()
        self.setBase(int(float(self.getBase())))
        return
    def __str__(self):
        return "{:7}".format(self.getBase())
    def __add__(self, other):
        if isinstance(other, BaseInt):
            other = other.getBase()
            return BaseInt(self.getBase() + other)
        return BaseInt(self.getBase() + other)
    def __sub__(self, other):
        if isinstance(other, BaseInt):
            other = other.getBase()
            return BaseInt(self.getBase() - other)
        return BaseInt(self.getBase() - other)
    def __mul__(self, other):
        if isinstance(other, BaseInt):
            other = other.getBase()
            return BaseInt(self.getBase() * other)
        return BaseInt(self.getBase() * other)
    def __truediv__(self, other):
        """Preserve the original integer result (fractional part is truncated)."""
        if isinstance(other, BaseInt):
            other = other.getBase()
            return BaseInt(self.getBase() / other)
        return BaseInt(self.getBase() / other)
    def __eq__(self, other):
        if isinstance(other, BaseInt):
            other = other.getBase()
            return self.getBase() == other
        return self.getBase() == other
    def __lt__(self, other):
        if isinstance(other, BaseInt):
            other = other.getBase()
            return self.getBase() < other
        return self.getBase() < other
    def __gt__(self, other):
        if isinstance(other, BaseInt):
            other = other.getBase()
            return self.getBase() > other
        return self.getBase() > other
    def __le__(self, other):
        if isinstance(other, BaseInt):
            other = other.getBase()
            return self.getBase() <= other
        return self.getBase() <= other
    def __ge__(self, other):
        if isinstance(other, BaseInt):
            other = other.getBase()
            return self.getBase() >= other
        return self.getBase() >= other
    def __ne__(self, other):
        if isinstance(other, BaseInt):
            other = other.getBase()
            return self.getBase() != other
        return self.getBase() != other
    format_str = {'num_format': '#,##0'}

    @classmethod
    def from_value(cls, value: Any):
        """Convert a cleaned value to BaseInt, or return None on invalid input."""
        if is_missing(value):
            return None
        cv = BaseObjectItem.get_clean_value(value)
        if cv is None:
            return None
        if cv == "":
            return None
        try:
            cv = int(float(cv))
        except ValueError:
            print("Invalid integer : .." + str(cv) + "..")
            return None

        return cls(_item=int(cv))

@dataclass
class MyInteger(int, BaseObject):  # Assuming OtherClass is defined elsewhere
    def __new__(cls, value):
        # You can implement custom behavior here if needed
        return super().__new__(int, value)

@dataclass
class BaseFloat(BaseObjectItem):
    """Floating-point wrapper with arithmetic, rounding and comparison helpers."""
    def __post_init__(self):
        super(BaseFloat, self).__post_init__()
        self.remove_commas()
        self.setPrecs()
        if not self.valid_number_value():
            self.setBase(0)
            return
        try:
            val = self.getBase()
            self.setBase(float(val))
        except:
            print("Invalid float " + str(val))
        return
    def setPrecs(self, pres=2):
        self.pres = pres
        return

    def isPositive(self):
        return self.getBase() > 0
    def isNegative(self):
        return self.getBase() < 0
    def isZero(self):
        return self.getBase() == 0

    def toInt(self):
        return int(round(self.getBase(), 0))
    def getBase(self):
        return super().getBase()
    def setBase(self, val):
        super().setBase(val)
        return

    def roundup(self, n=1):
        mult = 10 ** n
        return math.ceil(self.getBase() * mult) / mult

    def rounddown(self, n=1):
        mult = 10 ** n
        return math.floor(self.getBase() * mult) / mult

    def roundit(self):
        self.setBase(round(self.getBase(), self.pres))
        return self.getBase()

    def zero(self):
        self.setBase(0)
        return

    def isNaN(self):
        return math.isnan(self.getBase())

    def __mul__(self, other):
        if isinstance(other, BaseFloat):
            other = other.getBase()
        return BaseFloat(self.getBase() * other)
    def __truediv__(self, other):
        if isinstance(other, BaseFloat):
            other = other.getBase()
            return BaseFloat(self.getBase() / other)
        return BaseFloat(self.getBase() / other)
    def __add__(self, other):
        if isinstance(other, BaseFloat):
            other = other.getBase()
        return BaseFloat(self.getBase() + other)
    def __sub__(self, other):
        if isinstance(other, BaseFloat):
            other = other.getBase()
            return BaseFloat(self.getBase() - other)
        return BaseFloat(self.getBase() - other)
    def __gt__(self, other):
        if isinstance(other, BaseFloat):
            other = other.getBase()
            return self.getBase() > other
        return self.getBase() > other
    def __lt__(self, other):
        if isinstance(other, BaseFloat):
            other = other.getBase()
            return self.getBase() < other
        return self.getBase() < other
    def __eq__(self, other):
        """Compare underlying values rather than wrapper identities."""
        if isinstance(other, BaseObjectItem):
            other = other.getBase()
        return self.getBase() == other
    def __ne__(self, other):
        """Keep inequality consistent with the equality operator."""
        return not self == other

    def __str__(self):
        pres = self.pres
        format_str = "{:10." + str(pres) + "f}"
        return format_str.format(self.getBase())

    format_str =  {'num_format': '#,##0.00'}
    @classmethod
    def from_value(cls, value: Any):
        if is_missing(value):
            return None
        if value is None:
            return None
        cv = BaseObjectItem.get_clean_value(value)
        if cv is None:
            return None

        return cls(_item=float(cv))


@dataclass
class BasePercentage(BaseFloat):
    """Percentage wrapper; retains the supplied numeric scale without rescaling."""
    def __post_init__(self):
        super().__post_init__()
        return
    def __str__(self):
        try:
            res = super().__str__() + "%"
        except:
            print("Error BasePercentage " + str(self.getBase()))
            return "None"
        return res

    format_str =  {'num_format': '0.0%'} #"{:.2%}"

    @classmethod
    def from_value(cls, value: Any):
        if is_missing(value):
            return None

        # clean_value = str(value).replace("%", "").replace(",", "").strip()
        clean_value = BaseObjectItem.get_clean_value(value)
        if clean_value is None:
            return None

        if clean_value == "" or clean_value == "--":
            return None
        
        try:
            clean_value = float(clean_value)
        except ValueError:
            print("Invalid percentage " + str(clean_value))
            return None

        return cls(_item=(clean_value))

@dataclass
class BaseString(BaseObjectItem):
    """String wrapper with padded display and trimmed factory conversion."""
    def __post_init__(self):
        super().__post_init__()
        return

    def isNaN(self):
        nan_s = str(self.getBase())
        return nan_s == 'nan'

    def __str__(self):
        return "{:<10}".format(str(self.getBase()))

    def __eq__(self, other):
        if isinstance(other, BaseObjectItem):
            other = other.getBase()
        return self.getBase() == other

    @classmethod
    def from_value(cls, value: Any):
        if is_missing(value):
            return None

        return cls(_item=str(value).strip())

@dataclass
class BaseMoney(BaseFloat):
    """Money wrapper supporting dollar signs, commas and accounting negatives."""
    def __post_init__(self):
        self.remove_dollarsign()
        self.replace_paran_to_neg()
        super().__post_init__()
        self.currency_code = "$"
        return
    def __str__(self):
        try:
            val = "{0}{1:10.2f}".format(self.currency_code, self.getBase())
            return val
        except:
            print("BaseMoney _str_ " + str(self.getBase()))
            return "None"
    format_str = {'num_format': '$#,##0.00'}

    @classmethod
    def from_value(cls, value):
        """Parse plain or formatted money, including accounting-style negatives."""
        if is_missing(value):
            return None

        cv = BaseObjectItem.get_clean_value(value)
        if cv is None or cv.startswith("Upd"):
            return None
        # Accounting statements represent negative amounts with parentheses.
        if cv.startswith("(") and cv.endswith(")"):
            cv = "-" + cv[1:-1].strip()
        try:
            cv = float(cv)
        except ValueError:
            print("Invalid money : .." + str(cv) + "..")
            return None
        return cls(_item=cv)

@dataclass
class BasePrice(BaseFloat):
    """Price wrapper rounded to two decimal places during construction."""
    def __post_init__(self):
        super().__post_init__()
        if self.getBase() is None:
            self.setBase(0)
            return
        self.setBase(round(self.getBase(), 2))
        return

    def isPennyStock(self, penny=1.0):
        return self.getBase() < penny
        # return self < BasePrice(3.0)
    def __mul__(self, other):
        if isinstance(other, BasePrice):
            other = other.getBase()
        return BasePrice(self.getBase() * other)


@dataclass
class BaseDate(BaseObjectItem):
    """Date wrapper backed by datetime, accepting MM/DD/YYYY, date or datetime."""
    def __post_init__(self):
        super().__post_init__()
        self.date_format = "%m/%d/%Y"
        value = self.getBase()
        if isinstance(value, datetime):
            return
        if isinstance(value, date):
            self.setBase(datetime.combine(value, datetime.min.time()))
            return
        # Retain the legacy placeholder date for existing callers.
        if isinstance(value, str) and value == "--":
            value = "01/01/1900"
        try:
            self.setBase(datetime.strptime(value, self.date_format))
        except (TypeError, ValueError):
            print("Incorrect value " + str(value))
            self.setBase(None)

    def getNoDaysFromToday(self):
        """Return signed days relative to today; past values are negative."""
        try:
            noDays = self.getBase() - BaseDate(Today()).getBase()
        except:
            from datetime import timedelta
            noDays = timedelta(0)
            print("getNoDaysFromToday: Error with " + str(self.getBase()))

        return noDays.days

    def isOlderThan(self, noOfDays):
        noOfDaysFromToday = self.getNoDaysFromToday()
        if noOfDaysFromToday *-1 > noOfDays:
            return True
        return False

    def __str__(self):
        try:
            val = self.getBase().strftime(self.date_format)
        except:
            print("Invalid date " + str(self.getBase()))
            return "01/01/1900"
        return val

    def to_dd_mm_yy(self, other):
        try:
            return datetime.strptime(other, self.date_format)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid date format. Expected 'MM/DD/YYYY', got: {other}") from exc
    def _comparison_value(self, other):
        """Normalize supported date operands to datetime for comparison."""
        if isinstance(other, BaseDate):
            return other.getBase()
        if isinstance(other, datetime):
            return other
        if isinstance(other, date):
            return datetime.combine(other, datetime.min.time())
        if isinstance(other, str):
            try:
                return datetime.strptime(other, self.date_format)
            except ValueError:
                return NotImplemented
        return NotImplemented

    def __lt__(self, other):
        other = self._comparison_value(other)
        if other is NotImplemented:
            return NotImplemented
        return self.getBase() < other
    def __eq__(self, other):
        other = self._comparison_value(other)
        if other is NotImplemented:
            return NotImplemented
        return self.getBase() == other
    def __gt__(self, other):
        other = self._comparison_value(other)
        if other is NotImplemented:
            return NotImplemented
        return self.getBase() > other

    def isToday(self):
        """Compare calendar dates, ignoring the time component."""
        value = self.getBase()
        return value is not None and value.date() == date.today()



class Logger:
    """Reusable logger that prevents duplicate handlers."""

    _handler_lock = RLock()

    def __init__(self, name: str, log_file: str = "app.log"):

        self.logger = logging.getLogger(name)
        self.logger.setLevel(logging.DEBUG)

        destination = os.path.normcase(
            os.path.abspath(log_file)
        )

        formatter = logging.Formatter(
            "%(asctime)s - %(name)s - "
            "%(levelname)s - %(message)s"
        )

        with self._handler_lock:

            # Check if a handler for this file already exists.
            has_file = any(
                isinstance(h, logging.FileHandler)
                and os.path.normcase(h.baseFilename) == destination
                for h in self.logger.handlers
            )

            # Check if a console handler already exists.
            has_console = any(
                isinstance(h, logging.StreamHandler)
                and not isinstance(h, logging.FileHandler)
                for h in self.logger.handlers
            )

            if not has_console:
                console_handler = logging.StreamHandler()
                console_handler.setLevel(logging.INFO)
                console_handler.setFormatter(formatter)
                self.logger.addHandler(console_handler)

            if not has_file:
                file_handler = logging.FileHandler(log_file)
                file_handler.setLevel(logging.DEBUG)
                file_handler.setFormatter(formatter)
                self.logger.addHandler(file_handler)

        return

    def get_logger(self):
        return self.logger

@dataclass
class MyObject(BaseObject):
    name: BaseString
    date_field : BaseDate

    def __post_init__(self):
        self.setClassMembers()
        self.date_field = BaseDate(self.date_field)
        return

    def __eq__(self, other):
        if self.name == other:
            return True
        return False

@dataclass
class MyObject2(BaseObject):
    name: BaseString
    date_field : BaseDate


objects = [
    MyObject(BaseString("Object1"), "01/15/2023"),
    MyObject(BaseString("Object2"), "02/10/2024"),
    MyObject(BaseString("Object3"), "09/20/2020"),
    MyObject(BaseString("Object2"), "12/10/2024"),
]

def sort_example():
    sorted_objects = sorted(objects, key=lambda x: x.date_field)

    # Print the sorted list
    for obj in sorted_objects:
        print(obj.name)
        print(obj.date_field)

@dataclass
class cmpdObj(BaseObject):
    ticker:str
    bs : str

def DbgBaseDate():
    a = "11/23/2024"
    b = "04/23/2025"
    a1 = BaseDate(a)
    for dt in [a, b]:
        db = BaseDate(dt)
        print(str(db))
        print(db.getNoDaysFromToday())
        print(db.isOlderThan(90))
    if a1.isOlderThan(90):
        print(True)
    b1 = BaseDate(b)
    if a1 == b:
        print(True)
    else:
        print(False)
    if a1 < b:
        print(True)
    if a1 > b:
        print(True)
    else:
        print(False)
    print(a1.getNoDaysFromToday())
    z = BaseDate(None)
    print(z.getNoDaysFromToday())
    a = "03/20/2020"
    b = "01/20/2021"
    b = "12/01/2020"
    print(BaseDate(a))
    print(str(BaseDate(a)))
    print(getTodayYYYYMMDD())
    return

def DbgBaseFltMnyPerc():
    x = BaseFloat(10.234)
    print(str(x))
    x = BaseMoney(100.226)
    print(str(x))
    x = BasePercentage(10.234)
    print(str(x))

    x = BaseFloat(10.234)
    print(str(x))
    x = BasePercentage(10.234)
    print(str(x))
    x = BaseMoney(10.245)
    print(str(x))

    x = BaseMoney(100.226)
    print(str(x))

    return

@dataclass
class TestStrObj:
    a : BaseString
    def __post_init__(self):
        self.a = BaseString(self.a)
        return

@dataclass
class MyDate(BaseObject):
    date_field : BaseDate
    def __post_init__(self):
        self.date_field = BaseDate(self.date_field)
        return

def DbgBasics():
    DbgBaseFltMnyPerc()
    d = MyDate('03/03/2020')
    x = TestStrObj('AA')

    x = int(5.4)
    print(x)
    x = BaseInt(6.50)
    print(str(x))
    y = BaseString("A")
    print(str(x))
    return

def DbgComposite():
    bs = BaseBuySell("BO")
    print(bs.isBuy())
    ma = MyObject2("Object1", "01/15/2023")
    ma.toDF()
    sort_example()
    a =BaseCustomStatus('Open')
    print(str(a))
    sort_example()

    return

def round_up_down_Dbg():
    val = 3.14159
    prec = 2

    f = BaseFloat(val)
    print(f.roundup(prec))
    print(f.rounddown(prec))
    print(f.roundit())

    return

def Dbg_save_file():
    a = BaseObject()
    # Sample data: Replace this with your actual data loading process
    data = {
        'symbol': ['AAPL', 'AAPL', 'GOOGL', 'GOOGL', 'MSFT', 'MSFT', 'TSLA', 'TSLA'],
        'date': ['2023-01-01', '2023-06-01', '2023-01-01', '2022-11-01', '2023-01-01', '2022-10-01', '2023-01-01',
                 '2022-08-01'],
    }

    # Convert to DataFrame
    df = pd.DataFrame(data)

    # listOfInterest = {'Results': [],  'Errors': []}
    listOfInterest = {"DF": df, "DF2" : df }
    a._saveResults(listOfInterest, alt_output_file) #, altFilename=alt_output_file)
    return

def DbgLogger():

    # Instantiate the Logger class
    logger = Logger("MyApp").get_logger()

    # Log messages
    logger.info("This is an info message")
    logger.error("This is an error message")
    logger.debug("This is a debug message")
    return

def howToInstallThisLib():
    # pip install -e .
    # pip install -e .[dev]
    # pip install -e .[test]

    # Following two steps - to build and install on lib side
    # pwd
    # G:\My Drive\Software\PycharmProjects\base_lib
    # python setup.py sdist bdist_wheel
    # '''
    # python.exe -m pip install --force-reinstall .\dist\base_lib-0.1.1-py3-none-any.whl
    # '''

    # On App side - restart app to get latest changes
    return

@dataclass
class Trade(BaseObject):
    trade_id: BaseString = None
    customer_id: BaseInt = None
    amount: BaseMoney = None
    # symbol: BaseTradeSymbol = None
    active: BaseBool = None

def test_each_base_type_from_dict():
    row = {
        "trade_id": "AAAA",
        "customer_id": "100",
        "amount": "$50.25",
        # "symbol": "msft",
        "active": "Y",
    }

    trade = Trade.from_dict(row)

    print(trade.trade_id._item)  # AAAA
    print(trade.customer_id.getBase())  # 100
    print(trade.amount.getBase())  # 50.25
    # print(trade.symbol)  # MSFT
    print(trade.active.getBase())  # True


def validate_file_exists(file_name):
    fileName = r"G:\My Drive\vepar\output-Jul-15.xlsx"
    Dbg_save_file(fileName)
    return 

def Dbg_save_file(fileName: any):
    b = BaseObject()
    listOfInterest = {'Results': []}
    b._saveResults(listOfInterest=listOfInterest, fileName=fileName)
    return

def logger_test():
    logger = Logger("TradeProcessing").get_logger()

    logger.info("Starting trade processing")
    logger.debug("Reading trading history")
    logger.warning("Missing data")
    logger.error("Processing failed")
    return
if __name__ == '__main__':
    logger_test()
    test_each_base_type_from_dict()
