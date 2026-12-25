"""
Shekel Budget App -- What is due next once an edit is saved, worked out before it is

A recurring definition's edit page lists the occurrences still to be paid with the dates a
save would leave them, and offers the ones that could take the date typed in "Next due"
(**ruling#5860**).  :func:`coming_dates` is that list.

**It cannot list what the save would not do**, because each half is the save's own answer:

* which occurrence takes the date typed, why one is refused, and which the owner may pick
  are :func:`~app.services.next_due.settle_on_line`'s, and the dates a loan gives its own
  payment are :func:`~app.services.loan_next_due.settle_on_its_loan`'s;
* the dates the schedule then gives, and where they stop, are
  :func:`~app.services.recurring_definition.resolved_submission`'s;
* which row answers each date of a new rhythm is
  :func:`~app.services.line_start.once_it_begins`'s;
* whether an unpaid one moves to its new date or keeps its own is
  :func:`~app.services._line_dates.takes_its_new_day`, which the maintain pass asks of each
  row, and whether one that cannot move yet waits is
  :func:`~app.services.off_schedule.places_never_removed`'s;
* which day each is due, one a card counts from the day it came onto it among them, and
  which the save leaves on the account they are on, are
  :class:`~app.services._edit_once_saved.EditOnceSaved`'s;
* which stay due on a day the schedule has none, which of them the save asks about, and which
  its end removes for good are :func:`~app.services.off_schedule.taken_off_schedule`'s.

Services-boundary discipline (``CLAUDE.md`` Architecture): the definition's line, a
submission and the accounts the form names in, plain values out; no Flask symbol, no write.
"""

from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import date
from heapq import merge
from operator import attrgetter

from app.services._edit_once_saved import EditOnceSaved, once_saved
from app.services._line_dates import has_passed, stays_from_before, takes_its_new_day
from app.services.line_places import DefinitionLine, LinePlace
from app.services.line_start import BeginningLine, once_it_begins
from app.services.loan_next_due import settle_on_its_loan
from app.services.next_due import SettledNextDue, settle_on_line
from app.services.off_schedule import (
    GoneRow,
    OffSchedule,
    places_never_removed,
    taken_off_schedule,
)
from app.services.pay_calendar import DerivedPeriod
from app.services.recurrence import (
    UNSET,
    OccurrencePlacement,
    RecurrenceSubmission,
    books_admit,
    occurrences,
    place as paycheck_of,
)
from app.services.recurring_definition import UnsavedDefinition
from app.utils.dates import CALENDAR_DATE_MAX

#: How many occurrences the list holds, where the schedule has that many left.
COMING_DATES_LISTED = 5

#: How many it holds after the one that takes the date typed, however far ahead that is.
_LISTED_AFTER_THE_TYPED_ONE = 2


@dataclass(frozen=True)
class ComingDate:
    """One occurrence still to be paid, as it stands and as the save leaves it.

    Attributes:
        place_in_line: Its place in the schedule's line as it stands, which a pick posts, or
            ``None`` for one with no place there: a new repeat's own, and one that stays due
            though an earlier save took it off the schedule.
        due_now: The day it is due as things stand, or ``None`` where nothing is.
        due_after: The day it is due once saved, or ``None`` where it is due no longer.
        paycheck: The one it comes out of once saved, or ``None`` past the saved paychecks.
        takes_the_date: Whether it is the one due on the date typed.
        could_take_the_date: Whether the owner may have it be that one.
        waits_for: The date the save gives it where that is past the saved paychecks and it
            stays on :attr:`due_after` until that paycheck is added, or ``None``.
    """

    place_in_line: int | None
    due_now: date | None
    due_after: date | None
    paycheck: DerivedPeriod | None
    takes_the_date: bool = False
    could_take_the_date: bool = False
    waits_for: date | None = None

    @property
    def is_changed(self) -> bool:
        """Whether the save leaves it due another day than it is now, or due no longer."""
        return self.due_now != self.due_after

    @property
    def listed_on(self) -> date:
        """The day it is listed at: the one it is due once saved, else the one it was due.

        One with neither is the way back to a new repeat's first date taking no bill's place,
        and comes before them all.
        """
        return self.due_after or self.due_now or date.min

    @property
    def day_given(self) -> date:
        """The day the schedule gives it once saved, though it may still be waiting for it."""
        return self.due_after if self.waits_for is None else self.waits_for


