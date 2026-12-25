"""
Shekel Budget App -- The day a repeating row came onto its card, and what it does to its date

**ruling#4836 and ruling#4837**: a repeating row on a card is due the later of the day
its repeat gives it and the day it came onto the card
(:func:`~app.utils.due_days.day_on_a_card`).  The passes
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

Pure: no Flask, no ORM, no clock, no database.
"""
from dataclasses import dataclass
from datetime import date

from app.services.pay_calendar import DerivedPeriod


@dataclass(frozen=True)
class RowsComeOn:
    """What a SAVE of a definition says of the rows it adds: when they come onto a card.

    Attributes:
        day: The "Starts on" day typed in the save, or today where an edit typed none.
        named_before: Every occurrence the definition named BEFORE the save, the ones
            its books dropped included.  Empty for a definition the save creates.
    """

    day: date
    named_before: frozenset[date] = frozenset()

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
    """The days a definition's rows came onto the card it is on, by occurrence.

    Laid on a :class:`~app.services.recurrence.ResolvedRecurrence` by the read pass, and
    part of its memo key, so both halves are hashable values.  ``None`` stands in its
    place for a definition whose rows no card counts from their dates.

    Attributes:
        answered: ``(occurrence, the day its row came on)`` for every occurrence ON OR
            BEFORE the day the definition's books open that a row answers, ascending.
            **No later one is held**: a row is never due before its occurrence, so the
            books hold no later row whatever day it came on, and the walk asks nothing
            else of the day.
        added: The save this pass is, or the save a form's preview shows, for the
            occurrences no row answers; ``None`` on every other pass and screen, where
            such an occurrence keeps its repeat's own day and so is never named by the
            day a row would have had.
    """

    answered: tuple[tuple[date, date], ...]
    added: RowsComeOn | None = None

    def since(self, occurrence: date, period: DerivedPeriod) -> date | None:
        """Return the day the row for *occurrence* came onto the card, or ``None``.

        Args:
            occurrence: The date the cadence names.
            period: The paycheck that funds it.

        Returns:
            The day, or ``None`` where the row keeps its repeat's own.
        """
        for answered, came_on in self.answered:
            if answered == occurrence:
                return came_on
        return None if self.added is None else self.added.of(occurrence, period)


__all__ = ["CardDays", "RowsComeOn"]
