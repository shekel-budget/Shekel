"""
Shekel Budget App -- Where a changed rhythm takes over a definition's line

How often a recurring definition repeats is its RHYTHM (:func:`rhythm_of`), and a change
of it is no re-dating (step#5216, **ruling#5684**).  Rent of $1,200.00 paid on Dec 1 pays
for December, so made $600.00 every paycheck it is due next on the first payday after
December.  The old rhythm's line ends and the new one goes on from the next place.

**Each occurrence covers a stretch of days** (:meth:`NewRhythm._still_open`): a monthly
one its month, a yearly one twelve, an every-paycheck one its paycheck.  Where the new
rhythm counts by the month, so does the old: $100.00 a paycheck made $200.00 a month on
Mar 10 leaves March its two paychecks and starts in April, or March would cost $300.00.
Two answers are read off the stretches:

* :meth:`NewRhythm.proposed`, where the owner names no date: the new rhythm's first date
  after today's stretch and the last paid one's;
* :meth:`NewRhythm.taking`, which place a date goes to, proposed or typed.  The old
  rhythm's unpaid occurrences before it stay, each for the days it covers.

A loan's own payment starts on one of the loan's installments, never a date its owner names:
:mod:`app.services.loan_next_due` reads the same stretches for it.

**Which old bills it replaces is asked of the day each is due** (:class:`TakesOver`,
step#5216's task#6710).  An unpaid one due on or after the new rhythm's first date goes,
whatever else was paid and whichever rhythm it is of: with April's $1,200.00 paid ahead,
March's is still what $600.00 every paycheck from Feb 6 replaces.  One due before that date
stays, but for the one whose stretch the date falls in.

**The old rhythm's rows it replaces leave the line** (:func:`end_the_old_line`),
because what an owner did to one of them was done to an amount and a day the new rhythm
does not have: a February rent typed as $1,250.00 is not the second paycheck's $600.00.
The new line then takes in the one that answers each of its dates
(:func:`~app.services.line_start.begin_the_line`).  The maintain pass retires one left out,
and holds back one changed by hand, which stays where its owner left it.  A month deleted from
the old rhythm leaves its line as an unpaid one does, known by its date from then on
(:func:`~app.services.deleted_occurrences.leave_the_line`).

**The new rhythm has prices of its own from then on**, as every line that begins has
(:func:`~app.services.line_start.begin_the_line`): $1,200.00 a month is not $1,200.00 a
paycheck, and every row the old one left due keeps its price.

Services-boundary discipline (``CLAUDE.md`` Architecture): a line, a spec and the caller's
read pass in, plain values out; no Flask symbol.  :func:`end_the_old_line` alone writes.
"""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import date, timedelta
from functools import cached_property
from itertools import pairwise, takewhile

from app.enums import RecurrenceUnitEnum
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import transfer_service
from app.services._line_dates import has_passed
from app.services.deleted_occurrences import leave_the_line, places_deleted
from app.services.line_places import (
    DefinitionLine,
    LinePlace,
    dated_rows,
    days_deleted,
    reading_on,
)
from app.services.pay_calendar import paydays_from
from app.services.paycheck_day import day_first_due
from app.services.recurrence import (
    FIRST_PLACE_IN_LINE,
    NEVER_ENDS,
    AuthoredLine,
    Cadence,
    DueOn,
    MonthReading,
    Occurrence,
    RecurrenceSpec,
    ResolvedRecurrence,
    ResolvedStretch,
    canonical_cadence,
    has_day_of_month_coordinate,
    occurrences,
)
from app.utils.dates import CALENDAR_DATE_MAX, add_months, month_ordinal

_DAYS_IN_A_WEEK = 7


