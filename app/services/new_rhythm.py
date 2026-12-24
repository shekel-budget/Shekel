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

**The old rhythm's rows from that place on leave the line** (:func:`end_the_old_line`),
because what an owner did to one of them was done to an amount and a day the new rhythm
does not have: a February rent typed as $1,250.00 is not the second paycheck's $600.00.
The new line then takes in the one that answers each of its dates
(:func:`~app.services.line_start.begin_the_line`).  The maintain pass retires one left out,
and holds back one changed by hand, which stays where its owner left it.

**The new rhythm has prices of its own from then on**, as every line that begins has
(:func:`~app.services.line_start.begin_the_line`): $1,200.00 a month is not $1,200.00 a
paycheck, and every row the old one left due keeps its price.

Services-boundary discipline (``CLAUDE.md`` Architecture): a line, a spec and the caller's
read pass in, plain values out; no Flask symbol.  :func:`end_the_old_line` alone writes.
"""

from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import date, timedelta
from functools import cached_property
from itertools import pairwise

from app.enums import RecurrenceUnitEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.services import transfer_service
from app.services.line_places import (
    DefinitionLine,
    LinePlace,
    days_deleted,
    reading_on,
)
from app.services.pay_calendar import payday_covering
from app.services.paycheck_day import day_first_due
from app.services.recurrence import (
    FIRST_PLACE_IN_LINE,
    NEVER_ENDS,
    Cadence,
    DueOn,
    MonthReading,
    RecurrenceSpec,
    ResolvedRecurrence,
    canonical_cadence,
    has_day_of_month_coordinate,
    occurrences,
)
from app.utils.dates import CALENDAR_DATE_MAX, add_months, month_ordinal

_DAYS_IN_A_WEEK = 7


def rhythm_of(repeat: RecurrenceSpec | ResolvedRecurrence) -> Cadence:
    """Return how often *repeat* repeats, as the one value a change of rhythm changes.

    Args:
        repeat: A repeat, as authored or as resolved.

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
    return rhythm_of(spec) != rhythm_of(line.resolved)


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
            replace(spec, starts_at_place=FIRST_PLACE_IN_LINE, end_bound=NEVER_ENDS),
            self.definition,
        )

    def _still_open(self) -> Iterator[_Stretch]:
        """Yield the old rhythm's places after the line's last paid one, without end.

        A paid one is never one the new rhythm takes: what follows it would be owed at a
        place already paid.  **Nor is one left from a rhythm before the old one**: it stays
        due as it is however many changes follow.  Rent of $1,200.00 due Dec 15, made
        $600.00 every paycheck and then every 2 paychecks, still owes the $1,200.00.

        Yields:
            Each with the days it covers.  In months, from the first of its own to the
            first of the next one's, so a bill due the 25th covers its whole month as one
            due the 1st does.  In paychecks or weeks, from its day to the next one's; but
            its calendar month where the new rhythm counts by the month, which is the only
            stretch the two then share.
        """
        last_paid = max(self._paid(), key=lambda row: row.number, default=None)
        for place, following in pairwise(self.line.of_this_rhythm(self.line.places())):
            if last_paid is None or place.number > last_paid.number:
                if has_day_of_month_coordinate(self.line.resolved.unit):
                    until = following.day.replace(day=1)
                elif self._counts_in_months:
                    until = add_months(place.day.replace(day=1), 1)
                else:
                    until = following.day
                yield _Stretch(place, self._begins(place), until)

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
            for unit in (self.line.resolved.unit, self.spec.unit)
        )

    def _begins(self, place: LinePlace) -> date:
        """Return the first day *place* covers."""
        return place.day.replace(day=1) if self._counts_in_months else place.day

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
            old.begins for old in self._still_open()
            if old.begins > covered or self.line.is_not_planned_yet(old.place)
        )
        return max(opens, self.line.today)

    def proposed(self) -> date:
        """Return the new rhythm's first date, where the owner names none.

        Returns:
            Its first date from :meth:`opens_on`: with December's rent paid on Dec 1, the
            first payday from Jan 1.  **Never the day of one its owner deleted** (step#5216's
            task#6408), which that row would answer: with Mar 10 deleted, every 2 months
            starts Apr 10.  A deleted one covers no more than its day, so every paycheck
            still starts Mar 6.
        """
        return next(
            day for day in self._dates_from(self.opens_on())
            if day not in self._days_deleted
        )

    @cached_property
    def _days_deleted(self) -> frozenset[date]:
        """The days of the ones its owner deleted (:func:`.line_places.days_deleted`)."""
        return days_deleted(self.line.template, self.line.ctx)

    def _would_be_lost(self, place: LinePlace) -> bool:
        """Whether a rhythm starting after *place* would lose it.

        Returns:
            ``True`` for one not planned yet that the old schedule still has
            (:meth:`~app.services.line_places.DefinitionLine.still_has`).  One past its
            stored end was stopped by its owner, and holds no date back.
        """
        return self.line.is_not_planned_yet(place) and self.line.still_has(place)

    def not_planned_yet(self, day: date) -> tuple[LinePlace, ...]:
        """Return the open places through *day* that a rhythm starting after them loses.

        Args:
            day: A date the new rhythm may start on.

        Returns:
            Those of :meth:`_would_be_lost`, in order.
        """
        return tuple(
            place for place in self.open_through(day) if self._would_be_lost(place)
        )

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
        coordinate = self.resolved.month_coordinate
        if coordinate is not None:
            first = coordinate.date_in(month_ordinal(opens))
            reading = reading_on(self.resolved, first)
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
            The first open place after the last that stays as it is.  An unpaid one due
            before *day* stays, unless *day* is the first date the new rhythm can have
            among the days it covers: *day* is then what pays for them.  One left over
            from an ended paycheck stays whatever *day* is (**ruling#4960**).  A paid one
            is not open, and one deleted or with no row holds nothing back; but one not
            planned yet does where the new rhythm could have started before *day*, since
            it would be lost (:meth:`not_planned_yet`).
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
        if not old.place.is_unpaid or old.place.day >= day:
            return False
        # A new rhythm on paydays starts in *day*'s paycheck, so a paycheck before that one is
        # what would have been an earlier start, never the payday of the same one.
        starts = (
            payday_covering(self.line.ctx.calendar(), day)
            if self.spec.unit is RecurrenceUnitEnum.PERIOD else day
        )
        if self._would_be_lost(old.place):
            return self._first_from(max(old.begins, self.line.today)) < starts
        if old.place.number not in self.line.rows:
            return False
        return (
            old.place.number in self.line.left_over
            or not old.begins <= day < old.until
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
        for old in self._still_open():
            found.append(old)
            if old.place.number > last_row and old.place.day >= far_enough:
                break
        return tuple(found)

    def open_through(self, day: date) -> tuple[LinePlace, ...]:
        """Return the old line's places after its last paid one, far enough for *day*.

        Args:
            day: A date the new rhythm may start on.

        Returns:
            The places (:meth:`_open_until`).
        """
        return tuple(old.place for old in self._open_until(day))

    def first_open_from(self, day: date) -> LinePlace:
        """Return the first of the old line's places after its last paid one due from *day*.

        Where no day from *day* on is paid for already:

        * a card's own payment switched between paydays and due dates pays what is owed
          whenever it falls, so it starts in the current paycheck (**ruling#2669**);
        * a loan's own payment that has made none of the loan's payments yet, and one that
          has, from the day :meth:`opens_on` answers (:mod:`app.services.loan_next_due`).

        Args:
            day: The first day the new rhythm covers.

        Returns:
            The place.
        """
        return next(old.place for old in self._still_open() if old.place.day >= day)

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
            return day, reading_on(self.resolved, day)
        spec = self.spec if place.day == self.spec.stated_day else replace(
            self.spec, nominal_day=None, weekday_reading=None,
        )
        repeat = self._resolved(replace(
            spec, starts_on=(
                place.day if self.resolved.is_envelope else DueOn(place.day)
            ),
        ))
        day = next(self._days(repeat))
        return day, reading_on(repeat, day)

    def starting_on_the_date_stated(self) -> tuple[date, MonthReading]:
        """Return the new rhythm's first date from the one its form states, and its reading.

        Returns:
            That date where it is one the new rhythm has, else its first after it; for one on
            paydays, :func:`~app.services.paycheck_day.day_first_due`'s answer.
        """
        if self.spec.unit is RecurrenceUnitEnum.PERIOD:
            return day_first_due(self.line, self.spec, self.definition), MonthReading()
        day = next(self._days(self.resolved))
        return day, reading_on(self.resolved, day)


def end_the_old_line(
    template: TransactionTemplate | TransferTemplate, from_place: int,
) -> frozenset[int]:
    """Take *template*'s rows at *from_place* and after out of its line.

    The act of writing a new rhythm, beside the rule's own: the new dates hold those
    places from now on, and :func:`~app.services.line_start.begin_the_line`, called next,
    says which row answers each.  Every row there leaves, in any state and in every scenario,
    two on one date among them, and goes on reading the price series it names.  None of the
    baseline's is paid, since a new rhythm never starts at or before a place paid there.

    Args:
        template: The definition, its rule being rewritten.  Its rows are written through
            the ORM; nothing is flushed here.
        from_place: The place the new rhythm starts at.

    Returns:
        The ids of the rows that left, in every scenario.
    """
    if isinstance(template, TransferTemplate):
        return transfer_service.take_the_places_away(template, from_place=from_place)
    leaving = db.session.query(Transaction).filter(
        Transaction.template_id == template.id,
        Transaction.user_id == template.user_id,
        Transaction.place_in_line >= from_place,
    ).all()
    for row in leaving:
        row.place_in_line = None
    return frozenset(row.id for row in leaving)


__all__ = ["NewRhythm", "end_the_old_line", "is_a_new_rhythm", "rhythm_of"]
