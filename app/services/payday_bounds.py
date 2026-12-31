"""
Shekel Budget App -- Which days one paycheck can be put on

An employer pays one paycheck early or late, and its owner puts it on the day it came
(step#7747); every other payday stays where it is.  How far it can go is one question, asked
by the window that offers the days and by the act that takes one
(:func:`~app.services.pay_period_admin.put_payday_on`), and by a rebuild of the schedule, which
keeps the day given wherever it is one still
(:func:`~app.services.pay_period_change.with_days_given`).

**While it is still the same paycheck** (a Decision on the card): between the paydays either
side of it, and nearer its own usual day than another paycheck's.  Every reader of the calendar
takes a payday off the rhythm for the paycheck whose usual day is nearest, so past that Dec
31's would be read as Dec 17's or Jan 14's, and both its pay and the payday after it worked
out for the wrong two weeks.  Every second Thursday, Dec 31 can go from Dec 24 to Jan 6.

Services-boundary discipline (``CLAUDE.md`` Architecture): a calendar in, days out; no query,
no write, no Flask symbol.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from itertools import takewhile

from app.exceptions import ValidationError
from app.services.pay_calendar import PayCalendar, previous_payday, scheduled_payday
from app.services.payday_move import paydays_after
from app.utils.dates import day_with_year_if_not_this


@dataclass(frozen=True)
class DaysOpen:
    """The days one paycheck can be put on, and the paychecks past them.

    Attributes:
        first: The earliest day it can be paid.
        last: The latest.
        before: The payday before it, saved or planned.
        after: The payday after it, saved or planned.
    """

    first: date
    last: date
    before: date
    after: date

    def __contains__(self, day: date) -> bool:
        """Whether the paycheck can be put on *day*, and is the same paycheck still."""
        return self.first <= day <= self.last


def days_open_to(calendar: PayCalendar, payday: date) -> DaysOpen:
    """Return the days the paycheck of *payday* can be put on (the module docstring's rule).

    Args:
        calendar: The owner's calendar.
        payday: A saved payday of it, on its usual day or not.

    Returns:
        The :class:`DaysOpen`, *payday* always among them.
    """
    usual = scheduled_payday(calendar, payday)
    before = previous_payday(calendar, payday)
    after = next(paydays_after(calendar, payday))

    def _furthest(neighbour: date) -> date:
        """Return the last day toward *neighbour* on which it is this paycheck still."""
        way = 1 if neighbour > payday else -1
        days = (
            payday + timedelta(days=way * step)
            for step in range(1, abs((neighbour - payday).days))
        )
        standing = [
            payday, *takewhile(lambda day: scheduled_payday(calendar, day) == usual, days),
        ]
        return standing[-1]

    return DaysOpen(
        first=_furthest(before), last=_furthest(after), before=before, after=after,
    )


def reject_day_out_of_reach(calendar: PayCalendar, payday: date, now: date) -> None:
    """Refuse *now* where the paycheck of *payday* cannot be put on it.

    Args:
        calendar: The owner's calendar, as it stands.
        payday: The saved payday.
        now: The day its owner gives for it.

    Raises:
        ValidationError: *now* is not among :func:`days_open_to`'s days; the sentence names
            them, and the paycheck it would be nearer.
    """
    days = days_open_to(calendar, payday)
    if now in days:
        return
    past, nearer = ("Before", days.before) if now < days.first else ("After", days.after)
    raise ValidationError(
        f"This paycheck can be paid from {day_with_year_if_not_this(days.first)} to "
        f"{day_with_year_if_not_this(days.last)}. {past} that it would be nearer the "
        f"{day_with_year_if_not_this(nearer)} paycheck."
    )


__all__ = ["DaysOpen", "days_open_to", "reject_day_out_of_reach"]
