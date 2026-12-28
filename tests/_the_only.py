"""The one item of an answer a test expects to hold exactly one."""

from collections.abc import Iterable
from typing import TypeVar

_Item = TypeVar("_Item")


def the_only(items: Iterable[_Item]) -> _Item:
    """Return the one item of *items*.

    ``(row,) = rows`` refuses none and two as this does, but pylint reads a list
    a function fills as always empty and calls that line unbalanced.  This one
    says what it found instead, where Python says how many values it expected.

    Raises:
        AssertionError: When *items* holds none, or more than one, naming them.
    """
    found = list(items)
    assert len(found) == 1, f"expected exactly one, found {len(found)}: {found!r}"
    return found[0]
