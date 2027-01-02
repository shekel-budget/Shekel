"""
Shekel Budget App -- What came due while an item was archived is not owed

**ruling#5206**: a bill or transfer brought back from the archive starts again from the day it is
back.  What came due in between is not owed, one already unpaid before is owed again, and
archiving and bringing back on one day changes nothing.  $50.00 a month on the 10th, March's
unpaid, archived Mar 15 and back Jul 20: March's is owed, April's to July's are not, and the
next is Aug 10.

:class:`TimeArchived` is the one answer to which those are.  The act that brings an item back
gives them up (:mod:`app.services.definition_return`), the edit page of one still archived
shows none of them as due (:mod:`app.services.line_places`), and a door that moves an account's
opening balance counts none as coming back (:mod:`app.services.definition_unarchive`).

Services-boundary discipline (``CLAUDE.md`` Architecture): a definition, its rows and plain
values in, plain values out; no Flask symbol, no query, no write, and today is handed in.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta

from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services._line_dates import LineDates, day_due, endless
from app.services.pay_calendar import DerivedPeriod, FiledRow, PayCalendar
from app.services.recurrence import (
    ResolvedRecurrence,
    occurrences,
    place as paycheck_funding,
)

_ONE_DAY = timedelta(days=1)


@dataclass(frozen=True)
class GivenUp:
    """What an item owes nothing for once it is back.

    Attributes:
        places: The places of its line that came due while it was archived and that no other
            row of it holds.  **One a row still holds is none of them**, paid ahead or left
            showing for the purchases on it: its row says what is owed there.
        rows: The ids of the hidden rows that go: its unpaid ones of that time, those with no
            place in the line among them.
    """

    places: frozenset[int] = frozenset()
    rows: frozenset[int] = frozenset()

    def __bool__(self) -> bool:
        """Whether anything came due."""
        return bool(self.places or self.rows)


@dataclass(frozen=True)
class TimeArchived:
    """The days an item that repeats has been archived for.

    **From the day after it was archived to yesterday**, so both edge days are owed (step#5217's
    Decision): a bill due the day its item was archived had come due unpaid by then, and one due
    the day it is brought back is due today.

    Attributes:
        since: The day it was archived.
        dates: Its line's dates as they stand, and today.
    """

    since: date
    dates: LineDates

    @classmethod
    def of(
        cls, definition: TransactionTemplate | TransferTemplate,
        resolved: ResolvedRecurrence | None, calendar: PayCalendar, today: date,
    ) -> "TimeArchived | None":
        """Return how long *definition* has been archived.

        Args:
            definition: The bill or transfer.
            resolved: What its schedule means, its accounts' openings attached.
            calendar: The owner's pay calendar.
            today: The owner's day.

        Returns:
            ``None`` for one that is not archived, and for one that does not repeat: **an item
            with one date alone is owed whenever it was due** (step#5217's Decision), since it has
            no next one to go on to.
        """
        if definition.is_active or resolved is None:
            return None
        return cls(definition.archived_on, LineDates(resolved, calendar, today))

    @property
    def first_day(self) -> date:
        """The first day of it."""
        return self.since + _ONE_DAY

    @property
    def last_day(self) -> date:
        """The last day of it."""
        return self.dates.today - _ONE_DAY

    def given_up(self, rows: Iterable[Transaction | Transfer]) -> GivenUp:
        """Return what came due in this time and is not owed.

        Args:
            rows: The definition's rows, in any state.

        Returns:
            The :class:`GivenUp`.
        """
        gone, held = [], set()
        for row in rows:
            if self._gives_up(row):
                gone.append(row)
            else:
                held.add(row.place_in_line)
        came_due = {
            occurrence.place_in_line
            for occurrence in occurrences(
                endless(self.dates.resolved), self.dates.calendar, through=self.last_day,
            )
            if self._holds(occurrence.day, paycheck_funding(
                occurrence.day, self.dates.calendar,
                self.dates.resolved.terms_at(occurrence.place_in_line).placement,
            ))
        }
        places = came_due | {row.place_in_line for row in gone}
        return GivenUp(
            places=frozenset(places - held - {None}), rows=frozenset(row.id for row in gone),
        )

    def _gives_up(self, row: Transaction | Transfer) -> bool:
        """Whether *row* is a hidden unpaid one of this time.

        **Not one no schedule wrote** (Decisions on step#6532), a purchase added to the item's
        row or what it was before it repeated, which is owed whenever it was due: no schedule
        writes it again.

        **It is asked about the day it will have once it is back**: one that goes with its place
        to a date still to come (:meth:`~app.services._line_dates.LineDates.comes_due_later`)
        is that date's bill.  Any other keeps its own, one with no place in the line among them.
        """
        if not row.is_deleted or row.status.is_immutable or row.first_due_on is None:
            return False
        day = row.due_date if row.occurs_on is None else day_due(row)
        paycheck = self.dates.calendar.require_period(FiledRow.for_row(row))
        return self._holds(day, paycheck) and not self.dates.comes_due_later(row)

    def _holds(self, due_on: date, paycheck: DerivedPeriod | None) -> bool:
        """Whether a row due on *due_on* came due in this time.

        **An envelope comes due when its paycheck ends** (step#5217's Decision).  Groceries of
        $500.00 a paycheck brought back Jul 20 are planned for the paycheck of Jul 17 to 30.
        **A bill comes due on its due day**, whenever a closed bank takes it: that is what
        ruling#5206 and the page's own sentence say.

        Args:
            due_on: The day a bill there is due.
            paycheck: The paycheck that funds it, ``None`` where none is known.
        """
        is_envelope = paycheck is not None and self.dates.resolved.envelopes.on(
            paycheck.start_date,
        )
        return self.since < (paycheck.end_date if is_envelope else due_on) < self.dates.today


__all__ = ["GivenUp", "TimeArchived"]
