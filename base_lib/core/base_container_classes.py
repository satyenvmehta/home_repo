import os.path
from dataclasses import dataclass, field
from typing import List, Any

from pprint import pprint
from pprint import pprint as print

from pandas import DataFrame

# from all_history import History
# from common_include import load_data_to_class_list, get_load_fun_basedon_cls
# from file_process import FileObject
import pandas as pd
from base_lib.core.base_classes import *
# from tp.lib.tp_classes import BaseTradePrice


# from sympy import Symbol


@dataclass
class BaseContainer(BaseObject):
    """Common interface for collection wrappers. Subclasses select their backing storage."""

    def __post_init__(self):
        super().__post_init__()
        self.setBase([])
    def __iter__(self):
        return iter(self._item)

    def append(self, obj):
        self.getBase().append(obj)
        pass

    def remove(self, item):
        """Remove all matching entries, preserving the existing list instance."""
        values = self.getBase()
        for i in range(len(values) - 1, -1, -1):
            if values[i] == item:
                del values[i]

    def print(self, id=None):
        if id is None:
            pprint(self.getBase())
        else:
            value = self.getBase()[id]
            if isinstance(value, BaseObject):
                value.print()
            else:
                print(value)

    def _exists(self, obj):
        if obj in self.getBase():
            return True
        return False

    def size(self):
        return len(self.getBase())

    def notEmpty(self):
        return self.size() > 0

    def isEmpty(self):
        return self.size() == 0

    def sort(self, data=None, key=None, reverse=False):
        """Return sorted values without mutating the collection."""
        if data is None:
            data = self.getBase()
            if len(data) == 0:
                return None  # Preserve the legacy empty-container return value.
        return sorted(data, key=key, reverse=reverse)

    def getFirst(self):
        item = self.getBase()[0]
        return item

    def saveToCSV(self, fileName=None, header=None):
        """Export to CSV; prepare and validate the data before replacing a file."""
        if not fileName:
            fileName = "data.csv"
        df = self.export_class_data_to_df()
        if isinstance(header, list) and header:
            df.columns = header
        # Do not delete the old file before the data has been prepared.
        df.to_csv(fileName, index=False)
        print("Data saved to " + str(fileName))

    def export_class_data_to_df(self):
        """Combine items once; preserve subclass-specific export behavior."""
        frames = []
        for item in self.getBase():
            if isinstance(item, BaseObject):
                frames.append(item.export_class_data_to_df())
            else:
                frames.append(pd.DataFrame([item]))
        # A single concat avoids rebuilding a growing DataFrame for every row.
        return pd.concat(frames, ignore_index=True) if frames else DataFrame()


@dataclass
class BaseList(BaseContainer):
    """List of BaseObject values; ordinary values retain the legacy BaseString wrapping."""

    def __post_init__(self):
        super().__post_init__()

    def append(self, obj):
        """Keep objects as-is; wrap ordinary values using the existing convention."""
        if not isinstance(obj, BaseObject):
            obj = BaseString(obj)
        self.getBase().append(obj)

    def print(self):
        print(self.getBase())
        return

@dataclass
class BaseDict(BaseContainer):
    """Dictionary wrapper; scalar wrapper keys are stored as their underlying values."""

    def __post_init__(self):
        super().__post_init__()
        self.setBase({})

    def setKeyValue(self, k, v):
        base = self.getBase()
        if isinstance(base, dict):
            base[self._normalize_key(k)] = v

    def append(self, key, value):
        self.setKeyValue(key, value)

    def items(self):
        return self.getBase().items()

    def print(self):
        for key, val in self.getBase().items():
            print("Key " + str(key) + " value " + str(val))
        return

    def getKeys(self):
        base = self.getBase()
        if isinstance(base, dict):
            keys = base.keys()
        return keys

    def getKeyList(self):
        return list(self.getKeys())

    def convertContainerToThis(self, container):
        if isinstance(container, dict):
            for k, v in container.items():
                self.setKeyValue(k, v)
            return self
        if isinstance(container, list):
            for item in container:
                self.setKeyValue(item, None)
        return self

    def getValue(self, key, printErr=False):
        try:
            return self.getBase()[self._normalize_key(key)]
        except KeyError:
            if printErr:
                print("Key " + str(key) + " not found")
            return None

    @staticmethod
    def _normalize_key(key):
        """Use primitive values so scalar wrappers need not be hashable."""
        return key.getBase() if isinstance(key, BaseObjectItem) else key

    def _exists(self, obj):
        return self._normalize_key(obj) in self.getBase()

    def remove(self, item):
        """Remove a key if it exists."""
        self.getBase().pop(self._normalize_key(item), None)


