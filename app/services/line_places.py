"""
Shekel Budget App -- The places of a recurring definition's line, as it stands

A recurring definition's line is its occurrences in order, and each is known by its
place in it (step#5216, **ruling#5682**).  :class:`DefinitionLine` reads the line before a
change of when it falls due: the date of each place, off its row where one holds it and
off the schedule where none does, and whether it is still to be paid.

**Two re-datings ask it which place a new date belongs to**: the date an owner types in an
edit form's "Next due" box (:mod:`app.services.next_due`) and the date a loan's contract
gives its own payment (:mod:`app.services.loan_payment_line`).  They share what a place is
and how near two dates are (:func:`apart`); which place takes the date is each one's own rule.

**A line can hold bills of more than one rhythm.**  A change of how often a definition repeats
leaves the old rhythm's unpaid bills due, each on its own day (**ruling#5684**), and the new
one goes on from the next place
(:func:`~app.services.recurrence.where_its_repeat_began`).  A re-dating is of the rhythm
there is now, so it reads that one's places alone (:meth:`DefinitionLine.of_this_rhythm`):
$50.00 due Mar 13, 20 and 27 from every week stays, whatever day $200.00 a month moves to.

**A leaf below both.**  ``next_due`` reads the composed door
(:mod:`app.services.recurring_definition`), which reads the loan's half
(:mod:`app.services.loan_recurrence_sync`), so this module imports none of them.

Services-boundary discipline (``CLAUDE.md`` Architecture): a definition and the caller's
read pass in, plain values out; no Flask symbol, no write, and today is handed in.
"""

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import NamedTuple

from app.enums import RecurrenceUnitEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services._line_dates import day_due, day_put_by_hand, endless, has_passed
from app.services._template_rows import row_selector_for
from app.services.balance_at import BalanceContext
from app.services.generation_schedule import GenerationSchedule
from app.services.pay_calendar import payday_covering
from app.services.recurrence import (
    EndBound,
    MonthReading,
    Occurrence,
    ResolvedRecurrence,
    occurrences,
    place as paycheck_funding,
    stored_cadence,
    where_its_repeat_began,
)
from app.utils.dates import (
    CALENDAR_DATE_MAX,
    DAYS_PER_WEEK,
    MONTHS_PER_YEAR,
    month_ordinal,
)


class PlaceRow(NamedTuple):
    """The row that holds a place, as it was when the line was read.

    Attributes:
        row_id: The row's.
        is_live: Whether it is not deleted.
        pay_period_id: The paycheck it sits in.
        due: The day it is due (:func:`~app.services._line_dates.day_due`): the date it
            answers, but for one its owner gave a date or its card dated later.
        put_on: The day it is due where its owner put it on another date or in another
            paycheck (:func:`~app.services._line_dates.day_put_by_hand`), which is the date it
            answers for one put in another paycheck alone; else ``None``.
    """

    row_id: int
    is_live: bool
    pay_period_id: int
    due: date
    put_on: date | None


@dataclass(frozen=True)
class LinePlace:
    """One place of the line as it stands.

    Attributes:
        number: Its place in the line.
        day: The date it answers: its row's, else the schedule's.  It says which date typed
            is this one's, which month it pays for and whether an end reaches it.
        is_unpaid: Whether it is still to be paid.
        scheduled: The date the schedule gives this place, or ``None`` for one before the
            schedule's current dates start (**ruling#5685**).
        row: The row that holds it, a deleted one where no live one does, or ``None``.
    """

    number: int
    day: date
    is_unpaid: bool
    scheduled: date | None
    row: PlaceRow | None = None

    @property
    def is_held(self) -> bool:
        """Whether a live row holds it."""
        return self.row is not None and self.row.is_live

    @property
    def is_on_schedule(self) -> bool:
        """Whether *day* is the schedule's own, not one a row kept from before a re-dating."""
        return self.day == self.scheduled

    @property
    def is_by_hand(self) -> bool:
        """Whether its owner put its row where it is, and it stays when the line's dates move."""
        return self.row is not None and self.row.put_on is not None

    @property
    def due(self) -> date:
        """The day it is due, which its owner reads and a date typed is refused on."""
        return self.day if self.row is None else self.row.due

    @property
    def has_its_own_date(self) -> bool:
        """Whether its owner gave it another date than the one it answers, on a card.

        One its card dated later (:attr:`due`) has none: it is still the schedule's, and a
        date typed for the line moves it.
        """
        return self.is_by_hand and self.row.put_on != self.day


