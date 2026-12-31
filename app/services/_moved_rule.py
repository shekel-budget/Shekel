"""
Shekel Budget App -- One item's schedule either side of a change of paydays

What :mod:`app.services.pay_period_lines` works out once for each rule some of whose terms
repeat by paycheck, and what the two kinds of change ask of it: a rebuild, for the bills of the
paychecks it deletes, and one payday put on another day (:mod:`app.services.rows_on_a_payday`,
step#7747), for the rows that day dates.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain values in and out; no Flask
symbol, no query, no write.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services._moved_line import DatedLine
from app.services.line_on_new_paydays import EnvelopesMoved
from app.services.payday_move import PaydayMove
from app.services.recurrence import AuthoredLine, occurrences
from app.utils.business_days import last_closed_day_after


@dataclass(frozen=True)
class PlaceDates:
    """The date each place of a line has through the saved paychecks, either side of a change.

    Attributes:
        before: ``{place: its old date}``.
        after: ``{place: its new one}``; a place whose new date is past the last saved
            paycheck is not in it.
    """

    before: Mapping[int, date]
    after: Mapping[int, date]


@dataclass(frozen=True)
class RuleMoved:
    """One rule with terms that repeat by paycheck, either side of a change of paydays.

    Attributes:
        before: Its line as stored.
        after: Its line on the new paydays (:func:`~app.services.line_on_new_paydays.restated`).
        envelopes: The paychecks its definition is an envelope in.
    """

    before: AuthoredLine
    after: AuthoredLine
    envelopes: EnvelopesMoved

    def dates(self, move: PaydayMove) -> PlaceDates:
        """Return the date each place has on each side of *move*, with a calendar before it."""
        return PlaceDates(
            before=_through_the_horizon(DatedLine(
                self.before, move.before, envelopes=self.envelopes.before,
            )),
            after=_through_the_horizon(DatedLine(
                self.after, move.after, envelopes=self.envelopes.after,
            )),
        )


def _through_the_horizon(line: DatedLine) -> dict[int, date]:
    """Return ``{place: day}`` for *line*'s places in its calendar's saved paychecks.

    With those of any closed days straight after the last, one of which the last can pay
    (:func:`~app.services.saved_money_day.scheduled_paycheck_of` says which).
    """
    return {
        occurrence.place_in_line: occurrence.day for occurrence in occurrences(
            line.resolved, line.calendar,
            through=last_closed_day_after(line.calendar.horizon()),
        )
    }


def is_owed(row: Transaction | Transfer) -> bool:
    """Whether *row* is still to be paid: neither hidden nor paid nor cancelled."""
    return not row.is_deleted and not row.status.is_immutable


__all__ = ["PlaceDates", "RuleMoved", "is_owed"]
