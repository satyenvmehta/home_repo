"""Standard-library convenience imports; no pandas, Excel or application imports."""

from dataclasses import MISSING, dataclass, field, fields
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import (
    Any, Callable, ClassVar, Dict, Generic, Iterable, Iterator, List,
    Mapping, Optional, Sequence, Tuple, TypeVar, Union,
)


def date_now(fmt="%Y-%m-%d %H:%M"):
    """Return the current local date/time using the requested format."""
    result = datetime.now().strftime(fmt)
    return result


__all__ = [
    "MISSING", "dataclass", "field", "fields",
    "date", "datetime", "time", "timedelta", "timezone", "Path",
    "Any", "Callable", "ClassVar", "Dict", "Generic", "Iterable",
    "Iterator", "List", "Mapping", "Optional", "Sequence", "Tuple",
    "TypeVar", "Union", "date_now",
]