@dataclass(frozen=True)
class DateGoneBy:
    """A date typed that has already passed.

    Attributes:
        day: The date.
        new_schedule_starts: Where the save changes how often it repeats, the first of the new
            dates, which are counted from *day*.  ``None`` where *day* states the day alone.
    """

    day: date
    new_schedule_starts: date | None


@dataclass(frozen=True)
class ComingDates:
    """What an edit page shows is due next.

    Attributes:
        dates: The occurrences still to be paid, in the order they are due once saved.
            Empty where the save is refused, and where nothing more is due.
        refusal: Why the save would be refused, in the words it would use, or ``None``.
        notice: What the save would say beside going ahead, or ``None``.
        gone_by: The date typed where it has passed, and what it does, or ``None``.
        asks_what_starts_it: Whether the save changes how often it repeats and names no
            date, so the one marked is the one the new schedule starts with.
        asked_about: The days of those the save asks whether to keep, in order, however far
            ahead of :attr:`dates` they are: each was changed by hand, and this save takes
            it off the schedule.
        gone_for_good: The unpaid ones from before the schedule's current dates that the end
            stated removes, in order: taking the end away later does not bring them back.
    """

    dates: tuple[ComingDate, ...] = ()
    refusal: str | None = None
    notice: str | None = None
    gone_by: DateGoneBy | None = None
    asks_what_starts_it: bool = False
    asked_about: tuple[date, ...] = ()
    gone_for_good: tuple[GoneRow, ...] = ()

    @property
    def taking(self) -> ComingDate | None:
        """The one that takes a date typed of today or later, or ``None`` for no such date."""
        return next((one for one in self.dates if one.takes_the_date), None)

    @property
    def changes_a_date(self) -> bool:
        """Whether the save leaves any of them due another day than it is now."""
        return any(one.is_changed for one in self.dates)

    @property
    def waiting(self) -> tuple[ComingDate, ...]:
        """Those that stay as they are until the plan reaches their new date."""
        return tuple(one for one in self.dates if one.waits_for is not None)


