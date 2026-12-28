"""One public interface for the current ETL framework.

Resolve exports lazily so a direct submodule import (or its standalone demo)
does not load the coordinator and other modules prematurely.
"""

from importlib import import_module

_EXPORTS = {
    "BaseETL": "base_etl",
    "LoadFile": "file_load",
    "BaseLoad": "base_load", "CSVLoad": "base_load",
    "ExcelLoad": "base_load", "DataFrameLoad": "base_load",
    "BaseTransform": "base_transform", "BaseExtract": "base_extract",
    "BaseETLObject": "etl_models", "ETLError": "etl_models", "FilePath": "etl_models",
    "LoadResult": "etl_models", "CollectionLoadResult": "etl_models",
    "TransformResult": "etl_models", "ExtractResult": "etl_models",
    "ETLContext": "etl_models", "StepAudit": "etl_models", "ETLReport": "etl_models",
}

__all__ = list(_EXPORTS)


def __getattr__(name):
    if name not in _EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module = import_module(f".{_EXPORTS[name]}", __name__)
    result = getattr(module, name)
    globals()[name] = result
    return result


def __dir__():
    result = sorted(set(globals()) | set(__all__))
    return result