@dataclass
class BaseSet(BaseContainer):
    """Unique string keys with a separate count of duplicate insertions."""

    def __post_init__(self):
        super().__post_init__()
        self.setBase(set())
        self.counter = BaseDict()

    def getCounts(self, obj):
        """Return duplicate insertions, not total occurrences (first insertion = 0)."""
        return self.counter.getValue(str(obj))

    def append(self, obj):
        obj = str(obj)
        if super()._exists(obj):
            count = self.counter.getValue(obj)
            self.counter.append(obj, (count if count is not None else 0) + 1)
            return False
        self.getBase().add(obj)
        self.counter.append(obj, 0)
        return True

    def has(self, listVal):
        """Check all requested members; a string is treated as one key."""
        if isinstance(listVal, str):
            listVal = [listVal]
        return all(str(item) in self.getBase() for item in listVal)

    def hasOnly(self, val):
        return len(self.getBase()) == 1 and str(val) in self.getBase()

    def print(self, id=None):
        if id is None:
            pprint(self.getBase())
            print("Details:")
            self.counter.print()
        elif str(id) in self.getBase():
            print(str(id))

    def remove(self, item):
        key = str(item)
        self.getBase().discard(key)
        self.counter.remove(key)

    def _exists(self, obj):
        return str(obj) in self.getBase()

    def getFirst(self):
        """Return an arbitrary member; sets have no insertion ordering guarantee."""
        if not self.getBase():
            raise IndexError("BaseSet is empty")
        return next(iter(self.getBase()))

@dataclass
class BaseTuple(BaseContainer):
    """Tuple-backed container; updates create a new tuple without changing the old one."""

    def __post_init__(self):
        super().__post_init__()
        self.setBase(tuple())

    def append(self, obj):
        # Tuples are immutable: replace the backing tuple rather than mutate it.
        self.setBase(self.getBase() + (obj,))

    def remove(self, item):
        self.setBase(tuple(value for value in self.getBase() if value != item))

@dataclass
class BuySellSet(BaseSet):
    """Specialized set for tracking buy/sell presence and duplicate entries."""

    def _multiEntries(self, obj):
        if not self.has(obj):
            return False
        return super().getCounts(obj) > 0

    def multiBuyCounts(self):
        return self._multiEntries('B')

    def multiSellCounts(self):
        return self._multiEntries('S')

    def isBuyOnly(self):
        return self.hasOnly('B')

    def isSellOnly(self):
        return self.hasOnly('S')

    def isBuyAndSellSet(self):
        return self.has(['B', 'S'])

@dataclass
class BaseDF(BaseContainer):
    """DataFrame-backed container that also supports the legacy list of typed records."""

    def __post_init__(self):
        super().__post_init__()
        self.setBase(DataFrame())

    def read(self):
        pass

    def getDetailsBySymbol(self, symbol, cls):
        for item in self.getBase():
            if isinstance(item, cls):
                if item.Symbol == symbol:
                    return item
            else:
                print("Invalid class item in list: " + str(type(item)))
        return None

    def getDetailListBySymbol(self, symbol, cls):
        results = BaseList()
        for item in self.getBase():
            if isinstance(item, cls):
                if item.Symbol == symbol:
                    results.append(item)
            else:
                print("Invalid class item in list: " + str(type(item)))
        return results

    def export_class_data_to_df(self):
        """Return a copy for a DataFrame, or export a list of records."""
        if isinstance(self.getBase(), DataFrame):
            return self.getBase().copy()
        return super().export_class_data_to_df()

    def getFirst(self):
        if isinstance(self.getBase(), DataFrame):
            return self.getBase().iloc[0]
        return super().getFirst()

    def append(self, obj):
        """Append rows to a DataFrame, or preserve the legacy list-backed append."""
        if not isinstance(self.getBase(), DataFrame):
            return super().append(obj)
        if isinstance(obj, DataFrame):
            rows = obj
        elif isinstance(obj, BaseObject):
            rows = obj.export_class_data_to_df()
        elif isinstance(obj, dict):
            rows = DataFrame([obj])
        else:
            raise TypeError("BaseDF.append expects a DataFrame, dict, or BaseObject")
        self.setBase(pd.concat([self.getBase(), rows], ignore_index=True))

    def remove(self, item):
        """List-backed removal only; DataFrame row deletion needs an explicit index."""
        if isinstance(self.getBase(), DataFrame):
            raise TypeError("Use DataFrame.drop with an explicit row index")
        return super().remove(item)