@dataclass(frozen=True)
class DefinitionLine:
    """A definition's places and their dates, before a save.

    Attributes:
        template: Whose line it is.  Every other attribute is what was read when the line
            was; this is the definition itself, so after a save it is the one saved.
        resolved: The rule's meaning.  Its end stops none of the line's places
            (:meth:`places`): which of them it admits is asked where it matters, because the
            save may change the end too.
        rows: The definition's rows by place, a live one ahead of a deleted one; none for
            an owner with no baseline scenario, whose form renders all the same.
        ctx: The caller's read pass.
        today: The owner's day.
        rhythm_starts_at: The first place of the rhythm the definition has now.  One before
            it is an older rhythm's, and no date of this one is its.
        left_over: The places whose row is from a paycheck that has ended, so
            an edit keeps it while it is unpaid (**ruling#4960**,
            :meth:`~app.services.generation_schedule.GenerationSchedule.is_left_over`).
    """

    template: TransactionTemplate | TransferTemplate
    resolved: ResolvedRecurrence
    rows: Mapping[int, LinePlace]
    ctx: BalanceContext
    today: date
    rhythm_starts_at: int
    left_over: frozenset[int] = frozenset()

    @classmethod
    def of(
        cls, template: TransactionTemplate | TransferTemplate, ctx: BalanceContext,
        today: date,
    ) -> "DefinitionLine | None":
        """Return *template*'s line, or ``None`` where it has no dates to show.

        Args:
            template: The definition, owner-checked by the caller.
            ctx: The caller's read pass.
            today: The owner's day.

        Returns:
            The :class:`DefinitionLine`.  ``None`` for a definition that does not repeat,
            one whose stored cadence the application cannot read (its dates cannot be
            worked out until the owner chooses another), and an owner with no pay periods.
        """
        rule = template.recurrence_rule
        if rule is None or stored_cadence(rule) is None:
            return None
        resolved = ctx.resolved_recurrence_of(rule)
        if resolved is None:
            return None
        rows = {} if ctx.scenario is None else rows_by_place(template, ctx)
        schedule = GenerationSchedule.for_pass(ctx)
        return cls(
            template=template,
            resolved=resolved,
            rows={
                number: _place_held_by(row, number, template, ctx)
                for number, row in rows.items()
            },
            ctx=ctx,
            today=today,
            rhythm_starts_at=where_its_repeat_began(rule),
            left_over=frozenset(
                number for number, row in rows.items()
                if schedule.is_left_over(row, today)
            ),
        )

    @property
    def authored(self) -> EndBound:
        """The end the rule stores."""
        return self.resolved.closing.authored

    def places(self) -> Iterator[LinePlace]:
        """Yield the line's places in order, without end: each row's, else the schedule's.

        One no row holds is still to be paid until its date has passed
        (:func:`~app.services._line_dates.has_passed`).
        """
        for number in sorted(self.rows):
            if number < self.resolved.starts_at_place:
                yield self.rows[number]
        for occurrence in occurrences(
            endless(self.resolved), self.ctx.calendar(), through=CALENDAR_DATE_MAX,
        ):
            row = self.rows.get(occurrence.place_in_line)
            yield LinePlace(
                number=occurrence.place_in_line, day=occurrence.day,
                is_unpaid=not has_passed(
                    self.resolved, self.ctx.calendar(), occurrence.day, self.today,
                ),
                scheduled=occurrence.day,
            ) if row is None else replace(row, scheduled=occurrence.day)

    def place_at(self, number: int) -> LinePlace:
        """Return the place numbered *number*, one that :meth:`places` yields."""
        return next(place for place in self.places() if place.number == number)

    def comes_at(self, day: date) -> date:
        """Return the day *day* counts as beside the line's places.

        **Each bill of a line on paydays is one paycheck's**, so there *day* is its paycheck's
        payday: with Jan 23's still to be paid, "Feb 4" is Jan 23's bill, whichever other is
        due nearer Feb 4 (step#5216's task#6624).

        Args:
            day: A date of the line, or one typed.

        Returns:
            The payday, or *day* for a line that repeats any other way and for a day
            before every payday the calendar knows, which is in no paycheck.
        """
        if self.resolved.unit is not RecurrenceUnitEnum.PERIOD:
            return day
        payday = payday_covering(self.ctx.calendar(), day)
        return day if payday is None else payday

    def of_this_rhythm(self, places: Iterable[LinePlace]) -> Iterator[LinePlace]:
        """Return those of *places* that are of the rhythm the definition has now.

        Args:
            places: Places of this line, in any order, without end if need be.

        Returns:
            Each from :attr:`rhythm_starts_at` on, in the order given, read as asked for.
        """
        return (place for place in places if place.number >= self.rhythm_starts_at)

    def place_taken_by(self, row: Transaction | Transfer, number: int) -> LinePlace:
        """Return place *number* as *row* holds it, once a save has given it that place.

        Args:
            row: A row of the definition, before any write.
            number: The place.

        Returns:
            The :class:`LinePlace`, on the row's own date.
        """
        return _place_held_by(row, number, self.template, self.ctx)

    def older_ones_are_due(self) -> bool:
        """Whether a bill of an older rhythm is still to be paid."""
        return any(
            place.number < self.rhythm_starts_at and place.is_held and place.is_unpaid
            for place in self.rows.values()
        )

    def moved_ones_are_due(self) -> bool:
        """Whether a bill of this rhythm its owner gave a date of its own is still to be paid."""
        return any(
            place.has_its_own_date and place.is_unpaid
            for place in self.of_this_rhythm(self.rows.values())
        )

    def places_through(self, day: date) -> tuple[LinePlace, ...]:
        """Return the line's places in order, far enough to answer for *day*.

        Every place a row holds, and the schedule's own up to the first unpaid one no row
        holds that is dated on or after *day*.  No later place is nearer *day*, so the answer
        to either question is among these.

        Args:
            day: The day being asked about.

        Returns:
            The places, ascending.
        """
        last_row = max(self.rows, default=0)
        found = []
        for place in self.places():
            found.append(place)
            if place.number > last_row and place.day >= day and place.is_unpaid:
                break
        return tuple(found)

    def still_has(self, place: LinePlace) -> bool:
        """Whether *place* is within the end the rule stores, so its schedule names it.

        Args:
            place: A place of this line, whose walk obeys no end.

        Returns:
            ``False`` for one its owner has stopped, which nothing plans.  A row that is held
            is owed whatever this says of its place.
        """
        return self.authored.admits(
            place_in_line=place.number, occurrence=place.day,
        )

    def is_not_saved_yet(self, day: date, repeat: ResolvedRecurrence) -> bool:
        """Whether the paycheck funding *day* is one the owner has still to add.

        Args:
            day: A date of *repeat*'s.
            repeat: The repeat, which says which paycheck funds a day.

        Returns:
            ``False`` for a day in a saved paycheck, and for one before the first, which none
            will ever hold.
        """
        calendar = self.ctx.calendar()
        return (
            paycheck_funding(day, calendar, repeat.placement) is None
            and day >= calendar.saved()[0].start_date
        )

    def is_not_planned_yet(self, place: LinePlace) -> bool:
        """Whether *place* is still to come in a paycheck not saved yet, so no row holds it.

        The next extension of the schedule would write its row.  One no row holds inside the
        saved paychecks is not planned at all: its owner sees nothing due there.

        Args:
            place: A place of this line.

        Returns:
            Whatever its end says of it (:meth:`still_has`).
        """
        return (
            place.is_unpaid and place.number not in self.rows
            and self.is_not_saved_yet(place.day, self.resolved)
        )

    def is_due_now(self, place: LinePlace) -> bool:
        """Whether anything is still to be paid at *place* as things stand.

        Args:
            place: A place of this line.

        Returns:
            ``True`` for one an unpaid row holds, and for one still to come in a paycheck not
            saved yet that the schedule's end admits.  ``False`` for one no row holds inside
            the saved paychecks, deleted or never planned.
        """
        if place.number in self.rows:
            return place.is_unpaid
        return self.is_not_planned_yet(place) and self.still_has(place)

    def dates_begin(self, dates: Iterator[Occurrence], end: EndBound) -> Occurrence:
        """Return where the schedule's current dates begin, for a save that leaves *end*.

        **A bill that kept its old day has two dates** (**ruling#5204**): its own, and the one
        gone by that the schedule gives its place.  Due Feb 25 with "the 10th" typed on Feb 16,
        "ends Feb 20" would be asked of Feb 10 and leave Feb 25's due after the end; due Feb 14
        with Feb 17 typed on Feb 18, "ends Feb 15" would drop it from before the end.  So the
        dates begin after it: it is then a bill from before them, judged by its own day like
        every other (:func:`~app.services._line_dates.stays_from_before`), and no later pass
        plans its place again on the date gone by.

        **Worked out from the rows as they are, and only for a save that changes the end**
        (task#6585): which bills keep their day depends on the rows and on today, and until an
        end can delete the row, the pair the rule stores is what a card's corrected terms count
        its statements from.

        Args:
            dates: The schedule's dates in order as the save leaves them, as if it had no end,
                so they run on past today.
            end: The end the save leaves.

        Returns:
            The date after the last one gone by whose row, in any state, is on another day
            and which *end* does not admit on both; the first of *dates* where there is none.
            A date gone by that no row answers moves nothing: its bill is still to be planned.
        """
        one = begins = next(dates)
        while one.day < self.today:
            place, day, following = one.place_in_line, one.day, next(dates)
            held = self.rows.get(place)
            if held is not None and held.day != day and not (
                end.admits(place_in_line=place, occurrence=day)
                and end.admits(place_in_line=place, occurrence=held.day)
            ):
                begins = following
            one = following
        return begins

    def first_unpaid(self) -> LinePlace | None:
        """Return this rhythm's first place still to be paid that the schedule's end admits.

        **One its owner gave a date of its own is passed over** (task#6626): what the schedule
        does next is read off this place, by the "Next due" box and by a save that leaves the
        box alone.  $100.00 on the 25th, March's put off to Apr 10, is next Apr 25, and made
        every 2 months it is still on the 25th.

        Returns:
            The place, an overdue one included, or ``None`` when nothing more of this
            rhythm is due on its schedule (:meth:`older_ones_are_due` answers for the ones
            before it, :meth:`moved_ones_are_due` for those passed over).  A place a live row
            holds is owed whatever the end says of it.
        """
        return next(
            (
                place for place in self.of_this_rhythm(self.places_through(self.today))
                if place.is_unpaid and not place.has_its_own_date
                and (place.is_held or self.still_has(place))
            ),
            None,
        )

    def reading_of(self, place: LinePlace) -> MonthReading:
        """Return how *place*'s day is read by the repeat.

        Args:
            place: A place of this line.

        Returns:
            The rule's own reading where the schedule gives the place this day, else the
            day's own: a day kept from before a re-dating is not one of the repeat's.
        """
        if not place.is_on_schedule:
            return MonthReading()
        return reading_on(self.resolved, place.day)


