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
* which stay due on a day the schedule has none, which of them the save asks about, and which
  its end removes for good are :func:`~app.services.off_schedule.taken_off_schedule`'s.

Services-boundary discipline (``CLAUDE.md`` Architecture): the definition's line, a
submission and the accounts the form names in, plain values out; no Flask symbol, no write.
"""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import date
from heapq import merge
from operator import attrgetter

from app.services._line_dates import stays_from_before, takes_its_new_day
from app.services.line_places import DefinitionLine, LinePlace
from app.services.line_start import once_it_begins
from app.services.loan_next_due import settle_on_its_loan
from app.services.next_due import SettledNextDue, settle_on_line
from app.services.off_schedule import (
    GoneRow,
    places_never_removed,
    taken_off_schedule,
)
from app.services.pay_calendar import DerivedPeriod
from app.services.recurrence import (
    UNSET,
    OccurrencePlacement,
    RecurrenceSubmission,
    ResolvedRecurrence,
    books_admit,
    occurrences,
    place as paycheck_of,
)
from app.services.recurring_definition import (
    UnsavedDefinition,
    resolved_submission,
    rows_an_edit_adds,
)
from app.utils.dates import CALENDAR_DATE_MAX

#: How many occurrences the list holds, where the schedule has that many left.
COMING_DATES_LISTED = 5

#: How many it holds after the one that takes the date typed, however far ahead that is.
_LISTED_AFTER_THE_TYPED_ONE = 2


@dataclass(frozen=True)
class ComingDate:
    """One occurrence still to be paid, as it stands and as the save leaves it.

    Attributes:
        place_in_line: Its place in the schedule's line, which a pick posts, or ``None`` for
            one that stays due though the schedule has none that day.
        due_now: The day it is due as things stand, or ``None`` where nothing is.  Where the
            save changes how often it repeats, what is due on :attr:`due_after` now.
        due_after: The day it is due once saved.
        paycheck: The one it comes out of once saved, or ``None`` past the saved paychecks.
        takes_the_date: Whether it is the one due on the date typed.
        could_take_the_date: Whether the owner may have it be that one.
        waits_for: The date the save gives it where that is past the saved paychecks and it
            stays on :attr:`due_after` until that paycheck is added, or ``None``.
    """

    place_in_line: int | None
    due_now: date | None
    due_after: date
    paycheck: DerivedPeriod | None
    takes_the_date: bool = False
    could_take_the_date: bool = False
    waits_for: date | None = None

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
        return any(one.due_now != one.due_after for one in self.dates)

    @property
    def waiting(self) -> tuple[ComingDate, ...]:
        """Those that stay as they are until the plan reaches their new date."""
        return tuple(one for one in self.dates if one.waits_for is not None)


def coming_dates(
    line: DefinitionLine, submission: RecurrenceSubmission,
    definition: UnsavedDefinition, *, dated_by_its_loan: bool,
) -> ComingDates:
    """Return what is due next once *submission* is saved.

    Args:
        line: The definition's line as it stands, read before any write.
        submission: What the edit form states, a cadence among it.
        definition: The accounts the form names, each owner-checked by the caller, and
            whether it is an envelope.
        dated_by_its_loan: Whether the loan it pays once saved sets its dates, so its form
            states none.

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
    saved = _as_saved(line, settled.submission, definition)
    typed_place = settled.submission.typed_place
    begins = (
        once_it_begins(line, saved, typed_place=typed_place)
        if settled.starts_a_new_rhythm else None
    )
    changes_the_end = _changes_the_end(line, settled)
    off = taken_off_schedule(line, saved, begins, changes_the_end=changes_the_end)
    # A change of rhythm settles afresh which row answers each date; on any other save each
    # row keeps the place it has.
    held = line.rows if begins is None else {
        number: line.place_taken_by(row, number) for number, row in begins.rows.items()
    }
    rows = [
        *_from_before(line, saved, changes_the_end=changes_the_end),
        *_on_its_dates(line, saved, held, typed_place=typed_place),
        *(
            ComingDate(
                place_in_line=None, due_now=row.day, due_after=row.day,
                paycheck=line.ctx.calendar().period_by_id(row.pay_period_id),
            )
            for row in off.staying
        ),
    ]
    in_order = attrgetter("due_after")
    return ComingDates(
        dates=_listed(settled, saved.starts_on, merge(
            sorted(rows, key=in_order),
            _still_to_be_planned(
                line, saved, held, is_a_new_rhythm=settled.starts_a_new_rhythm,
            ),
            key=in_order,
        )),
        notice=settled.notice,
        gone_by=None if settled.gone_by is None else DateGoneBy(
            day=settled.gone_by,
            new_schedule_starts=saved.starts_on if settled.starts_a_new_rhythm else None,
        ),
        asks_what_starts_it=settled.names_no_date,
        asked_about=tuple(row.day for row in off.staying if row.is_asked_about),
        gone_for_good=off.gone_for_good,
    )