def copy_file(fromf, to):
    import shutil
    try:
        shutil.copyfile(fromf, to)
        print(f"File copied successfully from {fromf} to {to}")
    except Exception as e:
        print(f"Error copying file: {e}")

# from common_include import create_rows_to_class_list
@dataclass
class BaseFileObject(BaseObject):
    """Read CSV files, keep a dated backup, and optionally convert rows to objects."""

    def __post_init__(self):
        super().__post_init__()
        self.column_map = None

    def deleteLastLine(self):
        """Remove the final line of the configured file, only when explicitly called."""
        with open(self.getBase(), "r+") as f:
            previous_position = f.tell()
            while True:
                position = f.tell()
                if not f.readline():
                    break
                previous_position = position
            f.seek(previous_position)
            f.truncate()

    def getOutFileName(self):
        infile = os.fspath(self.getBase())
        filename = os.path.basename(infile) + "." + getTodayYYYYMMDD() + ".csv"
        return os.path.join(os.path.dirname(infile), "Backup", filename)

    def read(self, index_col=None, skip=0, cls=None, skipfooter=1, extra_cols=None):
        """Back up the source, parse CSV, then optionally map rows to a dataclass."""
        infile = self.getBase()
        outfile = self.getOutFileName()
        # Create the backup directory automatically; failure must stop the read.
        import shutil
        os.makedirs(os.path.dirname(outfile), exist_ok=True)
        shutil.copyfile(infile, outfile)
        self.df = pd.read_csv(infile, skiprows=skip, skipfooter=skipfooter, engine="python")
        if cls:
            self.remove_extra_columns(self.df, extra_cols=extra_cols)
            if self.column_map:
                self.df = self.df.rename(columns=self.column_map)
            # Convert before setting the index so the selected field remains available.
            self.df_list = self.df_to_class_list(self.df, cls)
        else:
            self.df_list = self.df
        if index_col is not None and index_col is not False:
            self.df.set_index(keys=index_col, inplace=True)
        return self.df_list

    def crete_row_values_to_class(self, cls, row):
        annos = cls.__annotations__
        data_dict = {}
        colid = 0
        for name, typ in annos.items():
            # import trade_import
            # from tp.market.TradeUtil import BaseTradeSymbol, BaseTrade, BaseTrades,  BaseTradePrice
            data_dict[name] = typ(row[colid])
            colid = colid + 1
        cls_inst = cls.from_dict(data_dict)
        return cls_inst

    def df_to_class_list(self, df: pd.DataFrame, target_class: type) -> list:
        records = df.to_dict(orient="records")
        return [target_class.from_dict(row) for row in records]

    # def create_rows_to_class_list(self, cls, rows):
    #     class_list = []
    #     for row in rows:
    #         cls_inst = self.crete_row_values_to_class(cls, row)
    #         class_list.append(cls_inst)
    #     return class_list

    # def create_classval_to_row(self, cls, row):
    #     pass