def coming_dates(
    line: DefinitionLine, submission: RecurrenceSubmission,
    definition: UnsavedDefinition, *, dated_by_its_loan: bool, takes_effect_on: date,
) -> ComingDates:
    """Return what is due next once *submission* is saved.

    Args:
        line: The definition's line as it stands, read before any write.
        submission: What the edit form states, a cadence among it.
        definition: The accounts the form names, each owner-checked by the caller, and
            the paychecks it is an envelope in once saved.
        dated_by_its_loan: Whether the loan it pays once saved sets its dates, so its form
            states none.
        takes_effect_on: The first day whose paycheck's bills go to the accounts named: the
            form's "Amount effective from", or today.

    Returns:
        The :class:`ComingDates`: at least :data:`COMING_DATES_LISTED` where that many are
        left, and on past the one that takes the date typed.  **A pick that cannot take the
        date is dropped for the app's own choice**: the save posts the one this list marks,
        and its owner sees it move before saving.

    Raises:
        RecurrenceResolutionError: The form states a repeat the application cannot read.
        BaselineMissingError: See
            :func:`~app.services.recurring_definition.resolved_submission`.
    """
    if dated_by_its_loan:
        settled = settle_on_its_loan(line, submission, definition)
    else:
        settled = settle_on_line(line, submission, definition)
        if settled.refusal is not None and submission.taken_by is not UNSET:
            settled = settle_on_line(
                line, replace(submission, taken_by=UNSET), definition,
            )
    if settled.refusal is not None:
        return ComingDates(refusal=settled.refusal)
    saved = once_saved(line, settled.submission, definition, takes_effect_on)
    typed_place = settled.submission.typed_place
    begins = (
        once_it_begins(line, saved.repeat, typed_place=typed_place)
        if settled.starts_a_new_rhythm else None
    )
    off = taken_off_schedule(
        line, saved.repeat, begins, changes_the_end=saved.changes_the_end,
    )
    # A change of rhythm settles afresh which row answers each date; on any other save each
    # row keeps the place it has.
    held = line.rows if begins is None else {
        number: line.place_taken_by(row, number) for number, row in begins.rows.items()
    }
    lines = _on_their_own(line, saved, off, begins)
    on_its_dates = _on_its_dates(line, saved, held, typed_place=typed_place)
    planned = _still_to_be_planned(
        line, saved, held, is_a_new_rhythm=settled.starts_a_new_rhythm,
    )
    if settled.starts_a_new_rhythm:
        lines, planned = _beside_the_old_ones(
            line, settled, lines, _merged(on_its_dates, planned),
        )
    else:
        lines, planned = _on_the_same_places(line, settled, lines + on_its_dates, planned)
    return ComingDates(
        dates=_listed(settled, saved.repeat.starts_on, lines, planned),
        notice=settled.notice,
        gone_by=None if settled.gone_by is None else DateGoneBy(
            day=settled.gone_by,
            new_schedule_starts=(
                saved.repeat.starts_on if settled.starts_a_new_rhythm else None
            ),
        ),
        asks_what_starts_it=settled.names_no_date,
        asked_about=tuple(row.day for row in off.staying if row.is_asked_about),
        gone_for_good=off.gone_for_good,
    )


def _on_their_own(
    line: DefinitionLine, saved: EditOnceSaved, off: OffSchedule,
    begins: BeginningLine | None,
) -> list[ComingDate]:
    """Return the rows that stay due though *saved* gives them no date.

    Args:
        line: The line as it stood.
        saved: What the save leaves.
        off: What the save takes off the schedule.
        begins: The line a new repeat begins, or ``None``.

    Returns:
        Those from before its dates, and those a save never removes unasked, in any order.
        The save dates again those left over from an ended paycheck alone: one off the
        schedule that is kept for its owner's records stays as it is, account and all.
    """
    return [
        *_from_before(line, saved, begins),
        *(
            ComingDate(
                place_in_line=row.place_in_line, due_now=row.day,
                due_after=saved.day_of(row.row_id, None) if row.is_left_over else row.day,
                paycheck=line.ctx.calendar().period_by_id(row.pay_period_id),
            )
            for row in off.staying
        ),
    ]


def _merged(
    some: Iterable[ComingDate], in_order: Iterator[ComingDate],
) -> Iterator[ComingDate]:
    """Return *some*, in any order, and those of *in_order*, by the day each is listed at."""
    listed_on = attrgetter("listed_on")
    return merge(sorted(some, key=listed_on), in_order, key=listed_on)


def _through(
    is_far_enough: Callable[[ComingDate], bool], in_order: Iterator[ComingDate],
) -> list[ComingDate]:
    """Take from *in_order*, which may never end, through the first that *is_far_enough*."""
    taken: list[ComingDate] = []
    for coming in in_order:
        taken.append(coming)
        if is_far_enough(coming):
            break
    return taken


def _with_nothing_due(
    line: DefinitionLine, one: LinePlace, *, marks: int | None,
) -> ComingDate:
    """Return the line of *one*, which a pick could name and the save leaves nothing due for.

    "No longer due" where it is due now.  Where nothing is, "nothing" and "no change": the way
    back to the application's own choice, where that takes no bill's place.  The one *marks*
    names has no dot, as no save writes the date typed for it.
    """
    return ComingDate(
        place_in_line=None if one.number == marks else one.number,
        due_now=one.due if line.is_due_now(one) else None, due_after=None, paycheck=None,
    )


