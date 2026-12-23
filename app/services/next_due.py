"""
Shekel Budget App -- The date a recurring definition is next due, shown and typed

An edit form's date box is "Next due" (**ruling#5860**): it opens on the first
occurrence still to be paid, and a date typed there is the day an occurrence is
due.  :func:`next_due_of` answers what the box opens on.  :func:`settle_next_due`
turns the date typed into the two facts the rule stores, the date and the place in
the schedule's line that takes it (``starts_on`` and ``starts_at_place``,
**ruling#5682**, **ruling#5685**), so the maintain pass re-dates the bills there are
and never adds or ends one.

**Which place takes a typed date.**  The one whose own date is nearest; for a monthly
repeat, the one fewest months away, so a bill in the typed month always wins.

* **A date of today or later** is the day something will be due.  When the place it
  names is paid or deleted, the next unpaid one after it takes the date: rent paid on
  Dec 1 with Dec 28 typed on Dec 22 is January's rent, due early.
* **A date already past** states the day alone.  The place it names takes it whatever
  its state, and the pass leaves an unpaid row where its place's new date has passed
  (**ruling#5204**, :meth:`~app.services._line_dates.LineDates.moves`).

**The owner can pick another** for a date of today or later: any unpaid one the date does
not put out of order (:func:`_could_take`).  The page offers those the save would go ahead
with, the app's own choice always among them.

**Settled before anything else reads the submission**, by the one function both edit
doors call: the day added rows come onto a card, the refusals and the rule written all
read the answer, never the date as it was typed.

Services-boundary discipline (``CLAUDE.md`` Architecture): a definition, a submission and
the caller's read pass in, plain values out; no Flask symbol, no write, and today is
handed in.
"""

from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import date

from app.enums import RecurrenceUnitEnum
from app.models.recurrence_rule import RecurrenceRule
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.services.line_places import (
    DefinitionLine,
    LinePlace,
    apart,
    reading_on,
)
from app.services.balance_at import BalanceContext
from app.services.recurrence import (
    FIRST_PLACE_IN_LINE,
    NEVER_ENDS,
    UNSET,
    EndBound,
    MonthReading,
    RecurrenceSubmission,
    ResolvedRecurrence,
    has_day_of_month_coordinate,
    occurrences,
    stored_cadence,
)
from app.services.recurring_definition import UnsavedDefinition, resolved_rule_of
from app.utils.dates import CALENDAR_DATE_MAX

_A_DATE_ALREADY_TAKEN = (
    "There is already one of these on {day}, so the next one can't be due that day "
    "too. Choose another date."
)
_DUE_AFTER_THE_END = (
    "This stops repeating on {end}, before the next due date you chose, {day}. "
    "Choose an earlier due date or a later end date."
)
_DUE_AFTER_THE_LAST = (
    "This repeats {count} times, and none are left to be due on {day}. "
    "Raise the number of times, or leave the date as it was."
)
_SKIPS_UNPLANNED_ONES = (
    "{day} is too far ahead: {earlier} comes before it and isn't in your plan yet, so it "
    "would be lost. Choose an earlier date."
)
_PICK_CANNOT_TAKE_IT = (
    "The one you picked can't be the one due {day}: it has been paid or deleted since, or "
    "an earlier one is due after that day. Check the dates and save again."
)
_NOTHING_LEFT_TO_MOVE = (
    "The next due date was not changed: {day} has already passed, and nothing is "
    "due after it."
)


@dataclass(frozen=True)
class NextDue:
    """What the "Next due" box opens on.

    Attributes:
        place_in_line: The place of the first occurrence still to be paid, which the
            form posts so an unchanged date is read as unchanged.
        day: The day it is due.
        reading: How that day is read by the repeat ("repeating on"): the 31st where
            the box shows Feb 28, the third Tuesday, or its own day of the month.
    """

    place_in_line: int
    day: date
    reading: MonthReading


