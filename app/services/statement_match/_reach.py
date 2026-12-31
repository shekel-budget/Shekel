"""Which paychecks hold a plan that one of an account's recorded lines could be.

**A read bound and never a rule** (a Decision on step#5198, ruling#7803).
Whether one plan could be one line is :func:`~._pairing.within_window`'s answer
alone.  This says only which paychecks are worth reading: it leaves out a plan
no recorded line is near, so that one planned for next spring is never priced,
nor listed by a MATCH pane's search.

**It was the rule until step#5198**: a plan counted only where the account's
lines covered a day of its paycheck (``_covered.covered_paychecks``), which is
where the FILE ends and nothing about the line.  Pay that landed the day before
payday, as the newest line, was recorded beside its plan with no question, and
any line dated on payday, a $9.00 coffee, changed the answer.

**It cannot cut a pair the rule would allow.**  Both widen by
:func:`~._pairing.widened`, and a line within that many days of a paycheck is a
day the paycheck is within as many days of.

**One spelling, for two readers that ask at different moments** (step#5197).
:func:`~._reads._held_rows` asks it of rows already priced, and
:func:`~._other_accounts.rows_on_other_accounts` puts it in the query, so a
plan outside it is never priced.  The first asks it of every paycheck a plan's
days touch, which for a tax return's is each one of the year it is filed in
(:attr:`~._subjects.CandidateRow.open_year`, step#7648).  The second asks it of
the plan's own paycheck, a tax return's too: one planned on an account other
than the one its money came to.

Services-boundary discipline (``CLAUDE.md`` Architecture): one read, plain
data out, no Flask import, no clock read.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.extensions import db
from app.models.statement_import import BankStatementLine

from ._pairing import widened

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from app.services.pay_calendar import PayCalendar


def paychecks_in_reach(
    account_id: int, calendar: "PayCalendar",
) -> "frozenset[int]":
    """Return the ids of the paychecks near enough to *account_id*'s recorded lines.

    From the first recorded line to the last, widened at each end
    (:func:`~._pairing.widened`), every day between counted.  **Every RECORDED
    line's, matched or not**, so it does not move as the owner works through
    the matches.  Taking it from the unmatched ones made it SHRINK as
    matches were accepted: matching the earliest or latest line silently
    dropped app rows from the list (adversarial review 2026-08-17).

    Args:
        account_id: The account the statements are for.
        calendar: The owner's :class:`~app.services.pay_calendar.PayCalendar`.

    Returns:
        The ``pay_periods`` ids, empty where nothing is recorded: there is
        then no line for a plan to be.
    """
    first, last = db.session.query(
        db.func.min(BankStatementLine.posted_on),
        db.func.max(BankStatementLine.posted_on),
    ).filter(BankStatementLine.account_id == account_id).one()
    if first is None:
        return frozenset()
    return frozenset(
        period.period_id
        for period in calendar.overlapping(*widened((first, last)))
    )