def _on_the_same_places(
    line: DefinitionLine, settled: SettledNextDue, rows: list[ComingDate],
    planned: Iterator[ComingDate],
) -> tuple[list[ComingDate], Iterator[ComingDate]]:
    """Return the lines of a save that repeats as it did, one for each a pick could name.

    Picking an earlier bill puts the later ones on later dates, so one of those can fall past
    the end: $100.00 a paycheck to Mar 18, with Feb 22 typed and picked for Jan 9's, has Jan
    23's due Mar 6, and Feb 6's no longer due.

    Args:
        line: The line as it stood.
        settled: What the save's date came to.
        rows: The rows the save leaves due, in any order.
        planned: The dates no row answers yet, in order.

    Returns:
        ``(lines, rest)``: every line with a dot among *lines*, in any order, and the dates
        after them, without end where the schedule has none.
    """
    last = max((one.number for one in settled.could_take), default=0)
    lines = rows + _through(lambda coming: coming.place_in_line >= last, planned)
    has_a_line = {coming.place_in_line for coming in lines}
    return lines + [
        _with_nothing_due(line, one, marks=settled.marks) for one in settled.could_take
        if one.number not in has_a_line
        and (one.number != settled.marks or line.is_due_now(one))
    ], planned


def _beside_the_old_ones(
    line: DefinitionLine, settled: SettledNextDue, on_their_own: list[ComingDate],
    new_ones: Iterator[ComingDate],
) -> tuple[list[ComingDate], Iterator[ComingDate]]:
    """Return the lines of a new repeat, one for each old bill a pick could name.

    **A dot posts a place in the schedule there is now** (step#5216's Decision for its
    task#6414), and *new_ones* are numbered by the schedule that takes it over, so the dot of
    April's old bill sat on the new one's May 28.  $100.00 on the 25th, made every 2 months
    from Mar 28, reads: Mar 25 is due Mar 28; Apr 25 is no longer due; May 28 is new.

    Args:
        line: The line as it stood.
        settled: What the save's date came to, how often it repeats changed.
        on_their_own: The old rows that stay due beside the new dates.
        new_ones: The new schedule's dates in order, without end where it has none.

    Returns:
        ``(lines, rest)``, as :func:`_on_the_same_places` has them.  The new schedule's first
        has the dot marked, and the day the bill whose place it takes is due now, where that
        bill goes: rent of Mar 20 made every paycheck is due Mar 6, and Mar 20 as before, so
        it does not go to Mar 6.  A later one has the dot of the old bill due that very day.
        Where the bill whose place it takes stays due beside it, that one has no dot.  **That
        bill is named where there is none to pick too**, after a date gone by and for a
        payment its loan dates: a mortgage of Apr 1 made every paycheck is due Apr 10.
    """
    first = settled.submission.starts_at_place
    kept = {coming.place_in_line for coming in on_their_own}
    offered = [one for one in settled.could_take if one.number not in kept]
    due = {one.number: one for one in offered if line.is_due_now(one)}
    replaced = line.place_at(first)
    if first not in kept and line.is_due_now(replaced):
        due[first] = replaced
    last = max((one.due for one in due.values()), default=date.min)
    lines = _through(lambda coming: coming.due_after >= last, new_ones)
    if first in due and any(coming.due_after == due[first].due for coming in lines):
        del due[first]
    for at, new in enumerate(lines):
        if new.place_in_line == first and first in due:
            lines[at] = replace(new, due_now=due.pop(first).due)
            continue
        old = next((one for one in due.values() if one.due == new.due_now), None)
        if old is not None:
            del due[old.number]
        if new.place_in_line != first:
            lines[at] = replace(new, place_in_line=None if old is None else old.number)
    return [
        *(
            replace(one, place_in_line=None) if one.place_in_line == first else one
            for one in on_their_own
        ),
        *lines,
        *(
            _with_nothing_due(line, one, marks=first) for one in offered
            if one.number in due or one.number != first and not line.is_due_now(one)
        ),
    ], (replace(new, place_in_line=None) for new in new_ones)