@dataclass(frozen=True)
class SettledNextDue:
    """What a save's typed date came to.

    Attributes:
        submission: The submission everything after this reads: its start and the place
            that takes it both stated, or neither, which leaves the stored dates alone.
        refusal: Why the save is refused, in the words its owner reads, or ``None``.
        notice: What to tell the owner beside a save that goes ahead, or ``None``.
        could_take: The places the owner may have take a typed date of today or later, in
            order: each one the save would go ahead with.  Empty where none was typed.
        gone_by: The date typed where it has passed, which states the day alone, or
            ``None``.
    """

    submission: RecurrenceSubmission
    refusal: str | None = None
    notice: str | None = None
    could_take: tuple[LinePlace, ...] = ()
    gone_by: date | None = None


def _shows(line: DefinitionLine, submission: RecurrenceSubmission) -> bool:
    """Whether *submission* leaves the box as it was rendered.

    Asked of the place the box OPENED on: one paid in another tab since then would
    make the unchanged date another bill's.

    Args:
        line: The line as it stands.
        submission: What the form stated, a cadence and a start among it.  Where it
            names no place, the first one still to be paid is read.

    Returns:
        ``True`` when the date is that place's own and it is read as it was rendered.
        A cadence with no day of a month hides the "repeating on" control, so its
        reading is not asked about; beside one that has a day, a reading not posted
        is the date's own day of the month.
    """
    if submission.opened_on is UNSET:
        place = line.first_unpaid()
    else:
        place = next(
            (
                place for place in line.places_through(submission.starts_on)
                if place.number == submission.opened_on
            ),
            None,
        )
    if place is None or place.day != submission.starts_on:
        return False
    if not has_day_of_month_coordinate(submission.named_cadence.unit):
        return True
    stated = MonthReading() if submission.reading is UNSET else submission.reading
    return stated == line.reading_of(place)


def _place_taking(
    day: date, places: tuple[LinePlace, ...], *, by_month: bool, is_ahead: bool,
) -> LinePlace:
    """Return the place a typed date belongs to (the module docstring states the rule).

    Args:
        day: The first date the new schedule gives from the one typed.
        places: The line's places, far enough for *day* (:meth:`DefinitionLine.places_through`).
        by_month: See :func:`apart`.
        is_ahead: Whether *day* is today or later.

    Returns:
        The nearest place, an unpaid one ahead of a paid or deleted one as near, then the
        nearer day, then the earlier; and, for a day ahead that a paid or deleted place
        is nearest, the next unpaid one after it.
    """
    def nearness(place: LinePlace) -> tuple[int, bool, int, int]:
        months_or_days, days = apart(day, place.day, by_month=by_month)
        return months_or_days, is_ahead and not place.is_unpaid, days, place.number

    nearest = min(places, key=nearness)
    if not is_ahead or nearest.is_unpaid:
        return nearest
    return next(
        (
            place for place in places
            if place.number > nearest.number and place.is_unpaid
        ),
        nearest,
    )


def next_due_of(
    template: TransactionTemplate | TransferTemplate, ctx: BalanceContext, today: date,
) -> NextDue | None:
    """Return what *template*'s "Next due" box opens on, or ``None`` for a blank box.

    Ask :func:`has_next_due` first: ``None`` here says only that nothing more is due.

    Args:
        template: The definition being edited, owner-checked by the caller.
        ctx: The caller's read pass.
        today: The owner's day.

    Returns:
        The :class:`NextDue`, or ``None``.  **A loan's payoff is not asked about**: a
        second transfer into a loan shows its next date by its owner's own end.
    """
    line = DefinitionLine.of(template, ctx, today)
    place = None if line is None else line.first_unpaid()
    if place is None:
        return None
    return NextDue(place.number, place.day, line.reading_of(place))