def rhythm_of(repeat: RecurrenceSpec | ResolvedStretch) -> Cadence:
    """Return how often *repeat* repeats, as the one value a change of rhythm changes.

    Args:
        repeat: One set of terms, as authored or as resolved.

    Returns:
        Its cadence in the one spelling the rule stores, so "every 12 months" is no change
        for a yearly bill.  The day it falls on and the paycheck that funds it are no part
        of it: a change of either re-dates or re-funds the same occurrences
        (**ruling#5682**).
    """
    return canonical_cadence(repeat.interval_n, repeat.unit, repeat.max_per_month)


def is_a_new_rhythm(line: DefinitionLine, spec: RecurrenceSpec) -> bool:
    """Whether *spec* repeats *line* at another rhythm than it has.

    Args:
        line: A line as it stands, before a save.
        spec: The repeat the save leaves.

    Returns:
        ``True`` where the save ends the line and starts another (**ruling#5684**).
    """
    return rhythm_of(spec) != rhythm_of(line.resolved.newest)


@dataclass(frozen=True)
class TakesOver:
    """Where a new rhythm takes a line over, and so which of its bills it replaces.

    Attributes:
        from_place: The first place it takes.
        starts_on: Its first date.
    """

    from_place: int
    starts_on: date

    def replaces(self, place_in_line: int, day: date, *, is_paid: bool) -> bool:
        """Whether the old bill at *place_in_line*, due *day*, leaves the line.

        Args:
            place_in_line: Its place in the line as it stands.
            day: The date it answers.
            is_paid: Whether it is paid, credited or cancelled.

        Returns:
            ``True`` for every one from :attr:`from_place` on, and for one before it still
            to be paid on :attr:`starts_on` or later: with April's paid ahead, March's holds
            an earlier place than the new rhythm's and is replaced all the same.  A paid one
            due later leaves too, so it can answer the new date on its own day; one paid on
            the first date stays, as that date is still to be paid.
        """
        if place_in_line >= self.from_place:
            return True
        return day > self.starts_on or (day == self.starts_on and not is_paid)

    def replaces_place(self, place: LinePlace) -> bool:
        """:meth:`replaces`, of a *place* of the line, held or not."""
        return self.replaces(
            place.number, place.day, is_paid=place.is_held and not place.is_unpaid,
        )


@dataclass(frozen=True)
class _Stretch:
    """A place of the old line and the days it covers: *begins* up to *until*."""

    place: LinePlace
    begins: date
    until: date