@dataclass
class BaseReaderWriter(BaseDF):
    """Read, inspect and export typed records or a DataFrame."""

    def init_nones(self):
        self.fo = None
        self.df_list = None
        self.extra_columns = None
        self.index_cols = None
        self.export_df = pd.DataFrame()
        self.column_map = None
        return
    def __post_init__(self):
        super().__post_init__()
        self.cls = None
        self.uniqueCols = None
        self.uniqueRows = None
        self.colFormats = None
        self.init_nones()
    def setDataFrame(self, df):
        self.df_list = df
        return

    def getDF(self):
        """Return explicitly assigned data first, otherwise the file's DataFrame."""
        # A pandas DataFrame cannot be tested with a simple truth-value check.
        if self.df_list is not None:
            return self.df_list
        if self.fo is not None:
            return self.fo.df
        return None


    def read(self, header_lines, file2read, skipfooter=1):
        class_name = self.cls.__name__ if self.cls is not None else "DataFrame"
        print("Reading " + class_name + " from " + str(file2read))
        self.df_list = None
        self.header_lines = header_lines
        self.skipfooter = skipfooter
        self.fo = BaseFileObject()
        self.fo.setBase(file2read)
        if self.column_map:
            self.fo.column_map = self.column_map
        results = self.fo.read(skip=self.header_lines, cls=self.cls,
                               skipfooter=skipfooter, index_col=self.index_cols,
                               extra_cols=self.extra_columns)
        self.setBase(results)
        self.export_df = DataFrame()
        return self.getBase()

    def _postReadProcess(self):
        for item in self.getBase():
            item._postRowRead()
        return self.getBase()

    def print(self):
        print(self.getBase())
        return

    def examinRow(self, row2Examin):
        data = self.getBase()
        if data is None or len(data) == 0:
            print("examinRow: self.item is None")
            return
        offset = self.header_lines + 1 + 1
        actual_row = row2Examin - offset
        row = data.iloc[actual_row] if isinstance(data, DataFrame) else data[actual_row]
        if isinstance(row, BaseObject):
            row.print()
        else:
            print(row)
        return actual_row

    def getUniqueRows(self, colList=None):
        """Honor the caller's columns; fall back to configured uniqueCols."""
        if not colList:
            colList = self.uniqueCols
        if not colList:
            print("Please set uniqueCols")
            return None
        self.uniqueRows = self.getDF().drop_duplicates(subset=colList)
        return self.uniqueRows

    def getUniqueValuesForCol(self, colName):
        df = self.getDF()
        uvals = df[colName].unique()
        return sorted(uvals)

    def getDetailsBySymbol(self, symbol):
        if self.cls is None:
            return None
        for item in self.getBase():
            if isinstance(item, self.cls) and item.Symbol == symbol:
                return item
        return None

    def process(self, method):
        """Run the callback for each record and return the last result (None if empty)."""
        rc = None
        for row in self.getBase():
            rc = method(row)
        return rc

    def setClassMembersByTypes(self, cls):
        self.colFormats = BaseDict()
        for member, mtype in self.getClassMembers(cls).items():
            frmt = None
            if mtype in [BaseMoney, BasePercentage, BaseInt, BaseFloat]:
                frmt = mtype.format_str
                self.colFormats.append(member, frmt)
        return

    def getClassMembersFormats(self):
        if self.colFormats is None:
            if self.cls is None:
                return {}
            self.setClassMembersByTypes(self.cls)
        return self.colFormats.getBase()

    def export_class_data_to_df(self, refresh=False):
        """Return prepared export data or rebuild it from the backing records.

        Set refresh=True to explicitly discard an existing prepared export.
        """
        # Keep the original multi-row export contract: callers may have
        # intentionally assembled or formatted export_df before saving.
        if not refresh and len(self.export_df) > 1:
            return self.export_df

        instances = self.getBase()

        # A single prepared row is also valid when there are no backing rows.
        if not refresh and len(instances) == 0 and len(self.export_df) > 0:
            return self.export_df

        if isinstance(instances, DataFrame):
            self.export_df = instances.copy()
        else:
            rows = []
            for instance in instances:
                # Retain the existing attribute-based schema, including internal fields.
                # Values are unwrapped only one level; no recursive conversion.
                rows.append({
                    key: value.getBase() if isinstance(value, BaseObject) else value
                    for key, value in vars(instance).items()
                })
            self.export_df = DataFrame.from_records(rows)
        self.assignFormats()
        return self.export_df

    def assignFormats(self):
        for membr in self.getClassMembersFormats():
            if membr in self.export_df.columns:
                self.export_df[membr] = pd.to_numeric(self.export_df[membr], errors="coerce")
        return self.export_df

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

