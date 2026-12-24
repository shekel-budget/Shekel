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
  row;
* which stay due on a day the schedule has none, which of them the save asks about, and which
  its end removes for good are :func:`~app.services.off_schedule.taken_off_schedule`'s.

Services-boundary discipline (``CLAUDE.md`` Architecture): the definition's line, a
submission and the accounts the form names in, plain values out; no Flask symbol, no write.
"""

from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import date
from heapq import merge

from app.services._line_dates import stays_from_before, takes_its_new_day
from app.services.line_places import DefinitionLine, LinePlace
from app.services.line_start import BeginningLine, once_it_begins
from app.services.loan_next_due import settle_on_its_loan
from app.services.next_due import SettledNextDue, settle_on_line
from app.services.off_schedule import GoneRow, taken_off_schedule
from app.services.pay_calendar import DerivedPeriod
from app.services.recurrence import (
    UNSET,
    Occurrence,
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
        due_now: The day it is due as things stand, or ``None`` for one the schedule does
            not name yet.
        due_after: The day it is due once saved.
        paycheck: The one it comes out of once saved, or ``None`` past the saved paychecks.
        takes_the_date: Whether it is the one due on the date typed.
        could_take_the_date: Whether the owner may have it be that one.
    """

    place_in_line: int | None
    due_now: date | None
    due_after: date
    paycheck: DerivedPeriod | None
    takes_the_date: bool = False
    could_take_the_date: bool = False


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
        dates: The occurrences still to be paid, in the schedule's order, each left from how
            it repeated before among them by its day.  Empty where the save is refused, and
            where nothing more is due.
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


def coming_dates(
    line: DefinitionLine, submission: RecurrenceSubmission,
    definition: UnsavedDefinition, *, dated_by_its_loan: bool,
) -> ComingDates:
    """Return what is due next once *submission* is saved.

    Args:
        line: The definition's line as it stands, read before any write.
        submission: What the edit form states, a cadence among it.
        definition: The accounts the form names, each owner-checked by the caller.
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
        settled = settle_on_line(line, submission, pays_into=definition.to_account_id)
        if settled.refusal is not None and submission.taken_by is not UNSET:
            settled = settle_on_line(
                line, replace(submission, taken_by=UNSET),
                pays_into=definition.to_account_id,
            )
    if settled.refusal is not None:
        return ComingDates(refusal=settled.refusal)
    saved = _as_saved(line, settled.submission, definition)
    begins = once_it_begins(line, saved) if settled.starts_a_new_rhythm else None
    off = taken_off_schedule(
        line, saved, begins, changes_the_end=_changes_the_end(line, settled),
    )
    return ComingDates(
        dates=_listed(settled, merge(
            _from_an_older_rhythm(line, saved, settled),
            _of_this_rhythm(line, saved, settled, begins),
            (
                ComingDate(
                    place_in_line=None, due_now=row.day, due_after=row.day,
                    paycheck=line.ctx.calendar().period_by_id(row.pay_period_id),
                )
                for row in off.staying
            ),
            key=lambda coming: coming.due_after,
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
    settled: SettledNextDue, coming_dates_in_order: Iterator[ComingDate],
) -> tuple[ComingDate, ...]:
    """Return the first of *coming_dates_in_order*, each marked with what a pick can do to it.

    Args:
        settled: What the date typed came to.
        coming_dates_in_order: Every one still to be paid once saved, without end where the
            schedule has none.

    Returns:
        At least :data:`COMING_DATES_LISTED` where that many are left, and on past the one
        that takes the date typed.
    """
    typed_place = settled.submission.typed_place
    could_take = frozenset(place.number for place in settled.could_take)
    listed: list[ComingDate] = []
    for coming in coming_dates_in_order:
        place = coming.place_in_line
        listed.append(coming if place is None else replace(
            coming,
            takes_the_date=place == typed_place,
            could_take_the_date=place in could_take,
        ))
        if len(listed) >= COMING_DATES_LISTED and (
            typed_place is None
            or place is not None and place >= typed_place + _LISTED_AFTER_THE_TYPED_ONE
        ):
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


def _from_an_older_rhythm(
    line: DefinitionLine, saved: ResolvedRecurrence, settled: SettledNextDue,
) -> list[ComingDate]:
    """Return the unpaid rows of how it repeated before *saved*, in the order they are due.

    **A list of their own, because they can fall among the schedule's**: each keeps its day,
    while the schedule's first date can be set ahead of it ($50.00 due Mar 20 and 27, beside
    $200.00 due Mar 17).

    Args:
        line: The line as it stood.
        saved: What the save leaves (:func:`_as_saved`).
        settled: What the date typed came to.

    Returns:
        Each on its own day, but for one an end the save changes stops
        (:func:`~app.services._line_dates.stays_from_before`).
    """
    begins = _rhythm_begins(line, saved, settled)
    return [
        _staying(line, row)
        for row in sorted(line.rows.values(), key=lambda row: (row.day, row.number))
        if row.number < begins and _stays_due(line, row, saved, settled)
    ]


def _rhythm_begins(
    line: DefinitionLine, saved: ResolvedRecurrence, settled: SettledNextDue,
) -> int:
    """Return the first place of the rhythm the save leaves."""
    if settled.starts_a_new_rhythm:
        return saved.starts_at_place
    return min(line.rhythm_starts_at, saved.starts_at_place)


def _changes_the_end(line: DefinitionLine, settled: SettledNextDue) -> bool:
    """Whether the save changes when *line*'s definition ends, as its pass will be told."""
    return settled.submission.changes_the_end(line.template.recurrence_rule)