def rows_by_place(
    template: TransactionTemplate | TransferTemplate, ctx: BalanceContext,
) -> dict[int, Transaction | Transfer]:
    """Return the row holding each of *template*'s places.

    Args:
        template: The definition, owner-checked by the caller.
        ctx: The caller's read pass, whose scenario's rows are read.

    Returns:
        ``{place: row}``, a live row ahead of a deleted one.
    """
    rows = row_selector_for(template, ctx.scenario_id)
    return {
        row.place_in_line: row for row in db.session.query(rows.model).filter(
            rows.template_fk_col == template.id,
            rows.model.scenario_id == ctx.scenario_id,
            rows.model.place_in_line.isnot(None),
        ).order_by(rows.model.is_deleted.desc(), rows.model.id)
    }


def dated_rows(
    template: TransactionTemplate | TransferTemplate,
) -> list[Transaction | Transfer]:
    """Return *template*'s rows that answer a date, in any state and in every scenario.

    Args:
        template: The definition, owner-checked by the caller.

    Returns:
        The rows, in the order they were written, those that hold no place in its line
        among them.
    """
    model, definition_id = (
        (Transfer, Transfer.transfer_template_id)
        if isinstance(template, TransferTemplate)
        else (Transaction, Transaction.template_id)
    )
    return db.session.query(model).filter(
        definition_id == template.id,
        model.user_id == template.user_id,
        model.occurs_on.isnot(None),
    ).order_by(model.id).all()


