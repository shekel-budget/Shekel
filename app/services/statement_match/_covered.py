"""Which paychecks an account's recorded statements cover any day of.

What bounds a PLAN in the double-count question (**ruling#4889**): a row that
records money moving is asked about on any day, and one still planned only
where the statement could have shown it.  A plan asserts one thing about when
its money moves, the paycheck it is budgeted in, so *could the statement have
shown it* is *does the statement cover a day of that paycheck*.  A tax return's
plan asserts a year instead (:attr:`~._subjects.CandidateRow.open_year`,
step#7648), and is asked it of any paycheck of that year.

**One spelling, for two readers that ask at different moments** (step#5197).
:func:`~._reads._held_rows` asks it of rows already priced, and
:func:`~._other_accounts.rows_on_other_accounts` puts it in the query, so a
plan outside it is never priced.  The second asks a tax return's row of its
paycheck alone: one planned on an account other than the one its money came
to.  Asked of a day window per row, as it was until then
(``_reads._could_have_been_shown``), it could only be asked after the
pricing.

Services-boundary discipline (``CLAUDE.md`` Architecture): one read, plain
data out, no Flask import, no clock read.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.extensions import db
from app.models.statement_import import BankStatementLine

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from app.services.pay_calendar import PayCalendar


def covered_paychecks(
    account_id: int, calendar: "PayCalendar",
) -> "frozenset[int]":
    """Return the ids of the paychecks *account_id*'s recorded lines cover a day of.

    From the first recorded line to the last, every day between counted: the
    span a statement covers is a fact about what the bank sent.  **Every
    RECORDED line's, matched or not**, so it does not move as the owner works
    through the matches.  Taking it from the unmatched ones made it SHRINK as
    matches were accepted: matching the earliest or latest line silently
    dropped app rows from the list (adversarial review 2026-08-17).

    Args:
        account_id: The account the statements are for.
        calendar: The owner's :class:`~app.services.pay_calendar.PayCalendar`.

    Returns:
        The ``pay_periods`` ids, empty where nothing is recorded: a plan is
        then one no statement could have shown.
    """
    first, last = db.session.query(
        db.func.min(BankStatementLine.posted_on),
        db.func.max(BankStatementLine.posted_on),
    ).filter(BankStatementLine.account_id == account_id).one()
    if first is None:
        return frozenset()
    return frozenset(
        period.period_id for period in calendar.overlapping(first, last)
    )