def has_next_due(
    template: TransactionTemplate | TransferTemplate, ctx: BalanceContext,
) -> bool:
    """Whether *template*'s edit form asks for its next due date at all.

    Args:
        template: The definition being edited, owner-checked by the caller.
        ctx: The caller's read pass.

    Returns:
        ``False`` where the form keeps "Starts on": a definition that does not repeat
        yet, and one whose dates cannot be worked out (:meth:`DefinitionLine.of`).
    """
    rule = template.recurrence_rule
    return (
        rule is not None
        and stored_cadence(rule) is not None
        and resolved_rule_of(template, ctx) is not None
    )


def settle_next_due(
    template: TransactionTemplate | TransferTemplate,
    submission: RecurrenceSubmission, *,
    pays_into: int | None,
    ctx: BalanceContext,
    today: date,
) -> SettledNextDue:
    """Return what the date typed in *submission* does to *template*'s line.

    Args:
        template: The definition being edited, owner-checked by the caller, before any
            write.
        submission: What the form stated about the recurrence.
        pays_into: The account the save leaves a transfer paying into, ``None`` for a
            bill or a paycheck: a repeat on each statement's due date takes its dates
            from that card's terms.  Owner-checked by the caller.
        ctx: The caller's read pass.
        today: The owner's day.

    Returns:
        The :class:`SettledNextDue`: *submission* itself where the form states no cadence
        or *template* has no line (:meth:`DefinitionLine.of`).
    """
    line = DefinitionLine.of(template, ctx, today)
    if line is None or submission.named_cadence is None:
        return SettledNextDue(submission)
    return settle_on_line(line, submission, pays_into=pays_into)


def settle_on_line(
    line: DefinitionLine, submission: RecurrenceSubmission, *, pays_into: int | None,
) -> SettledNextDue:
    """:func:`settle_next_due` for a caller that has read the line already.

    Args:
        line: The definition's line as it stands.
        submission: What the form stated, a cadence among it.
        pays_into: See :func:`settle_next_due`.

    Returns:
        The :class:`SettledNextDue`.
    """
    rule = line.template.recurrence_rule
    if submission.starts_on is UNSET or _shows(line, submission):
        return SettledNextDue(_with_the_dates_kept(rule, submission, line))
    return _re_dated(rule, submission, line, pays_into)


def _with_the_dates_kept(
    rule: RecurrenceRule, submission: RecurrenceSubmission, line: DefinitionLine,
) -> RecurrenceSubmission:
    """Return *submission* re-dating nothing, whatever end it states.

    **An end set before the current dates begin** is the one case that states a start.
    After Mar 20 is typed with Jan 1 and Feb 1 unpaid, the rule's dates begin on Mar 20;
    "stop on Jan 31" then ends the line at January, and a rule whose end precedes its
    start is one the database refuses.  So the dates begin again at the last bill the end
    keeps, on the day it already has.

    Args:
        rule: The stored rule.
        submission: What the form stated.
        line: The line as it stands.

    Returns:
        The submission with neither its start nor its reading stated, or with that last
        bill's.
    """
    kept = replace(submission, starts_on=UNSET, reading=UNSET, taken_by=UNSET)
    end = submission.end_bound_over(line.authored).columns().end_date
    if end is None or end >= rule.starts_on:
        return kept
    before_it = [
        place for number, place in line.rows.items()
        if number < rule.starts_at_place and place.is_held and place.day <= end
    ]
    if not before_it:
        return kept
    last = max(before_it, key=lambda place: place.number)
    return replace(kept, starts_on=last.day, starts_at_place=last.number)


