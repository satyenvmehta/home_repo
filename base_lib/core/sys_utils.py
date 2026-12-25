"""Small system and date utilities. Importing this module has no side effects."""
import os
import sys
from base_lib.common.std import date


def setpath(path=None):
    """Append a module search path once; keep the legacy default for callers."""
    if path is None:
        path = "C:/Users/Consultant/PycharmProjects/baselib"
    path = os.fspath(path)
    if path not in sys.path:
        sys.path.append(path)
    return


def Today(format="%m/%d/%Y"):
    """Return today's local date formatted as a string."""
    today = date.today()
    result = today.strftime(format)
    return result


def getPwd():
    """Return the current working directory."""
    result = os.getcwd()
    return result


if __name__ == "__main__":
    print(Today("%b-%d"))
