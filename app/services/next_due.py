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

**Settled before anything else reads the submission**, by the one function both edit
doors call: the day added rows come onto a card, the refusals and the rule written all
read the answer, never the date as it was typed.

Services-boundary discipline (``CLAUDE.md`` Architecture): a definition, a submission and
the caller's read pass in, plain values out; no Flask symbol, no write, and today is
handed in.
"""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import date

from app.enums import RecurrenceUnitEnum
from app.extensions import db
from app.models.recurrence_rule import RecurrenceRule
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.services._template_rows import row_selector_for
from app.services.balance_at import BalanceContext
from app.services.recurrence import (
    FIRST_PLACE_IN_LINE,
    NEVER_ENDS,
    UNSET,
    Closing,
    EndBound,
    MonthReading,
    RecurrenceSubmission,
    ResolvedRecurrence,
    has_day_of_month_coordinate,
    occurrences,
    stored_cadence,
)
from app.services.recurring_definition import UnsavedDefinition, resolved_rule_of
from app.utils.dates import CALENDAR_DATE_MAX, month_ordinal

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
    """

    submission: RecurrenceSubmission
    refusal: str | None = None
    notice: str | None = None


@dataclass(frozen=True)
class _Place:
    """One place of the line as it stands.

    Attributes:
        number: Its place in the line.
        day: The day it is due: its row's, else the schedule's.
        is_unpaid: Whether it is still to be paid.
        is_held: Whether a live row holds it.
        is_on_schedule: Whether *day* is the date the schedule gives this place, rather
            than one a row kept from before a re-dating.
    """

    number: int
    day: date
    is_unpaid: bool
    is_held: bool
    is_on_schedule: bool


@dataclass(frozen=True)
class _Line:
    """A definition's places and their dates, before a save.

    Attributes:
        resolved: The rule's meaning with no end: which places the schedule's end admits
            is asked where it matters, because the save may change the end too.
        authored: The end the rule stores.
        rows: The definition's rows by place, a live one ahead of a deleted one; none for
            an owner with no baseline scenario, whose form renders all the same.
        ctx: The caller's read pass.
        today: The owner's day.
    """

    resolved: ResolvedRecurrence
    authored: EndBound
    rows: Mapping[int, _Place]
    ctx: BalanceContext
    today: date

    @classmethod
    def of(
        cls, template: TransactionTemplate | TransferTemplate, ctx: BalanceContext,
        today: date,
    ) -> "_Line | None":
        """Return *template*'s line, or ``None`` where it has no dates to show.

        Args:
            template: The definition, owner-checked by the caller.
            ctx: The caller's read pass.
            today: The owner's day.

        Returns:
            The :class:`_Line`.  ``None`` for a definition that does not repeat, one
            whose stored cadence the application cannot read (its dates cannot be worked
            out until the owner chooses another), and an owner with no pay periods.
        """
        rule = template.recurrence_rule
        if rule is None or stored_cadence(rule) is None:
            return None
        resolved = resolved_rule_of(template, ctx)
        if resolved is None:
            return None
        return cls(
            resolved=replace(resolved, closing=Closing(authored=NEVER_ENDS)),
            authored=resolved.closing.authored,
            rows=(
                {} if ctx.scenario is None
                else _rows_by_place(template, ctx.scenario_id)
            ),
            ctx=ctx,
            today=today,
        )

    def places_through(self, day: date) -> tuple[_Place, ...]:
        """Return the line's places in order, far enough to answer for *day*.

        Every place a row holds, and the schedule's own up to the first one no row holds
        that is dated on or after both *day* and today.  That one is unpaid and no later
        place is nearer *day*, so the answer to either question is among these.

        Args:
            day: The day being asked about.

        Returns:
            The places, ascending.
        """
        far_enough = max(day, self.today)
        last_row = max(self.rows, default=0)
        places = dict(self.rows)
        for occurrence in occurrences(
            self.resolved, self.ctx.calendar(), through=CALENDAR_DATE_MAX,
        ):
            number = occurrence.place_in_line
            row = self.rows.get(number)
            if row is not None:
                places[number] = replace(
                    row, is_on_schedule=row.day == occurrence.day,
                )
                continue
            places[number] = _Place(
                number=number, day=occurrence.day,
                is_unpaid=occurrence.day >= self.today,
                is_held=False, is_on_schedule=True,
            )
            if occurrence.day >= far_enough and number > last_row:
                break
        return tuple(places[number] for number in sorted(places))

    def first_unpaid(self) -> _Place | None:
        """Return the first place still to be paid that the schedule's end admits.

        Returns:
            The place, an overdue one included, or ``None`` when nothing more is due.  A
            place a live row holds is owed whatever the end says of it.
        """
        return next(
            (
                place for place in self.places_through(self.today)
                if place.is_unpaid and (
                    place.is_held or self.authored.admits(
                        place_in_line=place.number, occurrence=place.day,
                    )
                )
            ),
            None,
        )

    def shows(self, submission: RecurrenceSubmission) -> bool:
        """Whether *submission* leaves the box as it was rendered.

        Asked of the place the box OPENED on: one paid in another tab since then would
        make the unchanged date another bill's.

        Args:
            submission: What the form stated, a cadence and a start among it.  Where it
                names no place, the first one still to be paid is read.

        Returns:
            ``True`` when the date is that place's own and it is read as it was rendered.
            A cadence with no day of a month hides the "repeating on" control, so its
            reading is not asked about; beside one that has a day, a reading not posted
            is the date's own day of the month.
        """
        if submission.opened_on is UNSET:
            place = self.first_unpaid()
        else:
            place = next(
                (
                    place for place in self.places_through(submission.starts_on)
                    if place.number == submission.opened_on
                ),
                None,
            )
        if place is None or place.day != submission.starts_on:
            return False
        if not has_day_of_month_coordinate(submission.named_cadence.unit):
            return True
        stated = MonthReading() if submission.reading is UNSET else submission.reading
        return stated == self.reading_of(place)

    def reading_of(self, place: _Place) -> MonthReading:
        """Return how *place*'s day is read by the repeat.

        Args:
            place: A place of this line.

        Returns:
            The rule's own reading where the schedule gives the place this day, else the
            day's own: a day kept from before a re-dating is not one of the repeat's.
        """
        if not place.is_on_schedule:
            return MonthReading()
        return _reading_on(self.resolved, place.day)


