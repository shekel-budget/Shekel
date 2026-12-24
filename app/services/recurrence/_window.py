"""An end date before a schedule's first bill: whether one is, and what its owner reads.

**Asked of the line's first place alone** (step#5216's task#6411).  ``starts_on`` is where a
schedule's CURRENT dates begin.  Once they have moved, or it repeats another way, they begin at a
later place, with the line's older bills before them: rent of $1,200.00 paid for January and
February, made $600.00 every paycheck from Mar 6 and then ended Feb 25, keeps those two and owes
nothing more.  At the first place there is nothing before them, so an end before that day names no
bill at all.  ``ck_recurrence_rules_valid_window`` holds the same of every stored rule.

Whether an end leaves any bill of a line whose dates HAVE moved is a question about its rows, which
:mod:`app.services.next_due` asks before a save.

Pure: no Flask, no ORM, no clock, no database.
"""
from datetime import date
from typing import TYPE_CHECKING

from app.services.recurrence._spec import FIRST_PLACE_IN_LINE

if TYPE_CHECKING:  # pragma: no cover -- typing only: _resolution imports _closing, which imports this
    from app.services.recurrence._resolution import ResolvedRecurrence
    from app.services.recurrence._spec import RecurrenceSpec


def ends_before_its_first(
    end: date | None, schedule: "RecurrenceSpec | ResolvedRecurrence",
) -> bool:
    """Whether an end on *end* comes before *schedule*'s first bill, so it would have none.

    Args:
        end: The last day it repeats on, or ``None`` for no such day.
        schedule: What repeats, read for the day its current dates begin and the place that takes
            it.  Its own end is not read.

    Returns:
        ``True`` when *end* is before the day a line's first bill of all is due.  ``False`` for a
        schedule whose current dates begin at a later place, whatever *end* is.
    """
    return (
        end is not None
        and end < schedule.starts_on
        and schedule.starts_at_place == FIRST_PLACE_IN_LINE
    )


def end_bound_before_start_message(end_date: date, starts_on: date) -> str:
    """Return the refusal for a closing bound that precedes the first occurrence.

    **Named because every door that refuses one must say the same thing**: the create schema
    (``schemas.validation._recurrence.require_end_bound_after_start``), for a submission that
    states both values; an edit page's "Next due" box (:mod:`app.services.next_due`), for a
    schedule that repeats already; and ``_recurrence_form_refusals.refuse_inverted_window`` and the
    write door's callers, for the pairs neither can see.

    ``ck_recurrence_rules_valid_window`` stands behind them since plan step R7d-g, as a backstop
    and not as the rule: a CHECK answers with an ``IntegrityError`` and these doors answer with
    this sentence.

    Args:
        end_date: The stated closing date.
        starts_on: The day of the first occurrence.

    Returns:
        The refusal sentence, naming both dates.
    """
    return (
        f"This stops repeating on {end_date:%b %-d, %Y}, before it first "
        f"happens on {starts_on:%b %-d, %Y}.  A recurrence that ends before it "
        f"starts names no occurrence at all."
    )