def _listed(
    settled: SettledNextDue, starts_on: date, coming_dates_in_order: Iterator[ComingDate],
) -> tuple[ComingDate, ...]:
    """Return the first of *coming_dates_in_order*, each marked with what a pick can do to it.

    Args:
        settled: What the date typed came to.
        starts_on: The first of the schedule's dates once saved, the one typed where one was.
        coming_dates_in_order: Every one still to be paid once saved, without end where the
            schedule has none.

    Returns:
        At least :data:`COMING_DATES_LISTED` where that many are left, and on past the one
        that takes the date typed.
    """
    marked = settled.marks
    could_take = frozenset(place.number for place in settled.could_take)
    listed: list[ComingDate] = []
    still_to_list = 0 if marked is None else _LISTED_AFTER_THE_TYPED_ONE
    is_past_it = False
    for coming in coming_dates_in_order:
        place = coming.place_in_line
        takes_it = place is not None and place == marked
        listed.append(coming if place is None else replace(
            coming, takes_the_date=takes_it, could_take_the_date=place in could_take,
        ))
        if is_past_it:
            still_to_list -= 1
        is_past_it = is_past_it or takes_it or coming.due_after > starts_on
        if len(listed) >= COMING_DATES_LISTED and still_to_list <= 0:
            break
    return tuple(listed)


def _as_saved(
    line: DefinitionLine, submission: RecurrenceSubmission,
    definition: UnsavedDefinition,
) -> ResolvedRecurrence:
    """Return what the schedule means once *submission*, its date settled, is saved.

    Args:
        line: See :func:`coming_dates`.
        submission: The settled submission.
        definition: See :func:`coming_dates`.

    Returns:
        The recurrence, its stop and its books the ones the form's accounts give it.
    """
    template, ctx = line.template, line.ctx
    return resolved_submission(
        submission.applied_to(template.recurrence_rule), definition, ctx,
        rows_an_edit_adds(template, ctx, submission, line.today),
    )


def _changes_the_end(line: DefinitionLine, settled: SettledNextDue) -> bool:
    """Whether the save changes when *line*'s definition ends, as its pass will be told."""
    return settled.submission.changes_the_end(line.template.recurrence_rule)


def _staying(line: DefinitionLine, row: LinePlace) -> ComingDate:
    """Return *row* as one whose day and paycheck the save leaves alone."""
    return ComingDate(
        place_in_line=row.number, due_now=row.due, due_after=row.due,
        paycheck=line.ctx.calendar().period_by_id(row.pay_period_id),
    )


def _from_before(
    line: DefinitionLine, saved: ResolvedRecurrence, *, changes_the_end: bool,
) -> list[ComingDate]:
    """Return the unpaid rows from before *saved*'s dates start, each on its own day.

    Args:
        line: The line as it stood.
        saved: What the save leaves (:func:`_as_saved`).
        changes_the_end: See :func:`_changes_the_end`.

    Returns:
        Those of how it repeated before, and those kept from before a re-dating, but for one
        an end the save changes stops (:func:`~app.services._line_dates.stays_from_before`).
    """
    return [
        _staying(line, row) for row in line.rows.values()
        if row.number < saved.starts_at_place and row.is_unpaid and stays_from_before(
            saved, row.number, row.day, changes_the_end=changes_the_end,
        )
    ]


def _on_its_dates(
    line: DefinitionLine, saved: ResolvedRecurrence, held: Mapping[int, LinePlace], *,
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
    found: list[ComingDate] = []
    past_the_saved: dict[int, date] = {}
    for one in occurrences(saved, calendar, through=CALENDAR_DATE_MAX):
        if one.place_in_line > last:
            break
        row = held.get(one.place_in_line)
        if row is None or not row.is_unpaid:
            continue
        paycheck = paycheck_of(one.day, calendar, saved.placement)
        if takes_its_new_day(
            OccurrencePlacement(one.day, row.number, paycheck), line.today,
            is_there_now=row.day == row.due == one.day,
            by_hand=row.is_by_hand, is_typed=row.number == typed_place,
        ):
            found.append(ComingDate(
                place_in_line=row.number, due_now=row.due, due_after=one.day,
                paycheck=paycheck,
            ))
        elif not row.is_by_hand and line.is_not_saved_yet(one.day, saved):
            past_the_saved[row.number] = one.day
        else:
            found.append(_staying(line, row))
    waiting = places_never_removed(line, past_the_saved)
    return found + [
        replace(
            _staying(line, held[number]),
            waits_for=None if day == held[number].day else day,
        ) if number in waiting else ComingDate(
            place_in_line=number, due_now=held[number].day, due_after=day, paycheck=None,
        )
        for number, day in past_the_saved.items()
    ]


def _still_to_be_planned(
    line: DefinitionLine, saved: ResolvedRecurrence, held: Mapping[int, LinePlace], *,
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
    calendar = line.ctx.calendar()
    of_old = attrgetter("day" if is_a_new_rhythm else "number")
    of_new = attrgetter("day" if is_a_new_rhythm else "place_in_line")
    planned = (
        place for place in line.of_this_rhythm(line.places())
        if place.number not in line.rows
    )
    now = next(planned, None)
    for one in occurrences(saved, calendar, through=CALENDAR_DATE_MAX):
        if one.place_in_line in held:
            continue
        paycheck = paycheck_of(one.day, calendar, saved.placement)
        last_day = one.day if paycheck is None else paycheck.end_date
        if last_day < line.today or not books_admit(saved, calendar, one.day):
            continue
        if paycheck is None and not line.is_not_saved_yet(one.day, saved):
            continue
        while now is not None and of_old(now) < of_new(one):
            now = next(planned, None)
        is_due_now = (
            now is not None and of_old(now) == of_new(one)
            and line.is_not_planned_yet(now) and line.still_has(now)
        )
        yield ComingDate(
            place_in_line=one.place_in_line, due_now=now.day if is_due_now else None,
            due_after=one.day, paycheck=paycheck,
        )


__all__ = ["COMING_DATES_LISTED", "ComingDate", "ComingDates", "coming_dates"]
