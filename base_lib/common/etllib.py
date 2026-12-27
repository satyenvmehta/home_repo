"""Convenience imports for the Phase 4A/4B ETL foundation.

Use base_lib.etl.prim_etl directly for its legacy pipeline API; the two
generations intentionally keep their own result/loader classes.
"""

from base_lib.etl.base_etl import (
    BaseETLObject, ETLError, FilePath, LoadResult, CollectionLoadResult, TransformResult,
    ExtractResult, ETLContext, StepAudit, ETLReport,
)
from base_lib.etl.base_load import BaseLoad, CSVLoad, DataFrameLoad, ExcelLoad

__all__ = [
    "BaseETLObject", "ETLError", "FilePath", "LoadResult", "CollectionLoadResult", "TransformResult",
    "ExtractResult", "ETLContext", "StepAudit", "ETLReport",
    "BaseLoad", "CSVLoad", "DataFrameLoad", "ExcelLoad",
]
