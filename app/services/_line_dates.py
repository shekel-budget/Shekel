"""
Shekel Budget App -- The dates a schedule's line gives its places, and which rows move onto them

A recurring definition's line is its occurrences in order, and a row is known by its
place in it (step#5216, **ruling#5682**).  A change of when the bills fall due gives the
same places new dates: an edit of the schedule, a rebuilt pay calendar, a card's corrected
terms.  :class:`LineDates` is one maintain pass's answer to what each row then does.

**An unpaid row moves to its place's new date only when that date is today or later**
(**ruling#5204**), and otherwise keeps the day it has: rent on the 25th moved to the 10th
on the 16th stays due the 25th this month and falls due the 10th from the next.  The rule
stores what the owner stated and no cut worked out from it, so this is the one place the
"today or later" is read.

**So a row's ``occurs_on`` is its date and not its name.**  It equals the walk's date for
the row's place while the row moves with its line, and parts from it for a row that kept
its old day, a settled one and a deleted one, none of which a re-dating writes.

Services-boundary discipline (``CLAUDE.md`` Architecture): rows and plain values in, an
answer out; no Flask symbol, no query, no write, and today is handed in.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date

from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.card_today import sits_off_its_rule_day
from app.services.pay_calendar import PayCalendar
from app.services.recurrence import (
    OccurrencePlacement,
    ResolvedRecurrence,
    RuleReading,
)


@dataclass(frozen=True)
class LineDates:
    """What one pass reads of a definition's line: each place's date, and who moves to it.

    Attributes:
        resolved: The definition's recurrence, whose current dates start at its
            ``starts_at_place`` and stop at its ``closing``.
        dates: ``{place: placement}`` for every occurrence the walk names through the
            schedule's horizon, those its books drop included.
        open_to_rows: ``{place: placement}`` for those of :attr:`dates` in a saved
            paycheck, the only ones a row can move to.  Which it does move to,
            :meth:`moves` says.  **One the books hold is among them**: no opening is in the
            future, so one a row moves to is today, on the day the books open, and the row
            stated there is what the edit's books check refuses (ruling **R-PC91**).  Left
            out, the row had no date of its line's and the pass deleted an unpaid bill with
            no word.
        calendar: The owner's pay calendar.
        today: The owner's day.
        typed_place: The place this pass's save was given a date for
            (:attr:`~app.services.recurrence.RowsComeOn.typed_place`), or ``None``.
    """

    resolved: ResolvedRecurrence
    calendar: PayCalendar
    today: date
    dates: Mapping[int, OccurrencePlacement] = field(default_factory=dict)
    open_to_rows: Mapping[int, OccurrencePlacement] = field(default_factory=dict)
    typed_place: int | None = None

    @classmethod
    def of(
        cls, reading: RuleReading, calendar: PayCalendar, today: date, *,
        typed_place: int | None = None,
    ) -> "LineDates | None":
        """Return the line's dates from one reading of its definition.

        Args:
            reading: The definition's meaning and the walk of it, the occurrences its
                books drop included.
            calendar: See :attr:`calendar`.
            today: See :attr:`today`.
            typed_place: See :attr:`typed_place`.

        Returns:
            The :class:`LineDates`, or ``None`` for a definition with no dates: one that
            does not repeat, or an owner with no pay periods.
        """
        if reading.resolved is None:
            return None
        walked = {
            placement.place_in_line: placement
            for placement in (*reading.placements, *reading.below_the_books)
        }
        return cls(
            resolved=reading.resolved,
            calendar=calendar,
            today=today,
            dates=walked,
            open_to_rows={
                place: placement for place, placement in walked.items()
                if placement.period is not None
                and placement.period.period_id is not None
            },
            typed_place=typed_place,
        )

    def moves(self, row: Transaction | Transfer) -> OccurrencePlacement | None:
        """Return the placement *row* moves to, or ``None`` when it stays where it is.

        **Every unpaid row of the line is asked, wherever it sits**: one left in a
        paycheck that has ended is the same bill, and its place's new date can be ahead.
        A row the owner gave a price of its own moves with it (**ruling#5682**: what the
        owner did to an occurrence belongs to its place), and so does one holding their
        records.

        Args:
            row: A row of the definition, before any write.

        Returns:
            The placement whose date and paycheck it takes.  ``None`` for a row with no
            place, one already on its place's date, a settled or deleted one (a deleted
            one moves when it is restored), one whose new date is past or in no saved
            paycheck, and one whose owner put it on another date or in another paycheck
            (:func:`~app.services.card_today.sits_off_its_rule_day`), which is theirs
            until they type a date for it.  **That date is the later word**: a bill carried
            into the next paycheck and then typed as due the 25th is due the 25th
            (**ruling#5860**), where a later one also moved by hand stays.
        """
        placement = self.open_to_rows.get(row.place_in_line)
        if placement is None or placement.occurrence == row.occurs_on:
            return None
        if row.is_deleted or (row.status is not None and row.status.is_immutable):
            return None
        if not takes_its_new_day(
            placement.occurrence, self.today,
            by_hand=put_by_hand(row, self.calendar),
            is_typed=row.place_in_line == self.typed_place,
        ):
            return None
        return placement

    def leaves_on_its_own_day(self, row: Transaction | Transfer) -> bool:
        """Whether *row* answers an occurrence of the line on a date the walk does not give it.

        The rows a pass keeps though no date it walks is theirs, and never deletes as
        dropped:

        * **one at a place before the current dates start** (``starts_at_place``,
          **ruling#5685**): an occurrence of the dates before a re-dating.  It is in the
          line while the schedule's end admits it, so a schedule cut short afterwards still
          drops it;
        * **one whose place's new date has passed** (**ruling#5204**).

        Args:
            row: A row of the definition, dated, before any write.

        Returns:
            ``True`` when the row keeps its own day.
        """
        place = row.place_in_line
        if place is None:
            return False
        if place < self.resolved.starts_at_place:
            return self.resolved.closing.admits(
                place_in_line=place, occurrence=row.occurs_on,
            )
        placement = self.dates.get(place)
        return (
            placement is not None
            and placement.occurrence != row.occurs_on
            and placement.occurrence < self.today
        )


def put_by_hand(row: Transaction | Transfer, calendar: PayCalendar) -> bool:
    """Whether *row*'s owner put it on another date or in another paycheck themselves.

    Args:
        row: A row answering an occurrence.
        calendar: The owner's pay calendar.

    Returns:
        ``True`` for a row changed by hand that sits off its rule's day
        (:func:`~app.services.card_today.sits_off_its_rule_day`).  One given a price of its
        own alone is on that day, and moves with its line.
    """
    return bool(row.is_override) and sits_off_its_rule_day(row, calendar)


def takes_its_new_day(
    new_day: date, today: date, *, by_hand: bool, is_typed: bool,
) -> bool:
    """Whether an unpaid occurrence moves to *new_day*, the date its line now gives it.

    Args:
        new_day: That date.
        today: The owner's day.
        by_hand: Whether its owner put its row where it is (:func:`put_by_hand`).
        is_typed: Whether the save was given *new_day* for this very occurrence.

    Returns:
        ``True`` for a date of today or later (**ruling#5204**), unless its owner put the row
        elsewhere.  **A date typed for it since is the later word**: a bill carried into the
        next paycheck and then typed as due the 25th is due the 25th (**ruling#5860**), where
        a later one also moved by hand stays.
    """
    return new_day >= today and (is_typed or not by_hand)


__all__ = ["LineDates", "put_by_hand", "takes_its_new_day"]
