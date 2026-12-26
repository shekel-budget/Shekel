"""
Shekel Budget App -- A schedule's line either side of a change that only moves its dates

New paydays (:mod:`app.services.line_on_new_paydays`) and a card's corrected terms
(:mod:`app.services.card_payment_lines`) give a line's places other dates and are no change of
the schedule: no bill comes in and none drops (**ruling#5682**).  Each restates **every set
of terms it reaches** (step#5218), by a rule of its own, and both then ask the same thing of
the line's end, which is stated here once (:func:`with_its_end`).

Services-boundary discipline (``CLAUDE.md`` Architecture): plain values in and out; no Flask
symbol, no query, no write.
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from functools import cached_property
from itertools import takewhile

from app.services._line_dates import endless
from app.services.card_statement import DueDateSchedule
from app.services.pay_calendar import PayCalendar
from app.services.recurrence import (
    AuthoredLine,
    EndsOnDate,
    Occurrence,
    ResolvedRecurrence,
    ResolvedStretch,
    follows_card_due_dates,
    occurrences,
    resolve_line,
)
from app.utils.by_day import ByDay
from app.utils.dates import CALENDAR_DATE_MAX
from app.utils.leftover import EnvelopePaychecks

_ONE_DAY = timedelta(days=1)


@dataclass(frozen=True)
class DatedLine:
    """A line on what its dates are worked out from: one side of a change.

    Attributes:
        line: Its terms, as stored or as they are about to be.
        calendar: The owner's pay calendar.
        due_dates: The due dates of the card it pays, by the day, for a line some of whose
            terms repeat on them.
        envelopes: The paychecks its definition is an envelope in, where it can be one.
    """

    line: AuthoredLine
    calendar: PayCalendar
    due_dates: ByDay[DueDateSchedule | None] = ByDay(None)
    envelopes: EnvelopePaychecks = EnvelopePaychecks()

    @cached_property
    def resolved(self) -> ResolvedRecurrence:
        """Return what the line means on :attr:`calendar`, its end among it."""
        resolved = resolve_line(self.line, self.calendar).as_envelopes_in(
            self.envelopes, self.calendar,
        )
        if not any(follows_card_due_dates(unit) for unit in self.line.units):
            return resolved
        return replace(resolved, due_dates=self.due_dates)

    def without_its_end(self) -> Iterator[Occurrence]:
        """Yield the line's occurrences by place, as if it had no end, to the calendar's last."""
        return occurrences(
            endless(self.resolved), self.calendar, through=CALENDAR_DATE_MAX,
        )

    def days_through(self, place_in_line: int) -> dict[int, date]:
        """Return ``{place: day}`` for the places through *place_in_line*, its end not asked."""
        return {
            occurrence.place_in_line: occurrence.day for occurrence in takewhile(
                lambda one: one.place_in_line <= place_in_line, self.without_its_end(),
            )
        }

    def first_from(self, place_in_line: int, through: int | None) -> Occurrence | None:
        """Return the first occurrence at *place_in_line* or after it, its end not asked.

        Args:
            place_in_line: The place.
            through: The last place to look at, or ``None`` for no last.

        Returns:
            The occurrence, or ``None`` where the line names none of those places.
        """
        found = next(
            (one for one in self.without_its_end() if one.place_in_line >= place_in_line),
            None,
        )
        if found is None or (through is not None and found.place_in_line > through):
            return None
        return found


@dataclass
class _EndAsked:
    """What a line's end date says of one set of its terms, before the change.

    Attributes:
        terms: The set.
        admitted: Its places on or before the end, in order.
        stopped: The first place the end stops, or ``None`` where it stops none.
    """

    terms: ResolvedStretch
    admitted: list[Occurrence] = field(default_factory=list)
    stopped: Occurrence | None = None


def with_its_end(
    before: DatedLine, after: DatedLine, *,
    keeps_its_place: Callable[
        [ResolvedStretch, Occurrence], bool
    ] = lambda terms, occurrence: True,
) -> AuthoredLine:
    """Return *after*'s line with the end that admits the same bills as *before*'s.

    **An end date follows the last bill it admits** (**ruling#5682**), to its new day where
    that is later, **and stays short of every bill it stopped**: the day before the first of
    those that would now fall inside it.  A card payment due the 27th that ends Mar 31, the
    due day corrected to the 2nd: Mar 27's is due Apr 2, and an end left on Mar 31 would drop
    it.  All of the line's terms are asked, since an older bill can be the last one admitted
    or the first one stopped.

    **An end moved stores the first place it had stopped** (step#5218's Decision on ends).
    $50.00 a week with Feb 28's still due, then $200.00 every paycheck from Mar 1, ends Feb
    28.  Mar 1's payday moved to Feb 27 brings the end to Feb 26, which stops the $200.00s
    from their first on and never Feb 28's $50.00.

    **Where the change counts places afresh an end date is its owner's date and stands**,
    never before the first bill still to come: paid every week where it was every two, the
    twelfth payday is another day of another month.  From the first such place on it may stop
    any, whichever it could stop until then.

    Args:
        before: The line as stored.
        after: The same line, its terms restated and its end as stored.
        keeps_its_place: Whether an occurrence of *before*'s, planned under the terms given
            with it, is the same bill at its place afterwards.  Asked first of the last bill
            each set of terms has within the end.

    Returns:
        *after*'s line, ending there; as given where it has no end date.  It is for the
        caller to refuse an end that leaves the line no bill at all
        (:func:`~app.services.recurrence.ends_before_its_first`).
    """
    spec = after.line.newest
    end = spec.end_bound.end_date
    if end is None:
        return after.line
    reaches, stops, may_stop = [end], [], []
    for asked in _asked_of_each_set(before, end):
        last = asked.admitted[-1] if asked.admitted else None
        if last is not None and not keeps_its_place(asked.terms, last):
            reaches.append(spec.stated_day)
            may_stop.append(next(
                one.place_in_line for one in asked.admitted
                if not keeps_its_place(asked.terms, one)
            ))
            continue
        if last is not None:
            its_new_day = after.first_from(last.place_in_line, last.place_in_line)
            if its_new_day is not None:
                reaches.append(its_new_day.day)
        if asked.stopped is not None:
            may_stop.append(asked.stopped.place_in_line)
            comes_first = after.first_from(
                asked.stopped.place_in_line, asked.terms.through_place,
            )
            if comes_first is not None:
                stops.append(comes_first.day - _ONE_DAY)
    moved = min([max(reaches), *stops])
    if moved == end:
        may_stop.append(spec.end_from_place)
    return replace(after.line, newest=replace(
        spec, end_bound=EndsOnDate(on=moved),
        end_from_place=min(may_stop, default=spec.end_from_place),
    ))


def _asked_of_each_set(before: DatedLine, end: date) -> tuple[_EndAsked, ...]:
    """Return which bills of *before*'s line *end* admits and stops, a set of terms at a time.

    Args:
        before: The line as stored.
        end: The date it stops on.

    Returns:
        One :class:`_EndAsked` for each set.  A place past the end that the end may not stop
        (:attr:`~app.services.recurrence.RecurrenceSpec.end_from_place`) is in neither.
    """
    stops_from = before.line.newest.end_from_place
    asked = {
        terms.from_place: _EndAsked(terms) for terms in before.resolved.stretches
    }
    newest = before.resolved.newest.from_place
    for one in before.without_its_end():
        of_a_set = asked[before.resolved.terms_at(one.place_in_line).from_place]
        if one.day <= end:
            of_a_set.admitted.append(one)
        elif of_a_set.stopped is None and one.place_in_line >= stops_from:
            of_a_set.stopped = one
            if of_a_set.terms.from_place == newest:
                break
    return tuple(asked.values())


__all__ = ["DatedLine", "with_its_end"]
