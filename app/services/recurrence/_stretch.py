"""
Shekel Budget App -- One set of a schedule's terms, resolved

A schedule is a line of occurrences, 1st, 2nd, 3rd... (**ruling#5682**), and each of its
occurrences is planned under the terms that stood when it was: how often, which day, which
paycheck pays it (**ruling#5374**, step#5218).  :class:`ResolvedStretch` is one such set of
terms with the places it governs, and
:class:`~app.services.recurrence.ResolvedRecurrence` is the line that holds them all.  Rent
of $1,200.00 on the 25th from Jan 25, its next due typed as Mar 10, is two stretches: the
1st and 2nd on the 25th, and every one from the 3rd on the 10th.

**Enum members rather than ``ref`` table ids**, because nothing persists the value: a
consumer asking "is this monthly" compares ``unit is RecurrenceUnitEnum.MONTH``, not two
integers whose meaning depends on a seed.

Pure: no Flask, no ORM, no clock, no database.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import TYPE_CHECKING

from app.enums import (
    PeriodPlacementEnum,
    RecurrenceUnitEnum,
)
from app.services.pay_calendar import DerivedPeriod, PayCalendar, payday_covering
from app.services.recurrence._frequency import RecurrenceResolutionError
from app.services.recurrence._month_coordinate import (
    MonthCoordinate,
    WeekdayReading,
    _require_weekday_reading_pair,
    month_coordinate,
)
from app.services.recurrence._nominal_day import _require_nominal_day_pair
from app.services.recurrence._row_day import date_row, is_dated_by_a_payday
from app.services.recurrence._spec import (
    FIRST_PLACE_IN_LINE,
    _require_month_ceiling_pair,
)
from app.utils.leftover import EnvelopePaychecks

if TYPE_CHECKING:  # pragma: no cover -- typing only: this module reads no row
    from app.models.recurrence_stretch import RecurrenceStretch


def terms_in_force[Terms: (RecurrenceStretch, ResolvedStretch)](
    stretches: Sequence[Terms], place_in_line: int,
) -> Terms:
    """Return the one of *stretches* that the occurrence at *place_in_line* was planned under.

    **The one statement of which terms a place has** (step#5218), over the stored rows and
    the resolved values alike: the last set that begins at or before it.  It says nothing of
    whether the line still NAMES the place
    (:meth:`ResolvedStretch.names`): a bill paid ahead keeps the terms it was given.

    Args:
        stretches: A line's sets of terms, in the order of the places they govern; never
            empty.
        place_in_line: The occurrence's place.

    Returns:
        That set; the first for a place before them all, whose paychecks were removed.
    """
    in_force = stretches[0]
    for stretch in stretches:
        if stretch.from_place > place_in_line:
            break
        in_force = stretch
    return in_force


@dataclass(frozen=True)
class ResolvedStretch:  # pylint: disable=too-many-instance-attributes
    """What a run of a schedule's occurrences MEANS, on the two axes, against one schedule.

    Pylint: ``too-many-instance-attributes`` (10/7) -- the columns of
    ``budget.recurrence_stretches`` read as one flat value by the walk, the describer and
    the write door, each of which takes most of them; a wrapper round two of them would
    make every reader of ``starts_on`` unwrap an object to ask for a date.

    Attributes:
        from_place: The place in the line that ``starts_on``'s occurrence holds, the first
            these terms govern.  The walk numbers each date it names from here, so what the
            owner did to an occurrence belongs to its place rather than its date
            (step#5216).  At least :data:`FIRST_PLACE_IN_LINE`.
        interval_n: How many *unit*\\ s pass between occurrences.  Always the
            two-axis reading: 3 for Quarterly, 6 for Semi-Annual, the authored
            count for ``Every N Periods``, 1 elsewhere.
        unit: The cadence unit *interval_n* counts.
        starts_on: These terms' FIRST OCCURRENCE (ruling **R-R16**): the
            first date a calendar cadence fires on, and the payday of the
            first paycheck a pay-period cadence bills in.  Occurrences are
            this date plus multiples of *interval_n* units, so its position in
            the cycle IS their phase and none is generated before it.
            **For the card's due dates it is the first day the repeat covers**
            (plan step credit_card:CC-6; :mod:`._resolution`'s docstring): the first
            occurrence is the first due date on or after it, which the card's
            terms decide and can move, so it is worked out on every walk
            rather than stored.  Nothing is generated before it there either.
            **For an envelope it is the payday** whatever day the rule stores
            (:meth:`as_envelopes_in`).
        placement: How an occurrence DATE maps onto the pay period a row lives
            in.  The axis today's Monthly and Monthly First patterns differ on.
        nominal_day: The day the terms MEAN when *starts_on*'s own month was
            too short to hold it -- April has no 31st, so a day-31 rule first
            occurring there carries ``starts_on = 2026-04-30`` and
            ``nominal_day = 31``.  ``None`` when the date holds the day itself,
            which is every rule whose day is 1-28 and every rule that does not
            fire on a day of the month at all.  Presence is the discriminator
            (ruling R-R3), and it is what stops a month-end rule from decaying
            to the 30th forever.  **Read it through :attr:`month_coordinate`**,
            never directly: the day a rule MEANS is the fields taken
            together, and open-coding that join is how a second answer starts.
        max_per_month: The most occurrences any one calendar month admits,
            or ``None`` for no ceiling (plan step salary:R15-a, ruling
            **R-SAL29**, amended 2026-09-13): a month's first N paydays on
            the owner's calendar.  The paycheck walk drops the rest; it is
            refused at construction beside any other unit (ruling#6631), so a
            value here is one the walk can act on.
        weekday_reading: How *starts_on* is read by its WEEKDAY -- "the
            third Tuesday" from the month's start, "the last Friday" from its
            end -- or ``None`` to read it by its day of the month (plan step
            recurrence:R8-c, ruling#2668, ruling#2670).  The week number
            and the weekday come from *starts_on*, so this is the whole of
            what a rule states about them.  Exclusive with *nominal_day* and
            refused at construction where the date does not fit it
            (:func:`~._month_coordinate._require_weekday_reading_pair`).
            **Read it through :attr:`month_coordinate`**, as *nominal_day*.
        through_place: The last place these terms name, or ``None`` for the newest, which
            run on.  An earlier stretch's is the place before the next one's first, or
            where its owner gave the rest up
            (:attr:`~app.models.recurrence_stretch.RecurrenceStretch.until_place`).
    """

    from_place: int
    interval_n: int
    unit: RecurrenceUnitEnum
    starts_on: date
    placement: PeriodPlacementEnum
    nominal_day: int | None
    max_per_month: int | None
    weekday_reading: WeekdayReading | None = None
    through_place: int | None = None

    def __post_init__(self) -> None:
        """Refuse terms whose fields contradict each other.

        The invariants :class:`~app.services.recurrence.RecurrenceSpec` holds, restated on
        the RESOLVED side because this value has writers the spec does not: a test building
        one directly, and any later step that composes one from columns.  The
        ``(starts_on, nominal_day)`` pair, the weekday reading and the per-month ceiling are
        each a value the walk would act on wrongly or not at all.

        **And a place below the line's first** (step#5216): the walk would number
        occurrences 0 or below, places no line holds, and a count bound would admit
        occurrences past its count.  **And a last place before the first** (step#5218):
        terms that name nothing are not terms of the line.

        Raises:
            RecurrenceResolutionError: See :func:`_require_nominal_day_pair`,
                :func:`~._month_coordinate._require_weekday_reading_pair` and
                :func:`_require_month_ceiling_pair`; or a place out of range.
        """
        if self.from_place < FIRST_PLACE_IN_LINE:
            raise RecurrenceResolutionError(
                f"a resolved recurrence starting {self.starts_on} cannot start "
                f"at place {self.from_place} in its line: a line is "
                f"counted from place {FIRST_PLACE_IN_LINE}, so the walk would "
                f"number occurrences no line holds."
            )
        if self.through_place is not None and self.through_place < self.from_place:
            raise RecurrenceResolutionError(
                f"a resolved recurrence starting {self.starts_on} at place "
                f"{self.from_place} cannot stop at place {self.through_place}: it would "
                f"name no occurrence, and a schedule holds no such terms."
            )
        _require_nominal_day_pair(
            self.unit, self.starts_on, self.nominal_day,
            where="a resolved recurrence",
        )
        _require_weekday_reading_pair(
            self.unit, self.starts_on, self.nominal_day, self.weekday_reading,
            where="a resolved recurrence",
        )
        _require_month_ceiling_pair(
            self.unit, self.max_per_month, where="a resolved recurrence",
        )

    def names(self, place_in_line: int) -> bool:
        """Return whether *place_in_line* is one these terms govern.

        Args:
            place_in_line: The place.

        Returns:
            ``True`` from :attr:`from_place` through :attr:`through_place`.
        """
        return self.from_place <= place_in_line and (
            self.through_place is None or place_in_line <= self.through_place
        )

    @property
    def month_coordinate(self) -> MonthCoordinate | None:
        """Return the day of each month these terms land on.

        :func:`~._month_coordinate.month_coordinate` over this value's own
        fields -- see it for why the join has one implementation.  The
        occurrence walk walks it and the describer words it, each dispatching
        on its SHAPE (plan step recurrence:R8-c, plan ledger row **D29**).

        Returns:
            A day of the month, the nth weekday or the last weekday, or
            ``None`` for a unit with no month coordinate.
        """
        return month_coordinate(
            self.unit, self.starts_on, self.nominal_day, self.weekday_reading,
        )

    @property
    def day_of_month(self) -> int | None:
        """Return the one day of the month these terms fire on, if they have one.

        :attr:`month_coordinate`'s
        :attr:`~._month_coordinate.MonthCoordinate.day_of_month`: the meant
        day for terms read by their day of the month, and ``None`` both for a
        weekday rule, whose day moves from month to month, and for a unit with
        no month coordinate.  **A reader that must tell those two apart asks
        :attr:`month_coordinate`**; this answers the narrower question "is
        there one fixed day", which the describer's "first paycheck" collapse
        asks.

        **The UNIT decides, not the (unit, placement) pair**, and the
        difference is not an oversight.  ``fires_on_day_of_month`` answers
        whether a generated ROW is dated from that day, which is a
        different question: a MONTH rule funded from a month's FIRST
        paycheck still fires on a day of the month, and the describer names
        it -- "Monthly (day 15, first paycheck)" -- suppressing only day 1,
        which "first paycheck" already implies.  Asked through
        :func:`has_day_of_month_coordinate`, so a producer that has to make
        the same distinction has a name to reach for; see that function for
        the two wrong-money defects that came of reaching for the other one.

        Returns:
            The day 1-31, month-end clamped per month by the walk itself, or ``None``.
        """
        coordinate = self.month_coordinate
        if coordinate is None:
            return None
        return coordinate.day_of_month

    def day_off_a_card(self, occurrence: date, period: DerivedPeriod) -> date:
        """Return the day these terms give a row, before any card dates it later.

        :func:`~app.services.recurrence.compute_due_date`'s answer for terms no rule
        stores yet.

        Args:
            occurrence: The date the row answers.
            period: The paycheck it is dated in.

        Returns:
            The day.
        """
        return date_row(
            occurrence, period, unit=self.unit, placement=self.placement,
        )

    @property
    def dated_by_a_payday(self) -> bool:
        """Whether these terms date a row by the paycheck it is in.

        :func:`~._row_day.is_dated_by_a_payday`'s answer.
        """
        return is_dated_by_a_payday(self.unit, self.placement)

    def as_envelopes_in(
        self, envelopes: EnvelopePaychecks, calendar: PayCalendar,
    ) -> ResolvedStretch:
        """Return these terms for a definition that is an envelope in *envelopes*' paychecks.

        See :meth:`~app.services.recurrence.ResolvedRecurrence.as_envelopes_in`.

        Args:
            envelopes: For each paycheck, whether the row there is an envelope.
            calendar: The calendar these were resolved on.

        Returns:
            The terms, starting on their payday where the first is an envelope.
        """
        if self.unit is not RecurrenceUnitEnum.PERIOD:
            return self
        payday = payday_covering(calendar, self.starts_on)
        return replace(self, starts_on=payday) if envelopes.on(payday) else self


__all__ = ["ResolvedStretch", "terms_in_force"]