def _re_dated(
    rule: RecurrenceRule, submission: RecurrenceSubmission, line: DefinitionLine,
    pays_into: int | None,
) -> SettledNextDue:
    """Return the settled answer for a date the owner changed.

    Args:
        rule: The stored rule.
        submission: What the form stated, its start among it.
        line: The line as it stands.
        pays_into: See :func:`settle_next_due`.

    Returns:
        The :class:`SettledNextDue`: the date and its place, a refusal, or the stored
        dates kept with a notice.
    """
    new = line.ctx.resolved_for(
        replace(
            submission.applied_to(rule),
            starts_at_place=FIRST_PLACE_IN_LINE, end_bound=NEVER_ENDS,
        ),
        UnsavedDefinition(to_account_id=pays_into),
    )
    by_month = new.unit is RecurrenceUnitEnum.MONTH and new.interval_n == 1

    def days_from(day: date) -> Iterator[date]:
        """Yield the new schedule's dates from *day* on."""
        return (
            occurrence.day for occurrence in occurrences(
                new, line.ctx.calendar(), through=CALENDAR_DATE_MAX,
            ) if occurrence.day >= day
        )

    first = next(days_from(new.starts_on), submission.starts_on)
    is_ahead = first >= line.today
    places = line.places_through(first)
    if not is_ahead and first < places[0].day:
        first = _nearest_to_the_first_place(
            days_from(first), places[0], by_month=by_month,
        )
    place = _place_taking(first, places, by_month=by_month, is_ahead=is_ahead)
    end = submission.end_bound_over(line.authored)
    unplanned = _unplanned(line, places, new)
    could_take = _could_take(first, place, places, end, unplanned) if is_ahead else ()
    if is_ahead and submission.taken_by is not UNSET:
        place = next(
            (one for one in could_take if one.number == submission.taken_by), None,
        )
        if place is None:
            return SettledNextDue(
                submission, refusal=_PICK_CANNOT_TAKE_IT.format(day=_worded(first)),
            )

    if not is_ahead and not _anything_is_due(
        days_from(first), place.number, end, line.today,
    ):
        return SettledNextDue(
            _with_the_dates_kept(rule, submission, line),
            notice=_NOTHING_LEFT_TO_MOVE.format(day=_worded(submission.starts_on)),
        )
    refusal = _refusal_of(first, place, places, end, unplanned) if is_ahead else None
    return SettledNextDue(
        replace(
            submission, starts_on=first, reading=reading_on(new, first),
            starts_at_place=place.number,
            taken_by=place.number if is_ahead else UNSET,
        ),
        refusal=refusal,
        could_take=tuple(
            one for one in could_take
            if _refusal_of(first, one, places, end, unplanned) is None
        ),
        gone_by=None if is_ahead else submission.starts_on,
    )


def _unplanned(
    line: DefinitionLine, places: tuple[LinePlace, ...], new: ResolvedRecurrence,
) -> tuple[LinePlace, ...]:
    """Return the unpaid places that only the stored dates hold, so new dates must keep them.

    Args:
        line: The definition's line.
        places: Its places.
        new: The repeat the save leaves.

    Returns:
        Those with no row, in order: one past the saved paychecks, which dates starting
        after it would never plan.  An archived definition's have theirs, deleted until it
        is brought back.  **None for a change of how often it repeats**, which ends the old
        dates (**ruling#5684**).
    """
    stored = line.resolved
    if (new.unit, new.interval_n) != (stored.unit, stored.interval_n):
        return ()
    return tuple(
        place for place in places
        if place.is_unpaid and place.number not in line.rows
    )


def _could_take(
    day: date, chosen: LinePlace, places: tuple[LinePlace, ...], end: EndBound,
    unplanned: tuple[LinePlace, ...],
) -> tuple[LinePlace, ...]:
    """Return the places that could be the one due *day*, today or later.

    Args:
        day: The settled date.
        chosen: The one that takes it by itself (:func:`_place_taking`).
        places: The line's places.
        end: The end the save leaves.
        unplanned: See :func:`_unplanned`.

    Returns:
        The unpaid ones in order, up to and including the first due on or after *day*: a
        later one would be due before the one ahead of it.  **None past the first
        *unplanned* one**, which dates starting after it would lose (:func:`_refusal_of`).
        *chosen* is among them wherever it sits: a bill its owner moved by hand can be out
        of order already, and the date is due whichever bill takes it.
    """
    found: list[LinePlace] = []
    for place in places:
        if not place.is_unpaid or not (
            place.is_held or end.admits(place_in_line=place.number, occurrence=place.day)
        ):
            continue
        found.append(place)
        if place.day >= day or place in unplanned:
            break
    if chosen not in found:
        found.append(chosen)
    return tuple(sorted(found, key=lambda place: place.number))


