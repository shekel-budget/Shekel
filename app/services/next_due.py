"""
Shekel Budget App -- The date a recurring definition is next due, shown and typed

An edit form's date box is "Next due" (**ruling#5860**): it opens on the first
occurrence of the schedule still to be paid, and a date typed there is the day an
occurrence is due.  :func:`next_due_of` answers what the box opens on.  :func:`settle_next_due`
turns the date typed into the two facts the rule stores, the date and the place in
the schedule's line that takes it (``starts_on`` and ``starts_at_place``,
**ruling#5682**, **ruling#5685**), so the maintain pass re-dates the bills there are
and never adds or ends one.

**A date of today or later is the day something will be due** (:func:`_re_dated`).  The place
whose own date is nearest takes it; for a monthly repeat, the one fewest months away, so a
bill in the typed month always wins.  When that place is paid or deleted, the next unpaid one
after it takes the date: rent paid on Dec 1 with Dec 28 typed on Dec 22 is January's rent, due
early.  On paydays the paycheck it falls in pays it on that day (**ruling#6630**), or the next
payday takes it (:func:`~app.services.paycheck_day.day_first_due`).

**A date already past states the day alone** (:func:`_on_another_day`, task#6413), so no place
takes it: each bill still to be paid keeps its month and changes its day.  With $50.00 put off
to Apr 1, "Mar 10" typed on Mar 15 is Apr 10, May 10.  The pass leaves an unpaid row where its
place's new date has passed (**ruling#5204**,
:meth:`~app.services._line_dates.LineDates.moves`).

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
from itertools import islice, takewhile

from app.enums import RecurrenceUnitEnum
from app.models.recurrence_rule import RecurrenceRule
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.services.line_places import (
    DefinitionLine,
    LinePlace,
    apart,
    day_nearest,
    reading_on,
)
from app.services.balance_at import BalanceContext
from app.services.new_rhythm import NewRhythm, is_a_new_rhythm
from app.services.off_schedule import places_kept_unasked
from app.services.paycheck_day import day_first_due
from app.services.recurrence import (
    FIRST_PLACE_IN_LINE,
    NEVER_ENDS,
    UNSET,
    EndBound,
    MonthReading,
    Occurrence,
    RecurrenceSubmission,
    ResolvedRecurrence,
    end_bound_before_start_message,
    follows_card_due_dates,
    has_day_of_month_coordinate,
    occurrences,
    place as paycheck_funding,
    stored_cadence,
)
from app.services.recurring_definition import UnsavedDefinition, resolved_rule_of
from app.utils.dates import CALENDAR_DATE_MAX

_A_DATE_ALREADY_TAKEN = (
    "There is already one of these on {day}, so the next one can't be due that day "
    "too. Choose another date."
)
_DUE_AFTER_THE_END = (
    "This stops repeating on {end}, before its next due date, {day}. "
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
_MOVED_BY_HAND = (
    "The one due {due} was moved by hand, and {day} isn't in your plan yet, so it can't "
    "move there. Choose an earlier date."
)
_PICK_CANNOT_TAKE_IT = (
    "The one you picked can't be the one due {day}: it has been paid, deleted or changed "
    "since, its paycheck has ended, or an earlier one is due after that day. Check the dates "
    "and save again."
)
#: Said on an edit page alone: only something set up already can be archived.
_TO_STOP_IT_NOW = "To stop it now, archive it."
_NOTHING_LEFT_TO_MOVE = (
    "The next due date was not changed: {day} has already passed, and nothing is "
    "due after it."
)
_LOSES_ONE_NOT_PLANNED = (
    "{day} has already passed, and the one due {due} isn't in your plan yet, so it would "
    "be lost. Choose a date of today or later."
)
_NO_DAY_TO_SET = (
    "The next due date was not changed: {day} has already passed, and this is due on "
    "{dates}. Choose a date of today or later to move it."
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
        moved_ones_are_due: The same of bills on a card that their owner moved to a date of
            their own (:meth:`~app.services.line_places.DefinitionLine.first_unpaid`).
    """

    first: LinePlace | None = None
    reading: MonthReading = MonthReading()
    older_ones_are_due: bool = False
    moved_ones_are_due: bool = False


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
        gone_by: The date typed where it has passed, or ``None``.  It states the day alone,
            but with a change of how often it repeats, whose dates are counted from it.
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

    @property
    def marks(self) -> int | None:
        """The place the edit page's list marks: the one that takes the date typed.

        Where the date is the app's own, the one the new rhythm starts with, though a bill
        its owner gave a date of its own keeps that date and takes no other.
        """
        if self.names_no_date:
            return self.submission.starts_at_place
        return self.submission.typed_place


