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

from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import date, timedelta
from itertools import takewhile
from typing import NamedTuple

from app.enums import RecurrenceUnitEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services._line_dates import (
    LineDates,
    day_due,
    day_put_by_hand,
    endless,
    has_passed,
)
from app.services._template_rows import row_selector_for
from app.services.balance_at import BalanceContext
from app.services.deleted_occurrences import dates_deleted, places_deleted
from app.services.generation_schedule import GenerationSchedule
from app.services.pay_calendar import payday_covering
from app.services.recurrence import (
    Closing,
    EndBound,
    MonthReading,
    Occurrence,
    ResolvedRecurrence,
    ResolvedStretch,
    occurrences,
    placed,
    placed_if_saved,
    stored_cadence,
    where_its_repeat_began,
)
from app.services.time_archived import GivenUp, TimeArchived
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
        is_live: Whether it is not one an archive hid.
        pay_period_id: The paycheck it sits in.
        due: The day it is due (:func:`~app.services._line_dates.day_due`): the date it
            answers, but for one its owner gave a date or its card dated later.
        put_on: The day it is due where its owner put it on another date or in another
            paycheck (:func:`~app.services._line_dates.day_put_by_hand`), which is the date it
            answers for one put in another paycheck alone; else ``None``.
        is_left_over: Whether it is from a paycheck that has ended, so an edit keeps it while
            it is unpaid (**ruling#4960**,
            :meth:`~app.services.generation_schedule.GenerationSchedule.is_left_over`).
    """

    row_id: int
    is_live: bool
    pay_period_id: int
    due: date
    put_on: date | None
    is_left_over: bool


@dataclass(frozen=True)
class LinePlace:
    """One place of the line as it stands.

    Attributes:
        number: Its place in the line.
        day: The date it answers: its row's, else the schedule's.  It says which date typed
            is this one's, which month it pays for and whether an end reaches it.
        is_unpaid: Whether it is still to be paid.
        scheduled: The date the schedule's current terms give this place, or ``None`` for
            one its older terms plan, or none do (**ruling#5685**).
        row: The row that holds it, a hidden one where no live one does, or ``None``.
    """

    number: int
    day: date
    is_unpaid: bool
    scheduled: date | None
    row: PlaceRow | None = None

    @property
    def as_occurrence(self) -> Occurrence:
        """Its number and :attr:`day`, as its schedule's walk names them."""
        return Occurrence(self.number, self.day)

    @property
    def is_held(self) -> bool:
        """Whether a live row holds it."""
        return self.row is not None and self.row.is_live

    @property
    def is_on_schedule(self) -> bool:
        """Whether *day* is the current schedule's own, not one from before a re-dating."""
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
        rows: The definition's rows by place, an archived one's hidden rows among them; none
            for an owner with no baseline scenario, whose form renders all the same.  **A month
            its owner deleted has none** (:attr:`ResolvedRecurrence.deleted
            <app.services.recurrence.ResolvedRecurrence.deleted>`).
        ctx: The caller's read pass.
        today: The owner's day.
        rhythm_starts_at: The first place of the rhythm the definition has now.  One before
            it is an older rhythm's, and no date of this one is its.
        given_up: The places that came due while the definition was archived, for one that
            still is (:class:`~app.services.time_archived.TimeArchived`).  **They are none of
            the line's**, so its edit page reads as if it were brought back today: a gym
            archived Mar 15 with March's paid is next due Aug 10 on Jul 20.
    """

    template: TransactionTemplate | TransferTemplate
    resolved: ResolvedRecurrence
    rows: Mapping[int, LinePlace]
    ctx: BalanceContext
    today: date
    rhythm_starts_at: int
    given_up: frozenset[int] = frozenset()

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
        archived = TimeArchived.of(template, resolved, ctx.calendar(), today)
        given_up = GivenUp() if archived is None else archived.given_up(rows.values())
        rows = {number: row for number, row in rows.items() if row.id not in given_up.rows}
        schedule = GenerationSchedule.for_pass(ctx)
        return cls(
            template=template,
            resolved=resolved,
            rows={
                number: _place_held_by(row, number, schedule, today)
                for number, row in rows.items()
            },
            ctx=ctx,
            today=today,
            rhythm_starts_at=where_its_repeat_began(rule),
            given_up=given_up.places,
        )

    @property
    def authored(self) -> EndBound:
        """The end the rule stores."""
        return self.resolved.closing.authored

    def places(self) -> Iterator[LinePlace]:
        """Yield the line's places in order, without end: each row's, else its own terms'.

        One no row holds is still to be paid until its date has passed
        (:func:`~app.services._line_dates.has_passed`), unless its owner deleted it: it keeps
        its number and takes a date with the others, and is never owed.  One no terms name is
        its row's alone
        (:meth:`~app.services.recurrence.ResolvedRecurrence.names`).  One given up
        (:attr:`given_up`) is not among them.
        """
        unnamed = sorted(
            number for number in self.rows if not self.resolved.names(number)
        )
        for occurrence in occurrences(
            endless(self.resolved), self.ctx.calendar(), through=CALENDAR_DATE_MAX,
        ):
            while unnamed and unnamed[0] < occurrence.place_in_line:
                yield self.rows[unnamed.pop(0)]
            if occurrence.place_in_line in self.given_up:
                continue
            row = self.rows.get(occurrence.place_in_line)
            scheduled = (
                occurrence.day
                if occurrence.place_in_line >= self.resolved.newest.from_place else None
            )
            yield LinePlace(
                number=occurrence.place_in_line, day=occurrence.day,
                is_unpaid=not (
                    occurrence.place_in_line in self.resolved.deleted
                    or has_passed(
                        self.resolved, self.ctx.calendar(), occurrence, self.today,
                    )
                ),
                scheduled=scheduled,
            ) if row is None else replace(row, scheduled=scheduled)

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
        if self.resolved.newest.unit is not RecurrenceUnitEnum.PERIOD:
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
        return _place_held_by(
            row, number, GenerationSchedule.for_pass(self.ctx), self.today,
        )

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

        Every place a row holds or older terms name, and the current terms' own up to the
        first unpaid one no row holds that is dated on or after *day*.  No later place is
        nearer *day*, so the answer to either question is among these.

        Args:
            day: The day being asked about.

        Returns:
            The places, ascending.
        """
        last_held = max((self.resolved.newest.from_place - 1, *self.rows))
        found = []
        for place in self.places():
            found.append(place)
            if place.number > last_held and place.day >= day and place.is_unpaid:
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
        return self.resolved.closing.end_admits(
            place_in_line=place.number, occurrence=place.day,
        )

    def is_not_saved_yet(self, one: Occurrence, repeat: ResolvedRecurrence) -> bool:
        """Whether the paycheck funding *one* is one the owner has still to add.

        Args:
            one: A date of *repeat*'s, at the place whose terms say which paycheck funds it.
            repeat: The schedule it is of: the line's, or the one a save would leave.

        Returns:
            ``False`` for a date in a saved paycheck, and for one before the first, which none
            will ever hold.
        """
        paycheck = placed(repeat, self.ctx.calendar(), one).period
        return paycheck is not None and paycheck.is_projected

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
            and self.is_not_saved_yet(place.as_occurrence, self.resolved)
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

    def end_may_stop_from(self) -> int:
        """Return the first place an end its owner states today may stop.

        **None whose paycheck has ended** (step#5218): a bill already overdue when an end is
        typed is still owed (**ruling#4960**), and stays so whatever is asked of it later.

        Returns:
            The first place whose paycheck has not ended: its row's
            (:attr:`PlaceRow.is_left_over`), or, where no row holds it, the one its own terms
            fund it from.
        """
        return next(
            place.number for place in self.places()
            if (
                not self._its_paycheck_has_ended(place) if place.row is None
                else not place.row.is_left_over
            )
        )

    def closing_left_by(self, end: EndBound) -> Closing:
        """Return what stops the line once a save leaves *end*, a loan's payoff not asked.

        Args:
            end: The end the save leaves, stated or the stored one.

        Returns:
            *end* from the first place it may stop: where the stored one does, or, where it is
            another, :meth:`end_may_stop_from`.
        """
        return Closing(authored=end, stops_from=(
            self.resolved.closing.stops_from if end == self.authored
            else self.end_may_stop_from()
        ))

    def given_up_by(self, end: EndBound) -> tuple[int, ...]:
        """Return the places a save that states *end* gives up, whatever becomes of that end.

        **A payment a card's corrected terms left on its old day has two dates**
        (**ruling#5204**): its own, and the one gone by that its statement has now.  $200.00 due
        Feb 27, the due day corrected to the 20th on Feb 22, is stopped by "ends Feb 25"
        (step#5216's Decision for its task#6585).  Its row is all that says Feb 27, so once
        that has gone the schedule would plan the place again on Feb 20, which the end admits.

        Args:
            end: The end the save leaves, another than the one stored.

        Returns:
            Each place whose date has gone by and whose row, in any state, is on another day
            *end* stops, ascending.
        """
        closing = self.closing_left_by(end)
        gone_by = LineDates(self.resolved, self.ctx.calendar(), self.today).gone_by
        return tuple(
            number for number, row in sorted(self.rows.items())
            if gone_by.get(number, row.day) != row.day
            and not closing.end_admits(place_in_line=number, occurrence=row.day)
        )

    def _its_paycheck_has_ended(self, place: LinePlace) -> bool:
        """Whether the paycheck that would fund *place*, which no row holds, is over."""
        paycheck = placed_if_saved(
            self.resolved, self.ctx.calendar(), place.as_occurrence,
        ).period
        if paycheck is None:
            return place.day < self.today
        return paycheck.end_date < self.today

    def kept_through(
        self, begins: int, *, leaves: Callable[[LinePlace], bool] = lambda place: False,
    ) -> int | None:
        """Return the last place this line's terms go on naming, once new ones start at *begins*.

        **The places its owner gave up between the two stay given up** (step#5218).  Rent
        ended Feb 28 with April's paid ahead, and started again from May 25: March is owed by
        nobody, whatever becomes of the end that stopped it.

        Args:
            begins: The place the new terms start at.
            leaves: Whether a place before it leaves the line all the same, which a change of
                how often it repeats says
                (:meth:`~app.services.new_rhythm.TakesOver.replaces`).

        Returns:
            The place before the first one below *begins* that the stored end stops or that
            *leaves*; ``None`` where there is none, so every one of them stays.
        """
        given_up = next(
            (
                place.number
                for place in takewhile(lambda one: one.number < begins, self.places())
                if not self.still_has(place) or leaves(place)
            ),
            None,
        )
        return None if given_up is None else given_up - 1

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
        return reading_on(self.resolved.newest, place.day)


def rows_by_place(
    template: TransactionTemplate | TransferTemplate, ctx: BalanceContext,
) -> dict[int, Transaction | Transfer]:
    """Return the row holding each of *template*'s places.

    Args:
        template: The definition, owner-checked by the caller.
        ctx: The caller's read pass, whose scenario's rows are read.

    Returns:
        ``{place: row}``, a live row ahead of a hidden one.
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


def dates_of_the_deleted(
    template: TransactionTemplate | TransferTemplate, ctx: BalanceContext,
) -> dict[int, date]:
    """Return the date *template*'s schedule gives each of its deleted places.

    **Asked before a save writes the schedule**: the one it leaves can give the place another
    date, or belong to a line that has no such place.

    Args:
        template: The definition, owner-checked by the caller.
        ctx: The caller's read pass.

    Returns:
        ``{place: date}``.  A place its terms no longer name, given up since it was deleted, is
        not among them; nor is any of a definition whose dates cannot be worked out
        (:meth:`DefinitionLine.of`).
    """
    deleted, rule = places_deleted(template), template.recurrence_rule
    if not deleted or rule is None or stored_cadence(rule) is None:
        return {}
    resolved = ctx.resolved_recurrence_of(rule)
    if resolved is None:
        return {}
    last = max(deleted)
    return {
        one.place_in_line: one.day for one in takewhile(
            lambda one: one.place_in_line <= last,
            occurrences(endless(resolved), ctx.calendar(), through=CALENDAR_DATE_MAX),
        )
        if one.place_in_line in deleted
    }


def days_deleted(
    template: TransactionTemplate | TransferTemplate, ctx: BalanceContext,
) -> frozenset[date]:
    """Return the days on which *template* had one its owner deleted, and has none now.

    Args:
        template: The definition, owner-checked by the caller.
        ctx: The caller's read pass.

    Returns:
        The days, whether or not its line has a place for the one deleted.
    """
    deleted = dates_deleted(template).union(dates_of_the_deleted(template, ctx).values())
    if not deleted:
        return frozenset()
    return deleted.difference(row.occurs_on for row in dated_rows(template))


def _place_held_by(
    row: Transaction | Transfer, number: int, schedule: GenerationSchedule, today: date,
) -> LinePlace:
    """Return place *number* as *row* holds it, on the row's own dates.

    **A hidden row's place is owed as any other's**: archiving hid it, and unarchiving brings it
    back (:mod:`app.services.definition_unarchive`).  A month its owner deleted has no row
    (:mod:`app.services.deleted_occurrences`).

    Args:
        row: One of the definition's rows.
        number: Its place, or the one a save is about to give it.
        schedule: The caller's whole pay schedule.
        today: The owner's day.

    Returns:
        The :class:`LinePlace`.
    """
    return LinePlace(
        number=number,
        day=row.occurs_on,
        is_unpaid=not row.status.is_immutable,
        scheduled=None,
        row=PlaceRow(
            row_id=row.id, is_live=not row.is_deleted, pay_period_id=row.pay_period_id,
            due=day_due(row), put_on=day_put_by_hand(row, schedule.calendar),
            is_left_over=schedule.is_left_over(row, today),
        ),
    )


def reading_on(resolved: ResolvedStretch, day: date) -> MonthReading:
    """Return how *day*, one of *resolved*'s own dates, is read by it.

    Args:
        resolved: The terms that give it.
        day: A date their walk gives.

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


def day_nearest(repeat: ResolvedStretch, day: date) -> date | None:
    """Return the date nearest *day* that falls on *repeat*'s day, whatever its own dates are.

    What a date gone by says of a bill due *day* (**ruling#5860**, task#6413): "the 10th" of a
    bill due Apr 1 is Apr 10, in its own month, whichever month the 10th was typed in.

    Args:
        repeat: The terms whose day is asked for.  How many months, years or weeks apart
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
    "dates_of_the_deleted",
    "day_nearest",
    "days_deleted",
    "reading_on",
    "rows_by_place",
]
