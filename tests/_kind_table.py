"""Change an entry of the paycheck-line kind table for one test (task#5450, task#5500).

Every figure a paycheck makes reads a column of
:data:`app.services.paycheck_line_kinds.EFFECTS` as it is worked out, so a
test sees a figure follow the table by changing one kind's entry.  The one
spelling of that change, which the tests of the engine, the cockpit and the
Taxes tab read.
"""

from dataclasses import replace

import pytest

from app.enums import PaycheckLineKindEnum
from app.services import paycheck_line_kinds


def change_kind_entry(
    monkeypatch: pytest.MonkeyPatch, kind: PaycheckLineKindEnum, **entries: int,
) -> None:
    """Set *kind*'s *entries* in the kind table for the calling test alone.

    Args:
        monkeypatch: The test's fixture, which puts the table back after it.
        kind: The kind whose entry changes.
        entries: The columns to change and their new entry, ``1``, ``0`` or
            ``-1``: ``fica_wages``, ``income_tax_wage`` or ``deposit``.
    """
    monkeypatch.setitem(
        paycheck_line_kinds.EFFECTS, kind,
        replace(paycheck_line_kinds.EFFECTS[kind], **entries),
    )
