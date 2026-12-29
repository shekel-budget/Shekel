"""A repeat's resolved schedule stated directly, for the tests of what reads one."""

from datetime import date

from app.enums import BusinessDayShiftEnum, PeriodPlacementEnum, RecurrenceUnitEnum
from app.services.recurrence import (
    FIRST_PLACE_IN_LINE,
    NEVER_ENDS,
    Closing,
    DerivedStop,
    EndBound,
    ResolvedRecurrence,
    ResolvedStretch,
    WeekdayReading,
)


def resolved_value(
    *,
    unit: RecurrenceUnitEnum,
    starts_on: date,
    interval_n: int = 1,
    placement: PeriodPlacementEnum = PeriodPlacementEnum.CONTAINING_DATE,
    shift: BusinessDayShiftEnum = BusinessDayShiftEnum.NONE,
    end_bound: EndBound = NEVER_ENDS,
    derived: DerivedStop | None = None,
    nominal_day: int | None = None,
    max_per_month: int | None = None,
    weekday_reading: WeekdayReading | None = None,
    starts_at_place: int = FIRST_PLACE_IN_LINE,
) -> ResolvedRecurrence:
    """Return a two-axis value stated directly, bypassing ``resolve``.

    The engine consumes :class:`~app.services.recurrence.ResolvedRecurrence`,
    and one of its fields has no producer yet: ``resolve`` answers
    ``BusinessDayShiftEnum.NONE`` for the business-day shift.  Stating the
    value here is what lets that be tested before its author exists; the
    shapes ``resolve`` CAN produce are covered by the parallel run against
    every one of them.

    The ``WEEK`` unit was a second such field until plan step R8-b made it
    authorable, and a COUNT bound a third until plan step R7b-3, whose form
    control is its first author.

    Args:
        unit: The cadence unit.
        starts_on: The first occurrence, one meaning for every unit since
            plan step R7c-b -- so a ``PERIOD`` value stated here must
            already be a payday, which ``resolve`` would have normalised it
            onto.
        interval_n: Units between occurrences.
        placement: How an occurrence maps onto a pay period.
        shift: Weekend/holiday adjustment.
        end_bound: The bound the OWNER authored -- when the rule itself says
            it stops.
        derived: A stop the definition did NOT author, from something outside
            the rule (plan step R7d-d).  ``None`` is "nothing outside the rule
            bounds this", which is every definition whose destination is not a
            configured loan.
        nominal_day: The day the rule means when the first occurrence's
            month clamped it.
        max_per_month: The per-month ceiling (plan step salary:R15-a), or
            ``None`` for none.
        weekday_reading: How the first occurrence is read by its weekday
            (plan step R8-c), or ``None`` for its day of the month.
        starts_at_place: The place in the schedule's line the first
            occurrence holds (step#5216).  Defaults to the line's first, the
            only place ``resolve`` answers until the rule stores one.

    Returns:
        The :class:`~app.services.recurrence.ResolvedRecurrence`.
    """
    return ResolvedRecurrence(
        stretches=(ResolvedStretch(
            from_place=starts_at_place,
            interval_n=interval_n,
            unit=unit,
            starts_on=starts_on,
            placement=placement,
            shift=shift,
            nominal_day=nominal_day,
            max_per_month=max_per_month,
            weekday_reading=weekday_reading,
        ),),
        closing=Closing(authored=end_bound, derived=derived),
    )