def _nearest_to_the_first_place(
    days: Iterator[date], first_place: LinePlace, *, by_month: bool,
) -> date:
    """Return the new schedule's date for a line's first place, for a date typed before it.

    A past date states the day alone, and no bill was owed before the line's first: with
    the first on Feb 3, Jan 18 typed on Jan 25 is the 18th, so the first is due Feb 18.

    Args:
        days: The new schedule's dates from the one typed.
        first_place: The line's first place.
        by_month: See :func:`apart`.

    Returns:
        The date nearest *first_place*'s, the earlier of two as near.
    """
    nearest = next(days)
    for day in days:
        if apart(day, first_place.day, by_month=by_month) >= apart(
            nearest, first_place.day, by_month=by_month,
        ):
            return nearest
        nearest = day
    return nearest


def _anything_is_due(
    days: Iterator[date], number: int, end: EndBound, today: date,
) -> bool:
    """Whether the new dates name anything due today or later that *end* admits.

    Args:
        days: The new schedule's dates from the settled one.
        number: The place the first of them takes.
        end: The end the save leaves.
        today: The owner's day.

    Returns:
        ``False`` when every date left has passed or falls past the end.
    """
    for place_in_line, day in enumerate(days, start=number):
        if not end.admits(place_in_line=place_in_line, occurrence=day):
            return False
        if day >= today:
            return True
    return False


def _refusal_of(
    day: date, taking: LinePlace, places: tuple[LinePlace, ...], end: EndBound,
    unplanned: tuple[LinePlace, ...],
) -> str | None:
    """Return why *day*, today or later, cannot be when *taking* is due, or ``None``.

    Args:
        day: The settled date.
        taking: The place that takes it.
        places: The line's places.
        end: The end the save leaves.
        unplanned: See :func:`_unplanned`.

    Returns:
        The sentence its owner reads.  Two live rows of one definition on one day would
        count the money twice for what is likelier a slip than a second bill, a date past
        the end is one the schedule never reaches, and an *unplanned* bill ahead of
        *taking* would be planned by nothing once the dates start at *taking*.
    """
    if any(
        place.day == day and place.is_held and _keeps_its_day(place, taking)
        for place in places
    ):
        return _A_DATE_ALREADY_TAKEN.format(day=_worded(day))
    if end.admits(place_in_line=taking.number, occurrence=day):
        lost = next(
            (place for place in unplanned if place.number < taking.number), None,
        )
        return None if lost is None else _SKIPS_UNPLANNED_ONES.format(
            day=_worded(day), earlier=_worded(lost.day),
        )
    columns = end.columns()
    if columns.end_date is not None:
        return _DUE_AFTER_THE_END.format(
            end=_worded(columns.end_date), day=_worded(day),
        )
    return _DUE_AFTER_THE_LAST.format(count=columns.max_occurrences, day=_worded(day))


def _keeps_its_day(place: LinePlace, taking: LinePlace) -> bool:
    """Whether *place* is still due the day it is once *taking* takes a date ahead.

    Args:
        place: A place of the line.
        taking: The one that takes the date typed.

    Returns:
        ``True`` for one before *taking*, one paid or deleted, and one its owner put where
        it is.  Every other follows *taking*: with January and February unpaid and Feb 1
        typed for January's, February's is due Mar 1, so Feb 1 is free.
    """
    if place.number == taking.number:
        return False
    return place.number < taking.number or not place.is_unpaid or place.is_by_hand


def _worded(day: date) -> str:
    """Return *day* as the app's sentences write a date (``Jan 5, 2027``)."""
    return f"{day:%b %-d, %Y}"


__all__ = [
    "NextDue",
    "SettledNextDue",
    "has_next_due",
    "next_due_of",
    "settle_next_due",
    "settle_on_line",
]