def days_deleted(
    template: TransactionTemplate | TransferTemplate, ctx: BalanceContext,
) -> frozenset[date]:
    """Return the days on which *template* had one its owner deleted, and has none now.

    Args:
        template: The definition, owner-checked by the caller.
        ctx: The caller's read pass, whose scenario's rows are read.

    Returns:
        The days, whatever place the deleted row has, or none.  None at all for an archived
        definition, whose archive hides its rows by the flag that deletes one, and for an
        owner with no baseline scenario.
    """
    if ctx.scenario is None or not template.is_active:
        return frozenset()
    rows = row_selector_for(template, ctx.scenario_id)
    deleted, live = set(), set()
    for day, is_deleted in db.session.query(
        rows.model.occurs_on, rows.model.is_deleted,
    ).filter(
        rows.template_fk_col == template.id,
        rows.model.scenario_id == ctx.scenario_id,
        rows.model.occurs_on.isnot(None),
    ):
        (deleted if is_deleted else live).add(day)
    return frozenset(deleted - live)


def _place_held_by(
    row: Transaction | Transfer, number: int,
    template: TransactionTemplate | TransferTemplate, ctx: BalanceContext,
) -> LinePlace:
    """Return place *number* as *row* holds it, on the row's own dates.

    **A deleted row's place is not owed, except on an archived definition**: archiving
    hides every unpaid row by the same flag, and unarchiving brings them back
    (:mod:`app.services.definition_unarchive`).

    Args:
        row: One of *template*'s rows.
        number: Its place, or the one a save is about to give it.
        template: The definition.
        ctx: The caller's read pass.

    Returns:
        The :class:`LinePlace`.
    """
    return LinePlace(
        number=number,
        day=row.occurs_on,
        is_unpaid=not row.status.is_immutable and not (
            row.is_deleted and template.is_active
        ),
        scheduled=None,
        row=PlaceRow(
            row_id=row.id, is_live=not row.is_deleted, pay_period_id=row.pay_period_id,
            due=day_due(row), put_on=day_put_by_hand(row, ctx.calendar()),
        ),
    )