def DbgBaseList():
    bsl = BaseList()
    # bsl.append("item1")
    # bsl.append("item2")
    # bsl.saveToCSV()
    for i in objects:
        bsl.append(i)

    bsl.saveToCSV("TestObj.csv")
    bsl.print()
    name2 = BaseString("Object2")
    bsl.remove(item=name2)
    bsl.print()
    return

def DbgBSType():
    bs = BuySellSet()
    lsd = bs.toListOfDict()
    m = bs.getLocalMembers()
    bs.append('B')
    bs.append('S')

    print(bs.multiBuyCounts())
    print(bs.isBuyOnly())

    bs.append('S')
    print(bs.isBuyOnly())
    print(bs.isBuyAndSellSet())
    return

def Dbg_find_docs():
    documents = [
        {"a1": "val1", "a2": "val2", "a3": "val3", "a4": "val4", "a5": "val5"},
        {"a1": "val1", "a2": "val2", "a3": "val31", "a4": "val41", "a5": "val5"},
        {"a11": "val11", "a2": "val2", "a3": "val31", "a4": "val41", "a5": "val51"},
    ]

    filter_values = {"a1": "val1", "a2": "val2", "a5": "val5"}

    # Find documents that match all key-value pairs in filter_values
    matching_documents = [
        doc for doc in documents if all(doc.get(k) == v for k, v in filter_values.items())
    ]

    # Print results
    print(matching_documents)

def DbgBaseSet():
    bs = BaseSet()
    # cmo = cmpdObj("BABA", "BUY")
    # rc = bs.append(cmo)
    # rc = bs.append(cmo)
    bs.append(1)
    bs.append(2)
    bs.append(1)
    bs.saveToCSV(header=["Numbers"])

    bs.print()
    return

def iterate_thru():
    ilist = BaseList()
    for i in [1,2,3]:
        ilist.append(BaseInt(i))
    t = 0
    for i in ilist:
        t = i + t
    print(t)
    return

# from common_include import *
if __name__ == '__main__':
    iterate_thru()
    DbgBaseSet()
    Dbg_find_docs()
    DbgBSType()
    DbgBaseList()
    bf = BaseDF()
    b = bf.getBase()
    print(b)
    brw = BaseReaderWriter()
    print(brw.getBase())

    bd = BaseDict()
    bd.append("k11", "Value1")
    bd.append("k12", "Value12")
    bd.append("k13", "Value13")
    bd.print()

    x = BaseFloat(10.234)
    print(str(x))
    x = BaseMoney(100.226)
    print(str(x))
    x = BasePercentage(10.234)
    print(str(x))


    # bs = BaseBuySell("BO")
    # print(bs.isBuy())

    z = BaseDate("11/23/2023")
    print(z.getNoDaysFromToday())

    z = BaseDate(None)
    print(z.getNoDaysFromToday())

    ma = MyObject2("Object1", "01/15/2023")
    x = ma.toDF()
    sort_example()
    # tp = TradeProcessing()
    # row2Examin = 16
    # tp.examinRow(row2Examin)

    # tp.saveResults()


    # a =BaseCustomStatus('Open')
    # print(str(a))
    sort_example()
    a = "03/20/2020"
    b = "01/20/2021"
    b = "12/01/2020"
    print(BaseDate(a))
    print(str(BaseDate(a)))
    print(getTodayYYYYMMDD())
    x = BaseFloat(10.234)
    print(str(x))
    x = BasePercentage(10.234)
    print(str(x))
    x = BaseMoney(10.245)
    print(str(x))
    x = int(5.4)
    print(x)
    x = BaseInt(6.50)
    print(str(x))
    x = BaseString("A")
    print(str(x))
    x = BaseMoney(100.226)
    print(str(x))

