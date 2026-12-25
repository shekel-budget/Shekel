"""
Shekel Budget App -- The day a repeating row came onto its card, and what it does to its date

**ruling#4836 and ruling#4837**: a repeating row on a card is due the later of the day
its repeat gives it and the day it came onto the card (:func:`day_on_a_card`).  The passes
write that day, and the occurrence WALK has to read it: the books compare the day a row is
DUE (ruling **R-PC86**), so a walk reading the repeat's day alone drops the row of the
paycheck a card's books open inside (finding#4848).  A bill set up on Jan 22 on a card
whose books open Jan 20 is due Jan 22, outside them, where its repeat says Jan 16.

So the rule and the days it needs are stated here, below the walk and the writers both:

* :class:`RowsComeOn` -- what a SAVE says of the rows it adds: the day they come on, and
  which occurrences its definition already named, whose rows a save does not date.
* :class:`CardDays` -- the days one definition's rows came onto its card, which the read
  pass reads from the rows and lays on the resolved recurrence
  (``balance_at.definition_card_days``), as it lays the books floor and the due dates.

**Which day a STORED row came on** is a fact about the row and its accounts, so it is
``app.services.card_row_dates.RowDating``'s, which both the writers and that read ask.

Pure: no Flask, no ORM, no clock, no database.  :func:`day_on_a_card` lived in
``app.services.card_today``, which reads the models, until the walk needed it
(task#4849; ``CLAUDE.md`` rule 14's placement clause, the move ``_row_day`` made).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

from app.services.pay_calendar import DerivedPeriod

if TYPE_CHECKING:  # pragma: no cover -- typing only: _placement imports what imports this
    from app.services.recurrence._placement import OccurrencePlacement


def day_on_a_card(day: date, since: date | None) -> date:
    """Return the day a row due on *day* is dated, on a card since *since*.

    **A card counts a bill from its date** (ruling#2926) and a true-up holds the bills
    dated on or before it, so a bill dated before it came onto the card is one a true-up
    made in between takes for money already in the card's balance, and it is never paid.
    A row, bill or payment, is therefore dated no earlier than the day it came on
    (**ruling#2965**, **ruling#4836**).  A $100 bill set up on Jan 22 in Jan 16's
    paycheck, the card trued up to $0 on Jan 20: dated Jan 16 the true-up holds it and
    Jan 30 pays $0.00; dated Jan 22 Jan 30 pays $100.00.

    Args:
        day: The day it would be due off a card: its paycheck's first day, or the one
            its rule gives it.
        since: The day it came onto the card, or ``None`` for a row no card counts from
            its date.

    Returns:
        The later of the two, or *day* where *since* is ``None``.
    """
    return day if since is None else max(day, since)


@dataclass(frozen=True)
class RowsComeOn:
    """What a SAVE of a definition says of its rows: when those it adds come onto a card.

    Attributes:
        day: The day typed in the save's date box, or today where an edit typed none
            ahead (:meth:`~app.services.recurrence.RecurrenceSubmission.rows_come_on`).
        named_before: Every occurrence the definition named BEFORE the save, the ones
            its books dropped included.  Empty for a definition the save creates.
        typed_place: The place in the definition's line the save's "Next due" date was
            typed for (:attr:`~app.services.recurrence.RecurrenceSubmission.taken_by`), or
            ``None`` where none was.  Not a row it adds but one it moves, and carried here
            because this is the one value a save hands its refusal and its pass alike.
        changes_the_end: Whether the save states another end than the rule stored
            (:meth:`~app.services.recurrence.RecurrenceSubmission.changes_the_end`), which
            alone stops a bill from before the schedule's current dates
            (:func:`~app.services._line_dates.stays_from_before`).  Carried here as
            :attr:`typed_place` is.
        put_by_hand: ``(id, the day it is due)`` of each unpaid row whose owner put it on
            another day or in another paycheck, asked before the save writes the schedule
            that says where each belongs (step#5216, its task#6408); carried here as
            :attr:`typed_place` is.  ``None`` where there was no schedule to ask, or nobody
            asked it.
    """

    day: date
    named_before: frozenset[date] = frozenset()
    typed_place: int | None = None
    changes_the_end: bool = False
    put_by_hand: frozenset[tuple[int, date]] | None = None

    def of(self, occurrence: date, period: DerivedPeriod) -> date | None:
        """Return the day a row this save adds for *occurrence* comes on, or ``None``.

        ``None`` is "this save does not date it": the row comes on from its own day.

        * **The definition named the occurrence already.**  Its charge was there before
          the save, so the save is not when it came onto the card.  A bill set up with
          "Starts on" Jan 18 on a card opening Jan 20 has no row for Jan 16's paycheck,
          because the opening holds that charge; a rename on Jan 25 dating one Jan 25
          would count it a second time.
        * **Its paycheck had ended by** :attr:`day`.  An edit "effective from" a past day
          adds rows to paychecks already over; their charges fell then, not on the day
          of the edit (decided under ruling **R-BAL207**).

        Args:
            occurrence: The date the row would answer.
            period: The paycheck that funds it.

        Returns:
            :attr:`day`, or ``None``.
        """
        if occurrence in self.named_before or period.end_date < self.day:
            return None
        return self.day


@dataclass(frozen=True)
class CardDays:
    """The days a definition's rows came onto the card it is on, by what each answers.

    Laid on a :class:`~app.services.recurrence.ResolvedRecurrence` by the read pass, and
    part of its memo key, so both halves are hashable values.  ``None`` stands in its
    place for a definition whose rows no card counts from their dates.

    Attributes:
        answered: ``(what the row answers, the day it came on)`` for every row whose date
            in the line is ON OR BEFORE the day the definition's books open.  **What it
            answers is its place in the line** (step#5216, **ruling#5682**), or its date
            for a row no line has taken in: a change of dates can leave two rows on one
            date, each a different place's.  **No later row is held**: a row is never due
            before its occurrence, so the books hold no later row whatever day it came
            on, and the walk asks nothing else of the day.
        added: The save this pass is, or the save a form's preview shows, for the
            occurrences no row answers; ``None`` on every other pass and screen, where
            such an occurrence keeps its repeat's own day and so is never named by the
            day a row would have had.
    """

    answered: tuple[tuple[int | date, date], ...]
    added: RowsComeOn | None = None

    def since(self, placement: OccurrencePlacement) -> date | None:
        """Return the day the row for *placement* came onto the card, or ``None``.

        Args:
            placement: The occurrence and the paycheck that funds it, never one no
                paycheck does.

        Returns:
            The day, or ``None`` where the row keeps its repeat's own.
        """
        came_on = dict(self.answered)
        for answers in (placement.place_in_line, placement.occurrence):
            if answers in came_on:
                return came_on[answers]
        if self.added is None:
            return None
        return self.added.of(placement.occurrence, placement.period)


__all__ = ["CardDays", "RowsComeOn", "day_on_a_card"]