def _listed(
    settled: SettledNextDue, starts_on: date, lines: list[ComingDate],
    rest: Iterator[ComingDate],
) -> tuple[ComingDate, ...]:
    """Return the first of *lines* and *rest* by day, each marked with what a pick can do to it.

    Args:
        settled: What the date typed came to.
        starts_on: The first of the schedule's dates once saved, the one typed where one was.
        lines: Every one with a dot among them, in any order.
        rest: The later dates, in order and without end where the schedule has none.

    Returns:
        At least :data:`COMING_DATES_LISTED` where that many are left, and on past the one
        that takes the date typed and every other that could, so the way back to the
        application's own choice is never off the end.
    """
    marked = settled.marks
    could_take = frozenset(place.number for place in settled.could_take)
    dots_left = could_take & {coming.place_in_line for coming in lines}
    listed: list[ComingDate] = []
    still_to_list = 0 if marked is None else _LISTED_AFTER_THE_TYPED_ONE
    is_past_it = False
    for coming in _merged(lines, rest):
        place = coming.place_in_line
        takes_it = place is not None and place == marked
        listed.append(coming if place is None else replace(
            coming, takes_the_date=takes_it, could_take_the_date=place in could_take,
        ))
        dots_left -= {place}
        if is_past_it:
            still_to_list -= 1
        is_past_it = is_past_it or takes_it or coming.listed_on > starts_on
        if len(listed) >= COMING_DATES_LISTED and still_to_list <= 0 and not dots_left:
            break
    return tuple(listed)


def _staying(
    line: DefinitionLine, saved: EditOnceSaved, place: LinePlace,
    paycheck: DerivedPeriod | None = None,
) -> ComingDate:
    """Return *place*'s row as one that answers the date it does now, where it is now.

    Args:
        line: The line as it stood.
        saved: What the save leaves.
        place: A place an unpaid row holds.
        paycheck: See :meth:`EditOnceSaved.day_of`.

    Returns:
        The :class:`ComingDate`.  The day it is due can change all the same: put on a card
        after that day, it is due the day it is put there.
    """
    return ComingDate(
        place_in_line=place.number, due_now=place.due,
        due_after=saved.day_of(place.row.row_id, paycheck),
        paycheck=line.ctx.calendar().period_by_id(place.row.pay_period_id),
    )


def _from_before(
    line: DefinitionLine, saved: EditOnceSaved, begins: BeginningLine | None,
) -> list[ComingDate]:
    """Return the unpaid rows from before *saved*'s dates start, each on its own day.

    Args:
        line: The line as it stood.
        saved: What the save leaves.
        begins: The line a new repeat begins, which takes some of them out, or ``None``.

    Returns:
        Those of how it repeated before, and those kept from before a re-dating, but for one
        an end the save changes stops (:func:`~app.services._line_dates.stays_from_before`).
    """
    return [
        _staying(line, saved, row) for row in line.rows.values()
        if row.number < saved.repeat.starts_at_place and row.is_unpaid
        and not (
            begins is not None
            and begins.takes_over.replaces(row.number, row.day, is_paid=False)
        )
        and stays_from_before(
            saved.repeat, row.number, row.day, changes_the_end=saved.changes_the_end,
        )
    ]