def _stays_due(
    line: DefinitionLine, place: LinePlace, saved: ResolvedRecurrence,
    settled: SettledNextDue,
) -> bool:
    """Whether *place*, before *saved*'s dates start, is still to be paid once it is saved."""
    return place.is_unpaid and stays_from_before(
        saved, place.number, place.day, changes_the_end=_changes_the_end(line, settled),
    )


def _of_this_rhythm(
    line: DefinitionLine, saved: ResolvedRecurrence, settled: SettledNextDue,
    begins: BeginningLine | None,
) -> Iterator[ComingDate]:
    """Yield the occurrences still to be paid of the rhythm *saved* has, in order.

    Args:
        line: The line as it stood.
        saved: What the save leaves (:func:`_as_saved`).
        settled: What the date typed came to.
        begins: The line the save begins, or ``None`` where it repeats as often as it did.

    Yields:
        The unpaid rows from before the saved dates start, each on its own day but for one
        an end the save changes stops (:func:`~app.services._line_dates
        .stays_from_before`); then each date of the schedule, less the paid and
        deleted ones.  A row that stays off the schedule is not among them
        (:func:`~app.services.off_schedule.taken_off_schedule`).
    """
    typed_place = settled.submission.typed_place
    # A change of rhythm settles afresh which row answers each date; on any other save each
    # row keeps the place it has.
    held = line.rows if begins is None else {
        number: line.place_taken_by(row, number) for number, row in begins.rows.items()
    }
    first_place = _rhythm_begins(line, saved, settled)
    stood = (place for place in line.places() if place.number >= first_place)
    now = next(stood, None)
    while now is not None and now.number < saved.starts_at_place:
        if now.number in line.rows and _stays_due(line, now, saved, settled):
            yield _staying(line, now)
        now = next(stood, None)
    for occurrence in occurrences(saved, line.ctx.calendar(), through=CALENDAR_DATE_MAX):
        while now is not None and now.number < occurrence.place_in_line:
            now = next(stood, None)
        same = now if now is not None and now.number == occurrence.place_in_line else None
        coming = _once_saved(
            line, saved, occurrence,
            _Stood(_due_now(line, same), held.get(occurrence.place_in_line)),
            is_typed=occurrence.place_in_line == typed_place,
        )
        if coming is not None:
            yield coming


@dataclass(frozen=True)
class _Stood:
    """What an occurrence was before the save.

    Attributes:
        due_now: The day its place is due, or ``None`` where nothing is due there.
        row: The row that will answer it, or ``None`` for one the save writes.
    """

    due_now: date | None
    row: LinePlace | None


def _due_now(line: DefinitionLine, now: LinePlace | None) -> date | None:
    """Return the day *now*, a place of *line* or none, is due, or ``None`` for no day.

    Args:
        line: The line as it stood.
        now: The place.

    Returns:
        Its day while it is still to be paid; ``None`` for one paid or deleted, and for one
        no row holds past the schedule's end.
    """
    if now is None:
        return None
    if now.number in line.rows:
        return now.day if now.is_unpaid else None
    return now.day if line.still_has(now) else None


def _staying(line: DefinitionLine, row: LinePlace) -> ComingDate:
    """Return *row* as one whose day and paycheck the save leaves alone."""
    return ComingDate(
        place_in_line=row.number, due_now=row.day, due_after=row.day,
        paycheck=line.ctx.calendar().period_by_id(row.pay_period_id),
    )


def _once_saved(
    line: DefinitionLine, saved: ResolvedRecurrence, occurrence: Occurrence,
    stood: _Stood, *, is_typed: bool,
) -> ComingDate | None:
    """Return *occurrence* as the save leaves it, or ``None`` where nothing is left to pay.

    Args:
        line: The line as it stood.
        saved: What the save leaves.
        occurrence: One of its dates.
        stood: What it was before.
        is_typed: Whether the date typed is this one's.

    Returns:
        A row on its new date, or on its own where it keeps it; one no row holds yet, on
        its date.  ``None`` for a row paid or deleted, and for one no row holds that no
        save writes: its paycheck is over, or the definition's books hold it.
    """
    calendar, row = line.ctx.calendar(), stood.row
    paycheck = paycheck_of(occurrence.day, calendar, saved.placement)
    if row is not None:
        if not row.is_unpaid:
            return None
        if not takes_its_new_day(
            occurrence.day, line.today, by_hand=row.is_by_hand, is_typed=is_typed,
        ):
            return _staying(line, row)
    else:
        last_day = occurrence.day if paycheck is None else paycheck.end_date
        if last_day < line.today or not books_admit(saved, calendar, occurrence.day):
            return None
    return ComingDate(
        place_in_line=occurrence.place_in_line, due_now=stood.due_now,
        due_after=occurrence.day, paycheck=paycheck,
    )


__all__ = ["COMING_DATES_LISTED", "ComingDate", "ComingDates", "coming_dates"]