def reading_on(resolved: ResolvedRecurrence, day: date) -> MonthReading:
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


def day_nearest(repeat: ResolvedRecurrence, day: date) -> date | None:
    """Return the date nearest *day* that falls on *repeat*'s day, whatever its own dates are.

    What a date gone by says of a bill due *day* (**ruling#5860**, task#6413): "the 10th" of a
    bill due Apr 1 is Apr 10, in its own month, whichever month the 10th was typed in.

    Args:
        repeat: The recurrence whose day is asked for.  How many months, years or weeks apart
            its dates are is not read.
        day: The day a bill is due.

    Returns:
        For a repeat in months, its day in the month of *day* (the 31st is Feb 28, the third
        Tuesday that month's); in years, its month and day in the nearest year; in weeks, the
        nearest of its weekday.  ``None`` for a repeat on paydays or on a card's due dates,
        which has no day of its own.
    """
    if repeat.unit is RecurrenceUnitEnum.WEEK:
        furthest = DAYS_PER_WEEK // 2
        ahead = (repeat.starts_on.weekday() - day.weekday() + furthest) % DAYS_PER_WEEK
        return day + timedelta(days=ahead - furthest)
    coordinate = repeat.month_coordinate
    if coordinate is None:
        return None
    if repeat.unit is RecurrenceUnitEnum.MONTH:
        return coordinate.date_in(month_ordinal(day))
    that_year = month_ordinal(repeat.starts_on.replace(day=1, year=day.year))
    return min(
        (
            coordinate.date_in(that_year + months)
            for months in (-MONTHS_PER_YEAR, 0, MONTHS_PER_YEAR)
        ),
        key=lambda one: abs((one - day).days),
    )


def apart(one: date, other: date, *, by_month: bool) -> tuple[int, int]:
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


__all__ = [
    "DefinitionLine",
    "LinePlace",
    "PlaceRow",
    "apart",
    "dated_rows",
    "day_nearest",
    "days_deleted",
    "reading_on",
    "rows_by_place",
]
