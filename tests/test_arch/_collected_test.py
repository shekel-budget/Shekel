"""A stand-in for a collected test, for the tests of how a test's database starts."""

from collections.abc import Sequence
from dataclasses import dataclass

import pytest


@dataclass(frozen=True)
class CollectedTest:
    """What the harness reads of a test to know its start state: its fixtures and its marker.

    So a test of that needs no collection, and adds no marker to a real node.

    Attributes:
        fixturenames: The fixtures in its list.
        decorator: The marker it carries, ``pytest.mark.<name>(...)``; ``None`` for none.
        nodeid: What an error calls it.
    """

    fixturenames: Sequence[str] = ()
    decorator: pytest.MarkDecorator | None = None
    nodeid: str = "tests/x.py::test_stand_in"

    def get_closest_marker(self, name: str) -> pytest.Mark | None:
        """The marker it carries where *name* is its name, as a node answers."""
        if self.decorator is not None and self.decorator.name == name:
            return self.decorator.mark
        return None