def _rows_by_place(
    template: TransactionTemplate | TransferTemplate, scenario_id: int,
) -> dict[int, _Place]:
    """Return the places *template*'s rows hold, each with its row's own date.

    **A deleted row's place is not owed, except on an archived definition**: archiving
    hides every unpaid row by the same flag, and unarchiving brings them back
    (:mod:`app.services.definition_unarchive`).

    Args:
        template: The definition, owner-checked by the caller.
        scenario_id: The scenario whose rows are read.

    Returns:
        ``{place: _Place}``, a live row's ahead of a deleted one's.
    """
    rows = row_selector_for(template, scenario_id)
    held: dict[int, _Place] = {}
    for row in db.session.query(rows.model).filter(
        rows.template_fk_col == template.id,
        rows.model.scenario_id == scenario_id,
        rows.model.place_in_line.isnot(None),
    ).order_by(rows.model.is_deleted.desc(), rows.model.id):
        held[row.place_in_line] = _Place(
            number=row.place_in_line,
            day=row.occurs_on,
            is_unpaid=not row.status.is_immutable and not (
                row.is_deleted and template.is_active
            ),
            is_held=not row.is_deleted,
            is_on_schedule=False,
        )
    return held


def _reading_on(resolved: ResolvedRecurrence, day: date) -> MonthReading:
    """Return how *day*, one of *resolved*'s own dates, is read by it.

    Args:
        resolved: The recurrence.
        day: A date its walk gives.

    Returns:
        Its weekday reading; the day of the month it means where *day*'s month is too
        short to hold it (the 31st on Feb 28); else the day's own.
    """
    if resolved.weekday_reading is not None:
        return MonthReading(weekday_reading=resolved.weekday_reading)
    meant = resolved.day_of_month
    if meant is not None and meant > day.day:
        return MonthReading(nominal_day=meant)
    return MonthReading()


def _apart(one: date, other: date, *, by_month: bool) -> tuple[int, int]:
    """Return how far apart two dates are, as the nearest place is judged.

    Args:
        one: A date.
        other: Another.
        by_month: Whether whole months count before days do (a monthly repeat).

    Returns:
        ``(months, days)`` for a monthly repeat; ``(days, days)`` for every other.
    """
    days = abs((one - other).days)
    if not by_month:
        return days, days
    return abs(month_ordinal(one) - month_ordinal(other)), days


