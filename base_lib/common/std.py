"""Standard-library convenience imports; no pandas, Excel or application imports."""

from abc import ABC, abstractmethod
from dataclasses import MISSING, dataclass, field, fields
from datetime import date, datetime, time, timedelta, timezone
from enum import Enum
from pathlib import Path
from types import UnionType
from typing import (
    Any, Callable, ClassVar, Dict, Generic, Iterable, Iterator, List,
    Mapping, Optional, Sequence, Tuple, Type, TypeVar, Union,
    get_args, get_origin, get_type_hints,
)


def date_now(fmt="%Y-%m-%d %H:%M"):
    """Return the current local date/time using the requested format."""
    result = datetime.now().strftime(fmt)
    return result


__all__ = [
    "ABC", "abstractmethod", "MISSING", "dataclass", "field", "fields",
    "date", "datetime", "time", "timedelta", "timezone", "Path",
    "Any", "Callable", "ClassVar", "Dict", "Generic", "Iterable",
    "Iterator", "List", "Mapping", "Optional", "Sequence", "Tuple",
    "Enum", "Type", "TypeVar", "Union", "UnionType",
    "get_args", "get_origin", "get_type_hints", "date_now",
]