@dataclass(frozen=True)
class NewRhythm:
    """A line, and the rhythm that takes it over.

    Attributes:
        line: The line as it stands, in the old rhythm.
        spec: The new repeat from the date its form gives, whatever its end.  One by
            paycheck starts on that date's payday until :meth:`starting_with` or
            :meth:`starting_on_the_date_stated` says which day its first is due.
        definition: The accounts it moves money between once saved, whose books and card
            terms its dates are read with.
        phase_is_stated: Whether the owner said which of the possible dates are its own.
            "Every 3 months" from a date left as it was says the day alone, so it can
            begin in any month; from a date typed, it cannot.
    """

    line: DefinitionLine
    spec: RecurrenceSpec
    definition: object
    phase_is_stated: bool

    @property
    def resolved(self) -> ResolvedRecurrence:
        """What the new repeat means, with no end and counted from its first place."""
        return self._resolved(self.spec)

    def _resolved(self, spec: RecurrenceSpec) -> ResolvedRecurrence:
        """Return what *spec* means for the definition, with no end."""
        return self.line.ctx.resolved_for(
            AuthoredLine(replace(
                spec, starts_at_place=FIRST_PLACE_IN_LINE, end_bound=NEVER_ENDS,
            )),
            self.definition,
        )

    def _still_open(self, day: date) -> Iterator[_Stretch]:
        """Yield the line's places a rhythm starting on *day* could start with, without end.

        **One paid ahead closes no place but its own** (task#6710): an unpaid one before it
        is as open as if the later one were not paid.  One its owner deleted, or never
        planned, is closed by a later one paid by *day*, since what follows it was paid for.

        **One left from a rhythm before the old one, due before** *day*, **is never open**: it
        stays due as it is however many changes follow.  Rent of $1,200.00 due Dec 15, made
        $600.00 every paycheck and then every 2 paychecks, still owes the $1,200.00.

        Args:
            day: The new rhythm's first date; :data:`date.max` where it is still to be
                worked out, so everything paid is behind it.

        Yields:
            Each with the days it covers.  In months, from the first of its own to the
            first of the next one's, so a bill due the 25th covers its whole month as one
            due the 1st does.  In paychecks or weeks, from its day to the next one's; but
            its calendar month where the new rhythm counts by the month, which is the only
            stretch the two then share.
        """
        last_older = max((
            older.number for older in takewhile(
                lambda one: one.number < self.line.rhythm_starts_at, self.line.places(),
            )
            if older.day < day
        ), default=0)
        last_paid = max((row.number for row in self._paid() if row.day <= day), default=0)
        for place, following in pairwise(self.line.places()):
            is_owed = place.is_unpaid and place.number in self.line.rows
            if (
                place.number <= last_older
                or place.is_held and not place.is_unpaid
                or place.number < last_paid and not is_owed
            ):
                continue
            yield _Stretch(place, self._begins(place), self._until(place, following))

    def _paid(self) -> tuple[LinePlace, ...]:
        """Return the old line's paid places: the settled ones a live row holds."""
        return tuple(
            row for row in self.line.rows.values() if row.is_held and not row.is_unpaid
        )

    @property
    def _counts_in_months(self) -> bool:
        """Whether either rhythm is counted in months or years."""
        return any(
            has_day_of_month_coordinate(unit)
            for unit in (self.line.resolved.newest.unit, self.spec.unit)
        )

    def _begins(self, place: LinePlace) -> date:
        """Return the first day *place* covers."""
        return place.day.replace(day=1) if self._counts_in_months else place.day

    def _until(self, place: LinePlace, following: LinePlace) -> date:
        """Return the first day after those *place* covers.

        Args:
            place: A place of the line.
            following: The one after it.  Paid or deleted, it counts on the day the schedule
                gives it: February's rent paid, and January's then put off to Mar 10, leaves
                January's covering March, though the one after it was due Feb 25.

        Returns:
            See :meth:`_still_open`.
        """
        if self._counts_in_months and not has_day_of_month_coordinate(
            self.line.resolved.newest.unit,
        ):
            return add_months(place.day.replace(day=1), 1)
        next_one = (
            following.day if following.is_unpaid or following.scheduled is None
            else following.scheduled
        )
        return next_one.replace(day=1) if self._counts_in_months else next_one

    def has_begun(self) -> bool:
        """Whether anything of the old line is paid, or came due before today."""
        return bool(self._paid()) or next(self.line.places()).day < self.line.today

    def opens_on(self) -> date:
        """Return the first day nothing of the old line covers, where the owner names no date.

        Returns:
            The day the next stretch begins: the first to begin after today and after the
            last paid one's.  With December's rent paid on Dec 1, Jan 1; one still due
            covers its stretch as a paid one does.  One the saved paychecks do not reach
            covers nothing yet
            (:meth:`~app.services.line_places.DefinitionLine.is_not_planned_yet`), so its
            stretch opens at once.
        """
        covered = max((self.line.today, *(self._begins(row) for row in self._paid())))
        opens = next(
            old.begins for old in self._still_open(date.max)
            if old.begins > covered or self.line.is_not_planned_yet(old.place)
        )
        return max(opens, self.line.today)

    def proposed(self) -> date:
        """Return the new rhythm's first date, where the owner names none.

        Returns:
            Its first date from :meth:`opens_on`: with December's rent paid on Dec 1, the
            first payday from Jan 1.  **Never the day of one its owner deleted** (step#5216's
            task#6408), which stays deleted: with Mar 10 deleted, every 2 months
            starts Apr 10.  A deleted one covers no more than its day, so every paycheck
            still starts Mar 6.  **Nor one its accounts' opening balances count**
            (:func:`~app.services._line_dates.has_passed`).
        """
        return next(
            day for day in self._dates_from(self.opens_on())
            if day not in self._days_deleted and not has_passed(
                self.resolved, self.line.ctx.calendar(),
                Occurrence(FIRST_PLACE_IN_LINE, day), self.line.today,
            )
        )

    @cached_property
    def _days_deleted(self) -> frozenset[date]:
        """The days of the ones its owner deleted (:func:`.line_places.days_deleted`)."""
        return days_deleted(self.line.template, self.line.ctx)

    def _first_from(self, day: date) -> date:
        """Return the first date the new rhythm can have on or after *day*."""
        return next(self._dates_from(day))

    def _dates_from(self, day: date) -> Iterator[date]:
        """Return the dates the new rhythm can start on, from *day* on, in order.

        Args:
            day: The day to start from.

        Returns:
            The dates its owner stated, where they said which are its own
            (:attr:`phase_is_stated`); else its day in every month, week or paycheck.
        """
        repeat = self.resolved if self.phase_is_stated else self._in_any_phase(day)
        return (found for found in self._days(repeat) if found >= day)

    def _days(self, repeat: ResolvedRecurrence) -> Iterator[date]:
        """Yield *repeat*'s dates, from its first."""
        return (
            occurrence.day for occurrence in occurrences(
                repeat, self.line.ctx.calendar(), through=CALENDAR_DATE_MAX,
            )
        )

    def _in_any_phase(self, opens: date) -> ResolvedRecurrence:
        """Return the new repeat's every possible date around *opens*, one unit apart.

        Args:
            opens: The first day it may start.

        Returns:
            A repeat on its day of the month in every month, from the month of *opens*; on
            its weekday in every week; or in every paycheck (a card's every due date).
        """
        spec = replace(self.spec, interval_n=1)
        coordinate = self.resolved.newest.month_coordinate
        if coordinate is not None:
            first = coordinate.date_in(month_ordinal(opens))
            reading = reading_on(self.resolved.newest, first)
            return self._resolved(replace(
                spec, unit=RecurrenceUnitEnum.MONTH, starts_on=first,
                nominal_day=reading.nominal_day,
                weekday_reading=reading.weekday_reading,
            ))
        if spec.unit is RecurrenceUnitEnum.WEEK:
            days_on = (spec.stated_day.weekday() - opens.weekday()) % _DAYS_IN_A_WEEK
            opens += timedelta(days=days_on)
        return self._resolved(replace(spec, starts_on=opens))

    def taking(self, day: date) -> LinePlace:
        """Return the place *day* goes to, a date the new rhythm is to start on.

        Read off the date alone, so a date typed and the same one proposed take one place.

        Args:
            day: The date, one of the new rhythm's.

        Returns:
            The first open place after the last unpaid one that stays as it is.  One due
            before *day* stays, unless *day* is the first date the new rhythm can have
            among the days it covers: *day* is then what pays for them.  One left over
            from an ended paycheck stays whatever *day* is (**ruling#4960**).  A paid one
            is not open, and one deleted or with no row holds nothing back; but one still to
            be planned stays as a planned one does, since its own terms go on planning it
            (step#5218): $1,200.00 a month, saved through June and made $600.00 every
            paycheck from Sep 4, is still due in July and August.
        """
        places = self._open_until(day)
        last_kept = max(
            (old.place.number for old in places if self._stays_before(old, day)),
            default=0,
        )
        return next(old.place for old in places if old.place.number > last_kept)

    def _stays_before(self, old: _Stretch, day: date) -> bool:
        """Whether *old* is still due as it is once the new rhythm starts on *day*.

        Args:
            old: An open place and the days it covers.
            day: The new rhythm's first date.

        Returns:
            See :meth:`taking`.
        """
        if old.place.day >= day or not self.line.is_due_now(old.place):
            return False
        # A new rhythm on paydays starts in *day*'s paycheck, whichever day of it is typed, so
        # it pays for what that paycheck's payday does; and a paycheck before that one is what
        # would have been an earlier start, never the payday of the same one.
        starts = (
            next(paydays_from(self.line.ctx.calendar(), day))
            if self.spec.unit is RecurrenceUnitEnum.PERIOD else day
        )
        return (
            (old.place.row is not None and old.place.row.is_left_over)
            or old.until <= starts
            or self._first_from(old.begins) < starts
        )

    def _open_until(self, day: date) -> tuple[_Stretch, ...]:
        """Return the open places, far enough that one due from *day* on is the last.

        Args:
            day: A date the new rhythm may start on.

        Returns:
            Every open place a row holds, and the schedule's own up to the first due on
            or after both *day* and today.
        """
        far_enough = max(day, self.line.today)
        last_row = max(self.line.rows, default=0)
        found = []
        for old in self._still_open(day):
            found.append(old)
            if old.place.number > last_row and old.place.day >= far_enough:
                break
        return tuple(found)

    def open_through(self, day: date) -> tuple[LinePlace, ...]:
        """Return the line's open places (:meth:`_still_open`), far enough for *day*.

        Args:
            day: A date the new rhythm may start on.

        Returns:
            The places (:meth:`_open_until`).
        """
        return tuple(old.place for old in self._open_until(day))

    def first_open_from(self, day: date) -> LinePlace:
        """Return the first of the line's open places (:meth:`_still_open`) due from *day*.

        Where no day from *day* on is paid for already: a card's own payment whose first
        date has none yet (:meth:`place_of_a_cards_payment`); and a loan's own payment that
        has made none of the loan's payments yet, and one that has, from the day
        :meth:`opens_on` answers (:mod:`app.services.loan_next_due`).

        Args:
            day: The first day the new rhythm covers.

        Returns:
            The place.
        """
        return next(old.place for old in self._still_open(day) if old.place.day >= day)

    def place_of_a_cards_payment(self) -> int:
        """Return the place a card's own payment starts at, switched to or from due dates.

        It pays what is owed whenever it falls, so nothing it paid covers days ahead: it
        starts in the current paycheck, on a payday or due date gone by too
        (**ruling#2669**), at the first open place from there.

        **Unless that very date has its payment already** (task#6957).  The application chose
        the date, so nobody asked for a second one on it.  With $500.00 of $800.00 paid on
        Jan 16, made due on the statement's dates and then on paydays again, the $300.00
        waits for Jan 30 as if nothing had been changed; so the new rhythm takes the paid
        one's own place, and it answers its day as it did.

        Returns:
            The number of the place.
        """
        first = next(self._days(self.resolved))
        for row in self._paid():
            if row.day == first:
                return row.number
        return self.first_open_from(self.resolved.newest.starts_on).number

    def may_start_on(self) -> tuple[LinePlace, ...]:
        """Return the places the new rhythm may start at where the owner names no date.

        Returns:
            In order, each before the proposed one still to be paid on a day of today or
            later, since the new rhythm may start with that one, on its own day; then the
            place :meth:`proposed` takes.
        """
        proposed = self.proposed()
        chosen = self.taking(proposed)
        return (*(
            old.place for old in self._open_until(proposed)
            if old.place.number < chosen.number
            and old.place.is_unpaid and old.place.day >= self.line.today
        ), chosen)

    def starting_with(self, place: LinePlace) -> tuple[date, MonthReading]:
        """Return the new rhythm's first date where it starts with *place*, and its reading.

        Args:
            place: One of :meth:`may_start_on`.

        Returns:
            :meth:`proposed` for the place it takes; else the new rhythm's date for the
            place's own day, which its owner names by picking it: rent due Feb 1, made
            $600.00 every paycheck, is due Feb 1 and then on paydays.  An envelope's is the
            payday of the paycheck that day is in.  The second is how the repeat reads it
            ("repeating on").
        """
        day = self.proposed()
        if place.number == self.taking(day).number:
            return day, reading_on(self.resolved.newest, day)
        spec = self.spec if place.day == self.spec.stated_day else replace(
            self.spec, nominal_day=None, weekday_reading=None,
        )
        repeat = self._resolved(replace(spec, starts_on=DueOn(place.day)))
        day = next(self._days(repeat))
        return day, reading_on(repeat.newest, day)

    def starting_on_the_date_stated(self) -> tuple[date, MonthReading]:
        """Return the new rhythm's first date from the one its form states, and its reading.

        Returns:
            That date where it is one the new rhythm has, else its first after it; for one on
            paydays, :func:`~app.services.paycheck_day.day_first_due`'s answer.
        """
        if self.spec.unit is RecurrenceUnitEnum.PERIOD:
            return day_first_due(self.line, self.spec, self.definition), MonthReading()
        day = next(self._days(self.resolved))
        return day, reading_on(self.resolved.newest, day)