def _place_taking(
    day: date, places: tuple[_Place, ...], *, by_month: bool, is_ahead: bool,
) -> _Place:
    """Return the place a typed date belongs to (the module docstring states the rule).

    Args:
        day: The first date the new schedule gives from the one typed.
        places: The line's places, far enough for *day* (:meth:`_Line.places_through`).
        by_month: See :func:`_apart`.
        is_ahead: Whether *day* is today or later.

    Returns:
        The nearest place, an unpaid one ahead of a paid or deleted one as near, then the
        nearer day, then the earlier; and, for a day ahead that a paid or deleted place
        is nearest, the next unpaid one after it.
    """
    def nearness(place: _Place) -> tuple[int, bool, int, int]:
        apart, days = _apart(day, place.day, by_month=by_month)
        return apart, is_ahead and not place.is_unpaid, days, place.number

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
    line = _Line.of(template, ctx, today)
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
        yet, and one whose dates cannot be worked out (:meth:`_Line.of`).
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
        or *template* has no line (:meth:`_Line.of`).
    """
    line = _Line.of(template, ctx, today)
    if line is None or submission.named_cadence is None:
        return SettledNextDue(submission)
    rule = template.recurrence_rule
    if submission.starts_on is UNSET or line.shows(submission):
        return SettledNextDue(_with_the_dates_kept(rule, submission, line))
    return _re_dated(rule, submission, line, pays_into)


def _with_the_dates_kept(
    rule: RecurrenceRule, submission: RecurrenceSubmission, line: _Line,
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
    kept = replace(submission, starts_on=UNSET, reading=UNSET)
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
    rule: RecurrenceRule, submission: RecurrenceSubmission, line: _Line,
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

    if not is_ahead and not _anything_is_due(
        days_from(first), place.number, end, line.today,
    ):
        return SettledNextDue(
            _with_the_dates_kept(rule, submission, line),
            notice=_NOTHING_LEFT_TO_MOVE.format(day=_worded(submission.starts_on)),
        )
    refusal = _refusal_of(first, place, places, end) if is_ahead else None
    return SettledNextDue(
        replace(
            submission, starts_on=first, reading=_reading_on(new, first),
            starts_at_place=place.number,
        ),
        refusal=refusal,
    )


def _nearest_to_the_first_place(
    days: Iterator[date], first_place: _Place, *, by_month: bool,
) -> date:
    """Return the new schedule's date for a line's first place, for a date typed before it.

    A past date states the day alone, and no bill was owed before the line's first: with
    the first on Feb 3, Jan 18 typed on Jan 25 is the 18th, so the first is due Feb 18.

    Args:
        days: The new schedule's dates from the one typed.
        first_place: The line's first place.
        by_month: See :func:`_apart`.

    Returns:
        The date nearest *first_place*'s, the earlier of two as near.
    """
    nearest = next(days)
    for day in days:
        if _apart(day, first_place.day, by_month=by_month) >= _apart(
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
    day: date, taking: _Place, places: tuple[_Place, ...], end: EndBound,
) -> str | None:
    """Return why *day*, today or later, cannot be when *taking* is due, or ``None``.

    Args:
        day: The settled date.
        taking: The place that takes it.
        places: The line's places.
        end: The end the save leaves.

    Returns:
        The sentence its owner reads.  Two live rows of one definition on one day would
        count the money twice for what is likelier a slip than a second bill, and a date
        past the end is one the schedule never reaches.
    """
    if any(
        place.is_held and place.number != taking.number and place.day == day
        for place in places
    ):
        return _A_DATE_ALREADY_TAKEN.format(day=_worded(day))
    if end.admits(place_in_line=taking.number, occurrence=day):
        return None
    columns = end.columns()
    if columns.end_date is not None:
        return _DUE_AFTER_THE_END.format(
            end=_worded(columns.end_date), day=_worded(day),
        )
    return _DUE_AFTER_THE_LAST.format(count=columns.max_occurrences, day=_worded(day))


def _worded(day: date) -> str:
    """Return *day* as the app's sentences write a date (``Jan 5, 2027``)."""
    return f"{day:%b %-d, %Y}"


__all__ = [
    "NextDue",
    "SettledNextDue",
    "has_next_due",
    "next_due_of",
    "settle_next_due",
]