def _shown(line: DefinitionLine, submission: RecurrenceSubmission) -> LinePlace | None:
    """Return the place the box still shows, where *submission* leaves it as it was rendered.

    Asked of the place the box OPENED on: one paid in another tab since then would
    make the unchanged date another bill's.

    Args:
        line: The line as it stands.
        submission: What the form stated, a cadence and a start among it.  Where it
            names no place, the first one still to be paid is read.

    Returns:
        The place, when the date is its own and it is read as it was rendered; ``None``
        where the owner typed another.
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
        return None
    if not has_day_of_month_coordinate(submission.named_cadence.unit):
        return place
    stated = MonthReading() if submission.reading is UNSET else submission.reading
    return place if stated == line.reading_of(place) else None


def _on_the_schedules_day(
    line: DefinitionLine, submission: RecurrenceSubmission, shown: LinePlace,
) -> RecurrenceSubmission:
    """Return *submission* on the day the schedule has, its box left showing *shown*.

    A bill kept on its old day (**ruling#5204**) is what the box opens on, and that day is no
    longer the schedule's (task#6754): $100.00 due Feb 25 and moved to the 10th, made every 2
    months, is due Mar 10 and May 10.

    Args:
        line: The line as it stands.
        submission: What the form stated, a cadence among it.
        shown: The place the box shows.

    Returns:
        *submission* itself where *shown* is on the schedule's own day; else with the date of
        the first one after it that is, and how the schedule reads that date.  Never the date
        *shown* would have had, which no bill has: every 2 months, next due Apr 10, made
        weekly is due on Fridays as Apr 10 is, whichever weekday Feb 10 was.
    """
    if shown.is_on_schedule:
        return submission
    day = next(
        place.day for place in line.places()
        if place.number > shown.number and place.is_on_schedule
    )
    return replace(
        submission, starts_on=day,
        reading=(
            reading_on(line.resolved, day)
            if has_day_of_month_coordinate(submission.named_cadence.unit)
            else submission.reading
        ),
    )


def _place_taking(
    line: DefinitionLine, day: date, places: tuple[LinePlace, ...], *, by_month: bool,
) -> LinePlace:
    """Return the place a date of today or later belongs to (the module docstring's rule).

    Args:
        line: The line, on whose paydays a bill is as near as its paycheck is
            (:meth:`~app.services.line_places.DefinitionLine.comes_at`).
        day: The first date the new schedule gives from the one typed.
        places: The schedule's places (:meth:`DefinitionLine.of_this_rhythm`), far enough
            for *day* (:meth:`DefinitionLine.places_through`).
        by_month: See :func:`apart`.

    Returns:
        The nearest place, an unpaid one ahead of a paid or deleted one as near, then the
        nearer day, then the earlier; and, where a paid or deleted place is nearest, the
        next unpaid one after it.
    """
    def nearness(place: LinePlace) -> tuple[int, bool, int, int]:
        months_or_days, days = apart(
            line.comes_at(day), line.comes_at(place.day), by_month=by_month,
        )
        return months_or_days, not place.is_unpaid, days, place.number

    nearest = min(places, key=nearness)
    if nearest.is_unpaid:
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
        moved_ones_are_due=line.moved_ones_are_due(),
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
    definition: UnsavedDefinition,
    ctx: BalanceContext,
    today: date,
) -> SettledNextDue:
    """Return what the date typed in *submission* does to *template*'s line.

    Args:
        template: The definition being edited, owner-checked by the caller, before any
            write.
        submission: What the form stated about the recurrence.
        definition: What the save leaves the definition as.  Two facts of it are read: the
            account a transfer pays into, whose terms a repeat on each statement's due date
            takes its dates from, owner-checked by the caller; and in which paychecks it is
            an envelope, which is due on a payday whatever day of the paycheck is typed.
        ctx: The caller's read pass.
        today: The owner's day.

    Returns:
        The :class:`SettledNextDue`: *submission* itself where the form states no cadence
        or *template* has no line (:meth:`DefinitionLine.of`).  A definition given its first
        repeat has none, and the date typed in "Starts on" is its first one's.
    """
    line = DefinitionLine.of(template, ctx, today)
    if line is None or submission.named_cadence is None:
        starts_a_line = not template.recurs and (
            submission.named_cadence is not None and submission.starts_on is not UNSET
        )
        return SettledNextDue(
            replace(submission, taken_by=FIRST_PLACE_IN_LINE) if starts_a_line
            else submission
        )
    return settle_on_line(line, submission, definition)


def settle_on_line(
    line: DefinitionLine, submission: RecurrenceSubmission, definition: UnsavedDefinition,
) -> SettledNextDue:
    """:func:`settle_next_due` for a caller that has read the line already.

    Args:
        line: The definition's line as it stands.
        submission: What the form stated, a cadence among it.
        definition: See :func:`settle_next_due`.

    Returns:
        The :class:`SettledNextDue`.
    """
    rule = line.template.recurrence_rule
    shown = None if submission.starts_on is UNSET else _shown(line, submission)
    is_left_alone = submission.starts_on is UNSET or shown is not None
    spec = (
        submission if shown is None else _on_the_schedules_day(line, submission, shown)
    ).applied_to(rule)
    if is_a_new_rhythm(line, spec):
        return _in_a_new_rhythm(submission, NewRhythm(
            line=line, spec=spec, definition=definition,
            phase_is_stated=not is_left_alone and submission.starts_on < line.today,
        ), is_left_alone=is_left_alone)
    if is_left_alone:
        return _dates_kept(rule, submission, line, definition)
    if submission.starts_on < line.today:
        return _on_another_day(rule, submission, line, definition)
    return _re_dated(rule, submission, line, definition)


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
        offered = _could_take(
            line.comes_at(day), place, rhythm.open_through(day), end,
            rhythm.not_planned_yet(day),
        )
        # One every save keeps is still due whichever is picked, so it is none of the answers.
        kept = places_kept_unasked(line, [one.number for one in offered])
        starts = {
            one.number: (day, reading) for one in offered
            if one.number == place.number
            or one.number not in kept and line.is_due_now(one)
        }
    else:
        offered = rhythm.may_start_on()
        place = offered[-1]
        starts = {
            one.number: rhythm.starting_with(one)
            for one in (offered if is_left_alone else (place,))
        }

    def refusal_of(one: LinePlace) -> str | None:
        """Return why the new schedule cannot start at *one*, or ``None``.

        **A date its owner gave one bill refuses a typed date alone** (task#6626): March's put
        off to Apr 3 and the first of the new schedule's, which the app dates, are both owed.
        """
        day = starts[one.number][0]
        kept = tuple(
            place for place in line.places_through(day)
            if place.number <= one.number
            and (is_typed_ahead or not place.has_its_own_date)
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
    names_the_one = is_typed_ahead or (is_left_alone and not place.has_its_own_date)
    return SettledNextDue(
        replace(
            submission, starts_on=day, reading=reading, starts_at_place=place.number,
            taken_by=place.number if names_the_one else UNSET,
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
    definition: UnsavedDefinition, *, notice: str | None = None,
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

    **One made an envelope starts on its payday again** (**ruling#6630**): a bill first due
    Feb 10, in Feb 6's paycheck, is Feb 6's envelope.  One made an envelope from a later
    paycheck on is a bill in Feb 6's still, and keeps the day.

    **An end typed before every bill the line has is refused**: the line's older ones are its
    rows, which nothing stored on the rule says.

    Args:
        rule: The stored rule.
        submission: What the form stated.
        line: The line as it stands.
        definition: See :func:`settle_next_due`.
        notice: What to tell the owner beside a save that goes ahead, or ``None``.

    Returns:
        The :class:`SettledNextDue`, its submission stating neither a start nor a reading but
        for the starts above.  An end left as it was refuses nothing: a schedule that has ended
        can be renamed, whatever became of its bills since.
    """
    kept = replace(submission, starts_on=UNSET, reading=UNSET, taken_by=UNSET)
    starts = line.comes_at(rule.starts_on)
    if definition.leftover_setting.is_envelope_on(starts) and starts != rule.starts_on:
        kept = replace(kept, starts_on=starts, starts_at_place=rule.starts_at_place)
    end = submission.end_bound_over(line.authored)
    if end == line.authored:
        return SettledNextDue(kept, notice=notice)
    unended = line.ctx.resolved_for(
        replace(kept.applied_to(rule), end_bound=NEVER_ENDS), definition,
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
            kept, refusal=(
                f"{end_bound_before_start_message(end.end_date, first)} {_TO_STOP_IT_NOW}"
            ),
        )
    if begins.place_in_line != rule.starts_at_place:
        kept = replace(
            kept, starts_on=begins.day, reading=reading_on(unended, begins.day),
            starts_at_place=begins.place_in_line,
        )
    return SettledNextDue(kept, notice=notice)


def _read_as_typed(
    rule: RecurrenceRule, submission: RecurrenceSubmission, line: DefinitionLine,
    definition: UnsavedDefinition,
) -> ResolvedRecurrence:
    """Return what the repeat means from the date typed, its first place and with no end."""
    return line.ctx.resolved_for(
        replace(
            submission.applied_to(rule),
            starts_at_place=FIRST_PLACE_IN_LINE, end_bound=NEVER_ENDS,
        ),
        definition,
    )


def _on_another_day(
    rule: RecurrenceRule, submission: RecurrenceSubmission, line: DefinitionLine,
    definition: UnsavedDefinition,
) -> SettledNextDue:
    """Return the settled answer for a date gone by, which states the day alone.

    **No bill changes its month, and none is added or dropped** (**ruling#5860**,
    **ruling#5682**): $80.00 every 2 months, next due Apr 1, with "Mar 5" typed on Mar 10 is
    Apr 5, Jun 5, Aug 5.  Matched to a bill as a date ahead is, it was Apr 1, May 5, Jul 5, and
    a bill put off to Apr 1 was due Apr 1 and Apr 10 (task#6413).

    Args:
        rule: The stored rule.
        submission: What the form stated, its start, before today, among it.
        line: The line as it stands.
        definition: See :func:`settle_next_due`.

    Returns:
        The :class:`SettledNextDue`: the first date on the new day and its place, or the
        stored dates kept with a notice, where the repeat has no day of its own or nothing is
        left to move.
    """
    typed = _read_as_typed(rule, submission, line, definition)
    if day_nearest(typed, line.today) is None:
        notice = _NO_DAY_TO_SET.format(
            day=_worded(submission.starts_on),
            dates=(
                "the card's due dates" if follows_card_due_dates(typed.unit)
                else "paydays"
            ),
        )
        return _dates_kept(rule, submission, line, definition, notice=notice)
    begins = _first_on_another_day(line, typed)
    end = submission.end_bound_over(line.authored)
    if not _anything_is_due(_from(typed, begins, line), end, line.today):
        return _dates_kept(
            rule, submission, line, definition,
            notice=_NOTHING_LEFT_TO_MOVE.format(day=_worded(submission.starts_on)),
        )
    lost = _never_planned_on(line, typed, begins)
    return SettledNextDue(
        replace(
            submission, starts_on=begins.day, reading=reading_on(typed, begins.day),
            starts_at_place=begins.place_in_line, taken_by=UNSET,
        ),
        refusal=None if lost is None else _LOSES_ONE_NOT_PLANNED.format(
            day=_worded(submission.starts_on), due=_worded(lost.day),
        ),
        gone_by=submission.starts_on,
    )


def _first_on_another_day(
    line: DefinitionLine, typed: ResolvedRecurrence,
) -> Occurrence:
    """Return where the schedule's dates begin once each is on *typed*'s day.

    **Where they did**, or at the earliest unpaid bill from before them that runs on into them
    with no month missing: on "the 5th", $200.00 due Apr 25 and then May 20 is Apr 5 and May 5.
    One with a month missing after it stays as it is, since a schedule from it would fill the
    gap.

    **Then past the last place due by today that no row holds.**  Its month was in the
    account's books when they opened, or its paycheck ended with nothing planned, and on its
    new day it would be planned: $100.00 on the 5th, in books opened Feb 8, is due first on
    Mar 5, and on "the 10th" on Mar 10 (**ruling#5682**).  One whose paycheck is not saved yet
    is still to be planned, and stays.

    Args:
        line: The line as it stands.
        typed: The repeat on its new day (:func:`~app.services.line_places.day_nearest`).

    Returns:
        The first of the dates, and its place.
    """
    begins_now = line.resolved.starts_at_place
    on_new_day = {
        place.number: day_nearest(typed, place.day)
        for place in line.of_this_rhythm(line.rows.values()) if place.number < begins_now
    } | {begins_now: day_nearest(typed, line.resolved.starts_on)}
    begins = next(
        one for one in (
            Occurrence(place_in_line=number, day=on_new_day[number])
            for number in sorted(on_new_day)
            if number == begins_now or line.rows[number].is_unpaid
        )
        if all(
            on_new_day.get(each.place_in_line) == each.day
            for each in islice(
                _from(typed, one, line), begins_now - one.place_in_line + 1,
            )
        )
    )
    unheld = max(
        (
            place.number for place in line.places_through(line.today)
            if place.day <= line.today and place.number not in line.rows
            and not line.is_not_saved_yet(place.day, line.resolved)
        ),
        default=0,
    )
    return next(
        one for one in _from(typed, begins, line) if one.place_in_line > unheld
    )


def _never_planned_on(
    line: DefinitionLine, typed: ResolvedRecurrence, begins: Occurrence,
) -> LinePlace | None:
    """Return the bill still to come that its new day would lose, or ``None``.

    A bill whose new day has passed keeps its old one on its row (**ruling#5204**).  One no row
    holds has nothing to keep it: due Feb 28, past the saved paychecks, with "Feb 10" typed on
    Feb 16, it would be Feb 10's, in a paycheck that has ended and is never filled again.

    Args:
        line: The line as it stands.
        typed: The repeat on its new day.
        begins: The first of its dates (:func:`_first_on_another_day`).

    Returns:
        The first of them.  The end the save leaves is not asked: it admits a later date than
        this bill's old day, or nothing would be left to move (:func:`_anything_is_due`).
    """
    def is_lost(day: date) -> bool:
        """Whether no paycheck, saved or still to be, can take a bill due *day*."""
        paycheck = paycheck_funding(day, line.ctx.calendar(), typed.placement)
        if paycheck is None:
            return not line.is_not_saved_yet(day, typed)
        return paycheck.end_date < line.today

    gone_by = dict(takewhile(
        lambda one: one.day < line.today, _from(typed, begins, line),
    ))
    return next(
        (
            place for place in line.places_through(line.today)
            if place.is_unpaid and place.number not in line.rows
            and place.number in gone_by and is_lost(gone_by[place.number])
        ),
        None,
    )


def _from(
    typed: ResolvedRecurrence, begins: Occurrence, line: DefinitionLine,
) -> Iterator[Occurrence]:
    """Yield *typed*'s dates from *begins*, each with its place, as if it had no end."""
    reading = reading_on(typed, begins.day)
    return occurrences(
        replace(
            typed, starts_on=begins.day, starts_at_place=begins.place_in_line,
            nominal_day=reading.nominal_day, weekday_reading=reading.weekday_reading,
        ),
        line.ctx.calendar(), through=CALENDAR_DATE_MAX,
    )


def _re_dated(
    rule: RecurrenceRule, submission: RecurrenceSubmission, line: DefinitionLine,
    definition: UnsavedDefinition,
) -> SettledNextDue:
    """Return the settled answer for a date of today or later the owner typed.

    Args:
        rule: The stored rule.
        submission: What the form stated, its start among it.
        line: The line as it stands.
        definition: See :func:`settle_next_due`.

    Returns:
        The :class:`SettledNextDue`: the date and its place, or a refusal.
    """
    new = _read_as_typed(rule, submission, line, definition)
    if new.unit is RecurrenceUnitEnum.PERIOD:
        first = day_first_due(line, submission.applied_to(rule), definition)
    else:
        first = next(
            (one.day for one in occurrences(
                new, line.ctx.calendar(), through=CALENDAR_DATE_MAX,
            )),
            submission.starts_on,
        )
    places = line.places_through(first)
    # The schedule's own, which alone a new date can go to.  The refusals read them all: a day
    # typed that an older rhythm's bill already has is likelier a slip than a second bill.
    its_own = tuple(line.of_this_rhythm(places))
    place = _place_taking(
        line, first, its_own,
        by_month=new.unit is RecurrenceUnitEnum.MONTH and new.interval_n == 1,
    )
    end = submission.end_bound_over(line.authored)
    unplanned = _unplanned(line, first)
    # A payday gone by is an envelope's own, still to be paid there: no other can go back to it.
    could_take = (place,) if first < line.today else tuple(
        one for one in _could_take(line.comes_at(first), place, its_own, end, unplanned)
        if one.number == place.number or line.is_due_now(one)
    )
    if submission.taken_by is not UNSET:
        place = next(
            (one for one in could_take if one.number == submission.taken_by), None,
        )
        if place is None:
            return SettledNextDue(
                submission, refusal=_PICK_CANNOT_TAKE_IT.format(day=_worded(first)),
            )

    def refusal_of(one: LinePlace) -> str | None:
        """Return why *one* cannot be due on the date typed, or ``None``.

        **One moved by hand waits for no paycheck** (task#6408): only the save that types a
        date for it may move it, and none is being made when the paycheck is added.
        """
        refusal = _refusal_of(first, one, places, end, unplanned)
        if refusal is None and one.is_by_hand and line.is_not_saved_yet(first, new):
            return _MOVED_BY_HAND.format(due=_worded(one.due), day=_worded(first))
        return refusal

    return SettledNextDue(
        replace(
            submission, starts_on=first, reading=reading_on(new, first),
            starts_at_place=place.number, taken_by=place.number,
        ),
        refusal=refusal_of(place),
        could_take=tuple(one for one in could_take if refusal_of(one) is None),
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
    """Return the places that could be the one due on a settled date, today or later.

    Args:
        day: What that date counts as beside *places*
            (:meth:`~app.services.line_places.DefinitionLine.comes_at`): its paycheck's payday
            on a line of paychecks, so no two bills are offered for one paycheck.
        chosen: The one that takes it by itself (:func:`_place_taking`).
        places: The schedule's places, as :func:`_place_taking` reads them.
        end: The end the save leaves.
        unplanned: See :func:`_unplanned`.

    Returns:
        The unpaid ones in order, up to and including the first due on or after *day*: a
        later one would be due before the one ahead of it, or out of the same paycheck.
        **None past the first *unplanned* one**, which dates starting after it would lose
        (:func:`_refusal_of`).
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


def _anything_is_due(
    dates: Iterator[Occurrence], end: EndBound, today: date,
) -> bool:
    """Whether *dates* name anything due today or later that *end* admits.

    Args:
        dates: The schedule's new dates in order, as if it had no end.
        end: The end the save leaves.
        today: The owner's day.

    Returns:
        ``False`` when every date left has passed or falls past the end.
    """
    for one in dates:
        if not end.admits(place_in_line=one.place_in_line, occurrence=one.day):
            return False
        if one.day >= today:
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
        The sentence its owner reads.  Two live rows of one definition due one day would
        count the money twice for what is likelier a slip than a second bill, a date past
        the end is one the schedule never reaches, and an *unplanned* bill ahead of
        *taking* would be planned by nothing once the dates start at *taking*.
    """
    if any(
        place.due == day and place.is_held and _keeps_its_day(place, taking)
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