def rows_replaced(
    template: TransactionTemplate | TransferTemplate, takes_over: TakesOver,
) -> list[Transaction | Transfer]:
    """Return *template*'s rows a new rhythm that takes its line over replaces.

    Args:
        template: The definition, owner-checked by the caller.
        takes_over: Where the new rhythm does.

    Returns:
        Those of :meth:`TakesOver.replaces`, in any state and in every scenario, two on one
        date among them.
    """
    return [
        row for row in dated_rows(template)
        if row.place_in_line is not None and takes_over.replaces(
            row.place_in_line, row.occurs_on, is_paid=row.status.is_immutable,
        )
    ]


def deleted_replaced(
    template: TransactionTemplate | TransferTemplate, takes_over: TakesOver,
    deleted_on: Mapping[int, date],
) -> dict[int, date | None]:
    """Return the deleted places of *template*'s a new rhythm that takes its line over replaces.

    Args:
        template: The definition, owner-checked by the caller.
        takes_over: Where the new rhythm does.
        deleted_on: The date the old line gave each
            (:func:`~app.services.line_places.dates_of_the_deleted`).

    Returns:
        ``{place: its date}``, by :meth:`TakesOver.replaces`'s rule for an unpaid bill, and
        ``None`` for the date of one the old line had given up: its number is the new line's.
    """
    return {
        place: deleted_on.get(place) for place in places_deleted(template)
        if place >= takes_over.from_place or place in deleted_on and takes_over.replaces(
            place, deleted_on[place], is_paid=False,
        )
    }


