# def delete_col(df, col_name):
import os

# from base_lib.core.common_include import *
import pandas as pd
from base_lib.common.std import dataclass
from pandas import DataFrame
from base_lib.core.base_classes import BaseObject, BaseString


@dataclass
class PandasUtil(BaseObject):
    """CSV-backed DataFrame helper; provides basic inspection and plotting."""

    dirName : BaseString
    fileName : BaseString
    df : DataFrame = None

    def __post_init__(self):
        super().__post_init__()
        self.setFileName()
        self.load()
        return

    def setFileName(self):
        """Accept ordinary path strings and scalar BaseString wrappers."""
        directory = self.dirName.getBase() if isinstance(self.dirName, BaseString) else self.dirName
        filename = self.fileName.getBase() if isinstance(self.fileName, BaseString) else self.fileName
        self.cvs_file = os.path.join(directory, filename)
        return

    def load(self):
        self.df =  pd.read_csv(self.cvs_file)
        return

    def info(self):
        """Display general DataFrame information without assuming a specific dataset."""
        if not self.df.empty:
            self.df.info()
            self.df.head(5)
            if "ocean_proximity" in self.df.columns:
                print(self.df["ocean_proximity"].value_counts())
            print(self.df.describe())
        return

    def draw(self):
        x = self.df.hist(bins=50, figsize=(11, 8))
        return

    def reset(self, drop=False):
        """Reset the row index in place; optionally discard the previous index."""
        self.df.reset_index(drop=drop, inplace=True)
        return

dirName = 'C:\\Users\\Consultant\\Downloads'
fileName = 'housing.csv'
histfile = 'all_history.csv'

def ut_history():
    pu = PandasUtil(dirName, histfile)
    return

if __name__ == '__main__':
    pu = PandasUtil(dirName, fileName)
    # pu.load()
    pu.info()
    pu.draw()
