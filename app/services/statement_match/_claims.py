"""Which of the rows a line could be matched to are still free, read as of NOW.

The CLAIMS half of the matcher, split out of :mod:`._candidates` at step#5197
when that module crossed the 1,000-line bound (ruling **balance:R-IR**: the
session that breaks a module splits it, by SUBJECT).  The seam is the one that
module's header draws: it answers what an account COULD offer, which one
derivation answers for every match of a pass, and this answers what a bank line
already explains, which every match changes for the next.

**Whether a line explains a record is** ``money_moved`` **'s answer**
(:func:`app.services.money_moved.explained`, the first Decision on step#6233),
and what is stated here is only how an offer reads it.

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, plain
data in, frozen dataclasses out, no Flask import, no clock read.
"""

from __future__ import annotations

from collections.abc import Iterable

from app.services.money_moved import explained

from ._subjects import CandidateRow


def unexplained(rows: Iterable[CandidateRow]) -> "list[CandidateRow]":
    """Return the rows of *rows* no bank line explains yet.

    **The ONE statement of "an already-matched row is not offerable"**, applied
    by the screen to all it could offer and by each write door to the rows an act
    names.  A record names one match (``EventSide.match_id``), so a second act on
    one would take it from the first without a word; narrowing here is what stops the
    screen offering such a row, and what stops one press matching two lines
    to the same record.

    **It is asked of the RECORD, never of the plan it belongs to**: a match names
    money that moved (ruling **R-CC43**), so a plan still to be paid is free by
    definition, and a bill that holds a matched payment says nothing about any
    other money of its own.

    Args:
        rows: The rows an account could offer, or any of them.

    Returns:
        Those still free, in *rows*' own order.
    """
    rows = list(rows)
    taken = explained(
        [row.row_id for row in rows if row.kind.names_an_entry],
    )
    return [
        row for row in rows
        if not (row.kind.names_an_entry and row.row_id in taken)
    ]
