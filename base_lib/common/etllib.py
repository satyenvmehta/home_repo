"""Compatibility convenience imports; new code can use base_lib.etl."""

from base_lib.etl.base_etl import (
    BaseETLObject, ETLError, FilePath, LoadResult, CollectionLoadResult, TransformResult,
    ExtractResult, ETLContext, StepAudit, ETLReport, BaseETL, BaseTransform, BaseExtract,
)
from base_lib.etl.base_load import BaseLoad, CSVLoad, DataFrameLoad, ExcelLoad

__all__ = [
    "BaseETLObject", "ETLError", "FilePath", "LoadResult", "CollectionLoadResult", "TransformResult",
    "ExtractResult", "ETLContext", "StepAudit", "ETLReport",
    "BaseLoad", "CSVLoad", "DataFrameLoad", "ExcelLoad",
    "BaseETL", "BaseTransform", "BaseExtract",
]
