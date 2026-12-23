"""
Shekel Budget App -- What is due next once an edit is saved, worked out before it is

A recurring definition's edit page lists the occurrences still to be paid with the dates a
save would leave them, and offers the ones that could take the date typed in "Next due"
(**ruling#5860**).  :func:`coming_dates` is that list.

**It cannot list what the save would not do**, because each half is the save's own answer:

* which occurrence takes the date typed, why one is refused, and which the owner may pick
  are :func:`~app.services.next_due.settle_on_line`'s, and a loan's own payment takes the
  dates :func:`~app.services.loan_payment_line.contract_start_in_line` writes for it;
* the dates the schedule then gives, and where they stop, are
  :func:`~app.services.recurring_definition.resolved_submission`'s;
* whether an unpaid one moves to its new date or keeps its own is
  :func:`~app.services._line_dates.takes_its_new_day`, which the maintain pass asks of each
  row.

Services-boundary discipline (``CLAUDE.md`` Architecture): the definition's line, a
submission and the accounts the form names in, plain values out; no Flask symbol, no write.
"""

from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import date

from app.services import loan_loaders
from app.services._line_dates import takes_its_new_day
from app.services.line_places import DefinitionLine, LinePlace
from app.services.loan_payment_line import contract_start_in_line
from app.services.loan_recurrence_sync import loan_cadence_spec
from app.services.next_due import SettledNextDue, settle_on_line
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
        place_in_line: Its place in the schedule's line, which a pick posts.
        due_now: The day it is due as things stand, or ``None`` for one the schedule does
            not name yet.
        due_after: The day it is due once saved.
        paycheck: The one it comes out of once saved, or ``None`` past the saved paychecks.
        takes_the_date: Whether it is the one due on the date typed.
        could_take_the_date: Whether the owner may have it be that one.
    """

    place_in_line: int
    due_now: date | None
    due_after: date
    paycheck: DerivedPeriod | None
    takes_the_date: bool = False
    could_take_the_date: bool = False


@dataclass(frozen=True)
class ComingDates:
    """What an edit page shows is due next.

    Attributes:
        dates: The occurrences still to be paid, in the schedule's order.  Empty where the
            save is refused, and where nothing more is due.
        refusal: Why the save would be refused, in the words it would use, or ``None``.
        notice: What the save would say beside going ahead, or ``None``.
        gone_by: The date typed where it has passed, which states the day alone, or
            ``None``.
        asks_what_starts_it: Whether the save changes how often it repeats and names no
            date, so the one marked is the one the new schedule starts with.
    """

    dates: tuple[ComingDate, ...] = ()
    refusal: str | None = None
    notice: str | None = None
    gone_by: date | None = None
    asks_what_starts_it: bool = False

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
        settled = SettledNextDue(submission)
    else:
        settled = settle_on_line(line, submission, pays_into=definition.to_account_id)
        if settled.refusal is not None and submission.taken_by is not UNSET:
            settled = settle_on_line(
                line, replace(submission, taken_by=UNSET),
                pays_into=definition.to_account_id,
            )
    if settled.refusal is not None:
        return ComingDates(refusal=settled.refusal)
    typed_place = settled.submission.typed_place
    could_take = frozenset(place.number for place in settled.could_take)
    listed: list[ComingDate] = []
    for coming in _in_order(
        line, _as_saved(line, settled.submission, definition, dated_by_its_loan),
        settled,
    ):
        listed.append(replace(
            coming,
            takes_the_date=coming.place_in_line == typed_place,
            could_take_the_date=coming.place_in_line in could_take,
        ))
        if len(listed) >= COMING_DATES_LISTED and (
            typed_place is None
            or coming.place_in_line >= typed_place + _LISTED_AFTER_THE_TYPED_ONE
        ):
            break
    return ComingDates(
        dates=tuple(listed), notice=settled.notice, gone_by=settled.gone_by,
        asks_what_starts_it=settled.names_no_date,
    )


def _as_saved(
    line: DefinitionLine, submission: RecurrenceSubmission,
    definition: UnsavedDefinition, dated_by_its_loan: bool,
) -> ResolvedRecurrence:
    """Return what the schedule means once *submission*, its date settled, is saved.

    Args:
        line: See :func:`coming_dates`.
        submission: The settled submission.
        definition: See :func:`coming_dates`.
        dated_by_its_loan: See :func:`coming_dates`.

    Returns:
        The recurrence, its stop and its books the ones the form's accounts give it.
    """
    template, ctx = line.template, line.ctx
    spec = submission.applied_to(template.recurrence_rule)
    if dated_by_its_loan:
        contract = loan_cadence_spec(
            spec, loan_loaders.load_loan_params(definition.to_account_id),
        )
        spec = contract_start_in_line(line, contract, definition) or spec
    return resolved_submission(
        spec, definition, ctx,
        rows_an_edit_adds(
            template, ctx,
            submission.rows_come_on(template.recurrence_rule, line.today),
            submission.typed_place,
        ),
    )


def _in_order(
    line: DefinitionLine, saved: ResolvedRecurrence, settled: SettledNextDue,
) -> Iterator[ComingDate]:
    """Yield the occurrences still to be paid once *saved* is the schedule, in order.

    Args:
        line: The line as it stood.
        saved: What the save leaves (:func:`_as_saved`).
        settled: What the date typed came to.

    Yields:
        The unpaid rows from before the saved dates start, each on its own day while the
        schedule's end keeps it (:meth:`~app.services._line_dates.LineDates
        .leaves_on_its_own_day`); then each date of the schedule, less the paid and
        deleted ones.
    """
    typed_place = settled.submission.typed_place
    # The rows a change of rhythm takes out of the line answer their dates from then on
    # (:func:`~app.services.new_rhythm.end_the_old_line`); every other answers its place.
    left_on = {
        row.day: row for number, row in line.rows.items()
        if number >= saved.starts_at_place
    } if settled.starts_a_new_rhythm else None
    stood = line.places()
    now = next(stood, None)
    while now is not None and now.number < saved.starts_at_place:
        if now.number in line.rows and now.is_unpaid and saved.closing.admits(
            place_in_line=now.number, occurrence=now.day,
        ):
            yield _staying(line, now)
        now = next(stood, None)
    for occurrence in occurrences(saved, line.ctx.calendar(), through=CALENDAR_DATE_MAX):
        while now is not None and now.number < occurrence.place_in_line:
            now = next(stood, None)
        same = now if now is not None and now.number == occurrence.place_in_line else None
        row = (
            line.rows.get(occurrence.place_in_line) if left_on is None
            else left_on.get(occurrence.day)
        )
        coming = _once_saved(
            line, saved, occurrence, _Stood(_due_now(line, same), row),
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
    admitted = line.authored.admits(place_in_line=now.number, occurrence=now.day)
    return now.day if admitted else None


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
