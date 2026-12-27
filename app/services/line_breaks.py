"""
Shekel Budget App -- The breaks a line's new dates go on over

A line can have given up some of its bills between two sets of its terms: an item that ended
and started again owes nothing for the time between.  A save that dates the line again from a
bill before such a break puts its own terms in the place of every later set, and the break
was only what lay between two of those, so the save has to state it again
(:class:`~app.services.recurrence.LineBreak`, step#5217 and its Decision).

**The one answer to where a line's dates go on after a break**, for each save that starts them
at a place of the same schedule: a date typed in "Next due" or gone by, and a card payment sent
to another card (:mod:`app.services.next_due`).  A change of how often an item repeats begins
a schedule of its own, whose places are none of the old one's, so it has no break to go over.
A payment its loan dates starts after the last one (:mod:`app.services.loan_payment_line`).

Services-boundary discipline (``CLAUDE.md`` Architecture): a line and plain values in, plain
values out; no Flask symbol, no write.
"""

from collections.abc import Iterator
from dataclasses import replace
from itertools import islice, pairwise, takewhile

from app.services.line_places import DefinitionLine, reading_on
from app.services.recurrence import (
    NEVER_ENDS,
    AuthoredLine,
    LineBreak,
    RecurrenceSpec,
    occurrences,
)
from app.services.recurring_definition import UnsavedDefinition
from app.utils.dates import CALENDAR_DATE_MAX


def places_from(line: DefinitionLine, number: int) -> Iterator[int]:
    """Return the numbers of *line*'s places from *number* on, in order and without end.

    **One given up between two sets of its terms is none of them**
    (:meth:`~app.services.line_places.DefinitionLine.places`), so a date given to one place
    goes on to the next one the line has: a gym ended in March and started again in August has
    August's after March's.  One a row holds is the line's, paid ahead among them.

    Args:
        line: The line as it stands.
        number: One of its places, the first returned.
    """
    return (place.number for place in line.places() if place.number >= number)


def breaks_gone_over(
    line: DefinitionLine, spec: RecurrenceSpec, definition: UnsavedDefinition,
) -> tuple[LineBreak, ...]:
    """Return the breaks *spec* goes on over once it dates *line* from its own first place.

    **The bills given up take no date, so none is added and none dropped**: $50.00 on the
    10th, March's unpaid and April's to July's given up, with Aug 25 typed for March's, has
    August's on Sep 25.  One paid or deleted was dealt with as a bill, so it is still the
    line's and takes its date as the others do, though its row stays on the day it has.

    Args:
        line: The line as it stands.
        spec: The terms the save states, repeating as often as *line* does, from the place
            and the day it is settled on.
        definition: What the save leaves the definition as, whose card's due dates a repeat on
            them is read with.

    Returns:
        The breaks, ascending; none where *spec* starts after the last one.
    """
    newest_from = line.resolved.newest.from_place
    places = tuple(takewhile(
        lambda place: place <= newest_from, places_from(line, spec.starts_at_place),
    ))
    if len(places) <= 1:
        return ()
    dates = line.ctx.resolved_for(
        AuthoredLine(replace(spec, end_bound=NEVER_ENDS)), definition,
    )
    days = islice(
        (one.day for one in occurrences(
            dates, line.ctx.calendar(), through=CALENDAR_DATE_MAX,
        )),
        len(places),
    )
    return tuple(
        LineBreak(
            after_place=before, goes_on_at=place, day=day,
            nominal_day=reading_on(dates.newest, day).nominal_day,
        )
        for (before, _day), (place, day) in pairwise(zip(places, days))
        if place != before + 1
    )


__all__ = ["breaks_gone_over", "places_from"]
