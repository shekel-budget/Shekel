"""
Shekel Budget App -- The date a recurring definition is next due, shown and typed

An edit form's date box is "Next due" (**ruling#5860**): it opens on the first
occurrence of the schedule still to be paid, and a date typed there is the day an
occurrence is due.  :func:`next_due_of` answers what the box opens on.  :func:`settle_next_due`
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

**A change of how often it repeats is no re-dating** (**ruling#5684**): the old schedule's
bills stop and the new one's start after the days the latest paid or still-due one pays
for (:class:`~app.services.new_rhythm.NewRhythm`), or on the date typed.

**From then on the box is the new schedule's** (task#6405's Decision): the date, "repeating
on" and how often describe one schedule, so the box opens on that one's next bill and a date
typed goes to one of its bills alone.  With $50.00 still due Mar 13, 20 and 27 from every
week, "the 17th" typed on a monthly $200.00 moves the $200.00 and leaves the three.  A day
one of the three already has is still refused.

**A payment its loan dates is not asked here**: its form has no date to settle
(:mod:`app.services.loan_next_due`).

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
from app.services.new_rhythm import NewRhythm, is_a_new_rhythm
from app.services.recurrence import (
    FIRST_PLACE_IN_LINE,
    NEVER_ENDS,
    UNSET,
    EndBound,
    MonthReading,
    RecurrenceSubmission,
    end_bound_before_start_message,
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
_STARTS_AFTER_THE_END = (
    "This stops repeating on {end}, before the new schedule's first date, {day}. "
    "Choose a later end date."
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
        first: The schedule's first occurrence still to be paid, or ``None`` for a blank
            box.  The form posts its place, so an unchanged date is read as unchanged.
        reading: How its day is read by the repeat ("repeating on"): the 31st where the box
            shows Feb 28, the third Tuesday, or its own day of the month.
        older_ones_are_due: Whether bills from how it repeated before are still to be paid,
            which the box is not about and the list below it shows.
    """

    first: LinePlace | None = None
    reading: MonthReading = MonthReading()
    older_ones_are_due: bool = False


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
        starts_a_new_rhythm: Whether the save changes how often it repeats, so the old
            schedule's dates end at the submission's place and the new one's start there
            (:func:`~app.services.new_rhythm.end_the_old_line`).
        names_no_date: Whether the first of a new rhythm's dates is the app's own, the box
            left as it was.
    """

    submission: RecurrenceSubmission
    refusal: str | None = None
    notice: str | None = None
    could_take: tuple[LinePlace, ...] = ()
    gone_by: date | None = None
    starts_a_new_rhythm: bool = False
    names_no_date: bool = False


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
        places: The schedule's places (:meth:`DefinitionLine.of_this_rhythm`), far enough
            for *day* (:meth:`DefinitionLine.places_through`).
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
) -> NextDue:
    """Return what *template*'s "Next due" box opens on.

    Ask :func:`has_next_due` first: a blank box here says only that nothing more is due.

    Args:
        template: The definition being edited, owner-checked by the caller.
        ctx: The caller's read pass.
        today: The owner's day.

    Returns:
        The :class:`NextDue`.  **A loan's payoff is not asked about**: a second transfer
        into a loan shows its next date by its owner's own end.
    """
    line = DefinitionLine.of(template, ctx, today)
    if line is None:
        return NextDue()
    first = line.first_unpaid()
    return NextDue(
        first=first,
        reading=MonthReading() if first is None else line.reading_of(first),
        older_ones_are_due=line.older_ones_are_due(),
    )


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
    is_left_alone = submission.starts_on is UNSET or _shows(line, submission)
    spec = submission.applied_to(rule)
    if is_a_new_rhythm(line, spec):
        return _in_a_new_rhythm(submission, NewRhythm(
            line=line, spec=spec,
            definition=UnsavedDefinition(to_account_id=pays_into),
            phase_is_stated=not is_left_alone and submission.starts_on < line.today,
        ), is_left_alone=is_left_alone)
    if is_left_alone:
        return _dates_kept(rule, submission, line, pays_into)
    return _re_dated(rule, submission, line, pays_into)


def _in_a_new_rhythm(
    submission: RecurrenceSubmission, rhythm: NewRhythm, *, is_left_alone: bool,
) -> SettledNextDue:
    """Return the settled answer for a save that changes how often *rhythm*'s line repeats.

    **A date typed of today or later is the new schedule's first**; one gone by states its
    day alone, and one left as the box showed it states nothing, so the app proposes the
    first.  The owner may then have the new schedule start with a bill still to be paid
    instead, on its own day: rent still due Dec 15 can be the first of the new amounts.

    Args:
        submission: What the form stated, a cadence among it.
        rhythm: The line and the rhythm that takes it over.
        is_left_alone: Whether the date box was.

    Returns:
        The :class:`SettledNextDue`, its submission stating the new schedule's first date
        and the place it takes.
    """
    line = rhythm.line
    end = submission.end_bound_over(line.authored)
    is_typed_ahead = not is_left_alone and submission.starts_on >= line.today
    if is_typed_ahead:
        day, reading = rhythm.starting_on_the_date_stated()
        place = rhythm.taking(day)
        starts = {
            one.number: (day, reading) for one in _could_take(
                day, place, rhythm.open_through(day), end, rhythm.not_planned_yet(day),
            )
        }
    else:
        offered = rhythm.may_start_on()
        place = offered[-1]
        starts = {
            one.number: rhythm.starting_with(one)
            for one in (offered if is_left_alone else (place,))
        }

    def refusal_of(one: LinePlace) -> str | None:
        """Return why the new schedule cannot start at *one*, or ``None``."""
        day = starts[one.number][0]
        kept = tuple(
            place for place in line.places_through(day) if place.number <= one.number
        )
        stops_on = end.columns().end_date
        if not is_typed_ahead and stops_on is not None and stops_on < day:
            return _STARTS_AFTER_THE_END.format(end=_worded(stops_on), day=_worded(day))
        return _refusal_of(day, one, kept, end, rhythm.not_planned_yet(day))

    could_take = tuple(
        one for one in line.places_through(max(day for day, _ in starts.values()))
        if one.number in starts and refusal_of(one) is None
    )
    day, reading = starts[place.number]
    if submission.taken_by is not UNSET and submission.taken_by != place.number:
        place = next(
            (one for one in could_take if one.number == submission.taken_by), None,
        )
        if place is None:
            return SettledNextDue(
                submission, refusal=_PICK_CANNOT_TAKE_IT.format(day=_worded(day)),
            )
        day, reading = starts[place.number]
    return SettledNextDue(
        replace(
            submission, starts_on=day, reading=reading, starts_at_place=place.number,
            taken_by=place.number if is_left_alone or is_typed_ahead else UNSET,
        ),
        refusal=refusal_of(place),
        could_take=could_take if is_left_alone or is_typed_ahead else (),
        gone_by=(
            None if is_left_alone or is_typed_ahead else submission.starts_on
        ),
        starts_a_new_rhythm=True,
        names_no_date=is_left_alone,
    )


def _dates_kept(
    rule: RecurrenceRule, submission: RecurrenceSubmission, line: DefinitionLine,
    pays_into: int | None, *, notice: str | None = None,
) -> SettledNextDue:
    """Return the settled answer for a save that re-dates nothing, whatever end it states.

    **The end is kept as it was typed and moves no date** (step#5216's task#6411).  Rent paid
    for January and February and made $600.00 every paycheck from Mar 6 is stopped by "ends
    Feb 25": its dates still begin Mar 6, none of them is reached, and taking the end away
    gives them back.

    **A changed end is asked of the day each bill is due**: where one kept its old day and the
    end parts that day from the schedule's, or stops both, the start stated is the first date
    after it (:meth:`~app.services.line_places.DefinitionLine.dates_begin`, task#6585).  No date
    still to come moves.

    **An end typed before every bill the line has is refused**: the line's older ones are its
    rows, which nothing stored on the rule says.

    Args:
        rule: The stored rule.
        submission: What the form stated.
        line: The line as it stands.
        pays_into: See :func:`settle_next_due`.
        notice: What to tell the owner beside a save that goes ahead, or ``None``.

    Returns:
        The :class:`SettledNextDue`, its submission stating neither a start nor a reading but
        for the start above.  An end left as it was refuses nothing: a schedule that has ended
        can be renamed, whatever became of its bills since.
    """
    kept = replace(submission, starts_on=UNSET, reading=UNSET, taken_by=UNSET)
    end = submission.end_bound_over(line.authored)
    if end == line.authored:
        return SettledNextDue(kept, notice=notice)
    unended = line.ctx.resolved_for(
        replace(kept.applied_to(rule), end_bound=NEVER_ENDS),
        UnsavedDefinition(to_account_id=pays_into),
    )
    begins = line.dates_begin(
        occurrences(unended, line.ctx.calendar(), through=CALENDAR_DATE_MAX), end,
    )
    first = min([begins.day, *(
        place.day for number, place in line.rows.items()
        if number < begins.place_in_line and (place.is_held or place.is_unpaid)
    )])
    if end.end_date is not None and end.end_date < first:
        return SettledNextDue(
            kept, refusal=end_bound_before_start_message(end.end_date, first),
        )
    if begins.place_in_line != rule.starts_at_place:
        kept = replace(
            kept, starts_on=begins.day, reading=reading_on(unended, begins.day),
            starts_at_place=begins.place_in_line,
        )
    return SettledNextDue(kept, notice=notice)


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
    # The schedule's own, which alone a new date can go to.  The refusals read them all: an
    # older rhythm's bill keeps its day, so nothing else may be due on it.
    its_own = tuple(line.of_this_rhythm(places))
    if not is_ahead and first < its_own[0].day:
        first = _nearest_to_the_first_place(
            days_from(first), its_own[0], by_month=by_month,
        )
    place = _place_taking(first, its_own, by_month=by_month, is_ahead=is_ahead)
    end = submission.end_bound_over(line.authored)
    unplanned = _unplanned(line, first)
    could_take = _could_take(first, place, its_own, end, unplanned) if is_ahead else ()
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
        return _dates_kept(
            rule, submission, line, pays_into,
            notice=_NOTHING_LEFT_TO_MOVE.format(day=_worded(submission.starts_on)),
        )
    return SettledNextDue(
        replace(
            submission, starts_on=first, reading=reading_on(new, first),
            starts_at_place=place.number,
            taken_by=place.number if is_ahead else UNSET,
        ),
        refusal=_refusal_of(first, place, places, end, unplanned) if is_ahead else None,
        could_take=tuple(
            one for one in could_take
            if _refusal_of(first, one, places, end, unplanned) is None
        ),
        gone_by=None if is_ahead else submission.starts_on,
    )


def _unplanned(line: DefinitionLine, day: date) -> tuple[LinePlace, ...]:
    """Return the unpaid places that only the stored dates hold, so new dates must keep them.

    Args:
        line: The definition's line.
        day: The settled date.

    Returns:
        Those with no row, in order: one past the saved paychecks, which dates starting
        after it would never plan.  An archived definition's have theirs, deleted until it
        is brought back.  **One past the stored end is not among them** (step#5216's
        task#6411): its owner has stopped it, so a bill ended Feb 28 can be next due May 25.
    """
    return tuple(
        place for place in line.places_through(day)
        if place.is_unpaid and place.number not in line.rows and line.still_has(place)
    )


def _could_take(
    day: date, chosen: LinePlace, places: tuple[LinePlace, ...], end: EndBound,
    unplanned: tuple[LinePlace, ...],
) -> tuple[LinePlace, ...]:
    """Return the places that could be the one due *day*, today or later.

    Args:
        day: The settled date.
        chosen: The one that takes it by itself (:func:`_place_taking`).
        places: The schedule's places, as :func:`_place_taking` reads them.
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
    """Return the new schedule's date for its first place, for a date typed before it.

    A past date states the day alone, and no bill of it was owed before its first: with
    the first on Feb 3, Jan 18 typed on Jan 25 is the 18th, so the first is due Feb 18.

    Args:
        days: The new schedule's dates from the one typed.
        first_place: The schedule's first place.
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
        places: The line's places, an older rhythm's among them.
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