def _on_its_dates(
    line: DefinitionLine, saved: EditOnceSaved, held: Mapping[int, LinePlace], *,
    typed_place: int | None,
) -> list[ComingDate]:
    """Return the unpaid rows that answer *saved*'s dates, each where the save leaves it.

    Args:
        line: The line as it stood.
        saved: What the save leaves.
        held: The rows that answer its dates, by place, as they stand.
        typed_place: The place the date typed is for, or ``None``.

    Returns:
        One the pass moves on its new date (:func:`~app.services._line_dates
        .takes_its_new_day`).  One whose date the saved paychecks do not reach on that date
        too, in no paycheck, where the pass removes it and the next extension plans it again;
        and on its own day, with that date beside it, where no pass removes it
        (:func:`~app.services.off_schedule.places_never_removed`).  Every other on its own.
    """
    calendar, last = line.ctx.calendar(), max(held, default=0)
    repeat = saved.repeat
    found: list[ComingDate] = []
    past_the_saved: dict[int, date] = {}
    for one in occurrences(repeat, calendar, through=CALENDAR_DATE_MAX):
        if one.place_in_line > last:
            break
        row = held.get(one.place_in_line)
        if row is None or not row.is_unpaid:
            continue
        paycheck = paycheck_of(one.day, calendar, repeat.placement)
        is_its_date = row.day == one.day
        if takes_its_new_day(
            OccurrencePlacement(one.day, row.number, paycheck),
            is_past=has_passed(repeat, calendar, one.day, line.today),
            is_there_now=is_its_date and not row.has_its_own_date,
            by_hand=row.is_by_hand, is_typed=row.number == typed_place,
        ):
            found.append(ComingDate(
                place_in_line=row.number, due_now=row.due, due_after=one.day,
                paycheck=paycheck,
            ))
        elif not row.is_by_hand and line.is_not_saved_yet(one.day, repeat):
            past_the_saved[row.number] = one.day
        else:
            found.append(
                _staying(line, saved, row, paycheck if is_its_date else None),
            )
    waiting = places_never_removed(line, past_the_saved)
    return found + [
        replace(
            _staying(line, saved, held[number]),
            waits_for=None if day == held[number].day else day,
        ) if number in waiting else ComingDate(
            place_in_line=number, due_now=held[number].due, due_after=day, paycheck=None,
        )
        for number, day in past_the_saved.items()
    ]


def _still_to_be_planned(
    line: DefinitionLine, saved: EditOnceSaved, held: Mapping[int, LinePlace], *,
    is_a_new_rhythm: bool,
) -> Iterator[ComingDate]:
    """Yield *saved*'s dates that no row answers yet, in order.

    Args:
        line: The line as it stood.
        saved: What the save leaves.
        held: The rows that answer its dates, by place.
        is_a_new_rhythm: Whether the save changes how often it repeats.

    Yields:
        Each date the save, or a later extension of the paychecks, writes a row for: not one
        whose paycheck is over or that is before the first payday, nor one the definition's
        books hold.  **What is due there now
        is what the schedule as it stands is still to plan there**: at that place in the line,
        or, where how often it repeats changes and the places with it, on that very day.  A
        yearly bill due Jun 15, past the saved paychecks, made monthly from Jun 15 has it due
        now; its Jul 15 is new.
    """
    calendar, repeat = line.ctx.calendar(), saved.repeat
    of_old = attrgetter("day" if is_a_new_rhythm else "number")
    of_new = attrgetter("day" if is_a_new_rhythm else "place_in_line")
    planned = (
        place for place in line.of_this_rhythm(line.places())
        if place.number not in line.rows
    )
    now = next(planned, None)
    for one in occurrences(repeat, calendar, through=CALENDAR_DATE_MAX):
        if one.place_in_line in held:
            continue
        paycheck = paycheck_of(one.day, calendar, repeat.placement)
        last_day = one.day if paycheck is None else paycheck.end_date
        if last_day < line.today or not books_admit(repeat, calendar, one.day):
            continue
        if paycheck is None and not line.is_not_saved_yet(one.day, repeat):
            continue
        while now is not None and of_old(now) < of_new(one):
            now = next(planned, None)
        is_due_now = (
            now is not None and of_old(now) == of_new(one)
            and line.is_not_planned_yet(now) and line.still_has(now)
        )
        yield ComingDate(
            place_in_line=one.place_in_line, due_now=now.day if is_due_now else None,
            due_after=saved.day_of_one_added(one.day, paycheck), paycheck=paycheck,
        )


__all__ = ["COMING_DATES_LISTED", "ComingDate", "ComingDates", "coming_dates"]
