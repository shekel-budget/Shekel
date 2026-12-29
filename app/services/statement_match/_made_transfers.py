"""The record of a transfer the Transfer button made, as the acts after the press read it.

step#5047.  The button's act records the transfer it made
(``budget.statement_match_creations``, task#5267), and matching the transfer's OTHER side, the
other account's line, reads that record (:func:`made_transfers`).  It stores nothing of that
line's (step#7252), but where the line is the paying account's it moves the transfer to the
line's paycheck (ruling#5260, :mod:`._paying_day`).  That is the app's own write and no change of
the owner's, so it leaves the record as it was: only a person's save dates it
(``money_writer.HandEdit``, step#7253).

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, rows out, no Flask
import, no clock read, no write.
"""

from __future__ import annotations

from collections.abc import Iterable

from app.extensions import db
from app.models.statement_match import StatementMatchCreation

from ._scope import ReviewScope
from ._subjects import CandidateRow


def made_transfers(
    scope: ReviewScope, rows: "Iterable[CandidateRow]",
) -> "tuple[StatementMatchCreation, ...]":
    """Return the records of the transfers among *rows* that an act of the button made.

    Args:
        scope: The pass, whose owner the records are held to.
        rows: The match's member rows, as submitted.

    Returns:
        One for each transfer the button made, the transfer loaded.  Empty, and no query, where
        no row is a transfer's side.
    """
    transfer_ids = {
        row.transfer_id for row in rows if row.transfer_id is not None
    }
    if not transfer_ids:
        return ()
    return tuple(
        db.session.query(StatementMatchCreation).filter(
            StatementMatchCreation.user_id == scope.owner_id,
            StatementMatchCreation.transfer_id.in_(transfer_ids),
        ).order_by(StatementMatchCreation.id)
    )
