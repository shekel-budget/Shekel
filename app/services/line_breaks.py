"""
Shekel Budget App -- The breaks in a line: bills it gave up between two sets of its terms

An item that ended and started again owes nothing for the time between, and nor does one that
was archived and brought back (**ruling#5206**).  A break is stored as what lies between two
sets of the line's terms, and each bill keeps its number across it.

* :func:`line_without` makes one: a line's own terms, less the bills its item owes nothing for
  once it is back from the archive (:mod:`app.services.definition_return`).
* :func:`breaks_gone_over` carries the ones there are.  A save that dates the line again from a
  bill before a break puts its own terms in the place of every later set, so it has to state
  the break again (:class:`~app.services.recurrence.LineBreak`, step#5217 and its Decision).

**The one answer to where a line's dates go on after a break**, for each save that starts them
at a place of the same schedule: a date typed in "Next due" or gone by, and a card payment sent
to another card (:mod:`app.services.next_due`).  A change of how often an item repeats begins
a schedule of its own, whose places are none of the old one's, so it has no break to go over.
A payment its loan dates starts after the last one (:mod:`app.services.loan_payment_line`).

Services-boundary discipline (``CLAUDE.md`` Architecture): a line and plain values in, plain
values out; no Flask symbol, no write.
"""

from collections.abc import Iterable, Iterator
from dataclasses import replace
from itertools import islice, pairwise, takewhile

from app.services._line_dates import endless
from app.services.line_places import DefinitionLine, reading_on
from app.services.pay_calendar import PayCalendar
from app.services.recurrence import (
    NEVER_ENDS,
    AuthoredLine,
    DueOn,
    EarlierTerms,
    LineBreak,
    Occurrence,
    RecurrenceSpec,
    ResolvedRecurrence,
    ResolvedStretch,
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
    goes_on_at = max((
        line.resolved.newest.from_place, *(place + 1 for place in line.given_up),
    ))
    places = tuple(takewhile(
        lambda place: place <= goes_on_at, places_from(line, spec.starts_at_place),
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
    return _breaks_among(
        (Occurrence(place, day) for place, day in zip(places, days)), dates.newest,
    )


def _breaks_among(
    kept: Iterable[Occurrence], terms: ResolvedStretch,
) -> tuple[LineBreak, ...]:
    """Return the break before each of *kept* whose number does not follow the last one's.

    Args:
        kept: Bills of one set of terms, in order, those it gives up left out.
        terms: The set, which says what day of the month each is due on.
    """
    return tuple(
        LineBreak(
            after_place=before.place_in_line, goes_on_at=one.place_in_line, day=one.day,
            nominal_day=reading_on(terms, one.day).nominal_day,
        )
        for before, one in pairwise(kept)
        if one.place_in_line != before.place_in_line + 1
    )


def line_without(
    given_up: frozenset[int], line: AuthoredLine, resolved: ResolvedRecurrence,
    calendar: PayCalendar,
) -> AuthoredLine:
    """Return *line* with the bills at *given_up* left out, every other as it was.

    **Each set of terms goes on over the ones it loses**, on the days it gives and at the same
    prices: $50.00 a month from Jan 10 without its 4th to 7th is Jan 10 to Mar 10 and then Aug
    10 on, and Aug 10's is still the 8th, so "ends after 12 times" ends with Dec 10's.  A set
    that loses every one of its bills is gone, and where that is the first the line starts at a
    later number.  The end is the line's own and says nothing of a break.

    Args:
        given_up: Numbers of its bills, one at least.
        line: The line as it is stored.
        resolved: What it means for its item.
        calendar: The owner's pay calendar.

    Returns:
        The line, for :func:`~app.services.recurrence.restate_line`.
    """
    kept = {terms.from_place: [] for terms in resolved.stretches}
    settled = max(resolved.newest.from_place, *given_up)
    for one in occurrences(endless(resolved), calendar, through=CALENDAR_DATE_MAX):
        if one.place_in_line in given_up:
            continue
        kept[resolved.terms_at(one.place_in_line).from_place].append(one)
        if one.place_in_line >= settled:
            break
    sets = [
        (_going_on_over(spec, terms, kept[terms.from_place]), kept[terms.from_place])
        for spec, terms in zip(line.specs, resolved.stretches, strict=True)
        if kept[terms.from_place]
    ]
    earlier: list[EarlierTerms] = []
    for spec, its_bills in sets[:-1]:
        runs = AuthoredLine(spec)
        earlier += [*runs.earlier, EarlierTerms(runs.newest, its_bills[-1].place_in_line)]
    return AuthoredLine(newest=sets[-1][0], earlier=tuple(earlier))


def _going_on_over(
    spec: RecurrenceSpec, terms: ResolvedStretch, kept: list[Occurrence],
) -> RecurrenceSpec:
    """Return *spec* over the bills *kept* alone, stating the breaks between them.

    Args:
        spec: One set of a line's terms.
        terms: The same set, resolved.
        kept: Those of its bills the line keeps, in order, one at least.
    """
    first = kept[0]
    if first.place_in_line != terms.from_place:
        spec = replace(
            spec, starts_on=DueOn(first.day), starts_at_place=first.place_in_line,
            nominal_day=reading_on(terms, first.day).nominal_day,
        )
    return replace(spec, breaks=_breaks_among(kept, terms))


__all__ = ["breaks_gone_over", "line_without", "places_from"]