def end_the_old_line(
    template: TransactionTemplate | TransferTemplate, deleted_on: Mapping[int, date],
) -> frozenset[int]:
    """Take out of *template*'s line the rows the rhythm its rule now has replaces.

    The act of writing a new rhythm, called beside the rule's own write: the new dates hold
    those places from now on, and :func:`~app.services.line_start.begin_the_line`, called
    next, says which row answers each.  A row that leaves goes on reading the price series
    it names.  The amount paid on one is stored on it, and does not change.

    Args:
        template: The definition, its rule written, which says where the new rhythm takes
            over.  Its rows are written through the ORM; nothing is flushed here.
        deleted_on: See :func:`deleted_replaced`; read before the rule was written.

    Returns:
        The ids of the rows that left, in every scenario.
    """
    begins = template.recurrence_rule.newest
    takes_over = TakesOver(begins.from_place, begins.starts_on)
    leave_the_line(template, deleted_replaced(template, takes_over, deleted_on))
    leaving = rows_replaced(template, takes_over)
    if isinstance(template, TransferTemplate):
        transfer_service.take_out_of_the_line(leaving)
    else:
        for row in leaving:
            row.place_in_line = None
    return frozenset(row.id for row in leaving)


__all__ = [
    "NewRhythm",
    "TakesOver",
    "deleted_replaced",
    "end_the_old_line",
    "is_a_new_rhythm",
    "rhythm_of",
    "rows_replaced",
]
