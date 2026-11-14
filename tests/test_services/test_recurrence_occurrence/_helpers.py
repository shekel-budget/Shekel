"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_recurrence_occurrence.py``, moved verbatim by ``tools/split``.
"""

import functools
from datetime import date

from app.enums import BusinessDayShiftEnum, PeriodPlacementEnum, RecurrenceUnitEnum
from app.services.pay_calendar import PayCalendar
from app.services.recurrence import (
    NEVER_ENDS,
    Closing,
    DerivedStop,
    ResolvedRecurrence,
    WeekdayReading,
    occurrence_placements,
    occurrences,
)
from app.services.recurrence import EndBound

from tests._test_helpers import eras_of
from tests.oracles import recurrence_baseline


#: The owner every calendar and spec this package builds names.
_USER_ID = 1


def resolved_value(
    *,
    unit: RecurrenceUnitEnum,
    starts_on: date,
    interval_n: int = 1,
    offset_periods: int = 0,
    placement: PeriodPlacementEnum = PeriodPlacementEnum.CONTAINING_DATE,
    shift: BusinessDayShiftEnum = BusinessDayShiftEnum.NONE,
    end_bound: EndBound = NEVER_ENDS,
    derived: DerivedStop | None = None,
    nominal_day: int | None = None,
    max_per_month: int | None = None,
    weekday_reading: WeekdayReading | None = None,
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
        offset_periods: Phase within the ``PERIOD`` cycle.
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

    Returns:
        The :class:`~app.services.recurrence.ResolvedRecurrence`.
    """
    return ResolvedRecurrence(
        offset_periods=offset_periods,
        interval_n=interval_n,
        unit=unit,
        starts_on=starts_on,
        placement=placement,
        shift=shift,
        closing=Closing(authored=end_bound, derived=derived),
        nominal_day=nominal_day,
        max_per_month=max_per_month,
        weekday_reading=weekday_reading,
    )


def dates_through(
    resolved: ResolvedRecurrence, calendar: PayCalendar, through: date,
) -> list[date]:
    """Return the rule's occurrence dates through *through*.

    Args:
        resolved: The two-axis value.
        calendar: The owner's schedule.
        through: The last day to generate through.

    Returns:
        The occurrence dates, ascending.
    """
    return list(occurrences(resolved, calendar, through=through))


def placed_indices(
    resolved: ResolvedRecurrence,
    calendar: PayCalendar,
    **kwargs,
) -> list[int]:
    """Return the period indices the rule's placed occurrences land in.

    Args:
        resolved: The two-axis value.
        calendar: The owner's schedule.
        **kwargs: Forwarded to
            :func:`~app.services.recurrence.occurrence_placements`.

    Returns:
        One index per PLACED occurrence, ascending, duplicates kept.
    """
    return [
        placement.period.period_index
        for placement in occurrence_placements(resolved, calendar, **kwargs)
        if placement.period is not None
    ]


def _baseline_schedules() -> tuple[list, list]:
    """Return the baseline's two schedules, biweekly first.

    Returns:
        ``(biweekly periods, long-cadence periods)``.
    """
    return (
        recurrence_baseline.build_schedule(
            recurrence_baseline.SCHEDULE_START,
            recurrence_baseline.SCHEDULE_CADENCE_DAYS,
            recurrence_baseline.SCHEDULE_PERIOD_COUNT,
        ),
        recurrence_baseline.build_schedule(
            recurrence_baseline.SCHEDULE_START,
            recurrence_baseline.LONG_CADENCE_DAYS,
            recurrence_baseline.LONG_CADENCE_PERIOD_COUNT,
        ),
    )


def _empty_calendar() -> PayCalendar:
    """Return the calendar of an owner with no paydays at all.

    It carries a real ``cadence_days``, which plan step C4-d made required:
    this is an owner who HAS a ``budget.pay_schedule`` row and has recorded no
    payday under it -- the state ``pay_period_admin.reset_pay_periods`` passes
    through.  *It carried ``None`` until that step, on plan step C2-b1's rule
    that an absent cadence was legal beside an empty payday set and only there;
    the owner that stood for has no calendar at all now.*  Nothing here reads
    the cadence either way: with no last period there is no projected end for
    it to feed.

    Returns:
        The empty :class:`~app.services.pay_calendar.PayCalendar`.
    """
    return PayCalendar.from_paydays(
        paydays=(), eras=eras_of((), 14), user_id=_USER_ID,
        history_opens_on=None,
    )


def _baseline_calendars(biweekly, long_cadence):
    """Return ``{long_cadence flag: PayCalendar}`` for the two baseline schedules.

    Each calendar states the cadence its schedule was generated at, which plan
    step C2-b2 made an input: a period's last covered day is derived from the
    NEXT payday, and the last one's from the owner's cadence.

    Args:
        biweekly: The 14-day baseline schedule.
        long_cadence: The 90-day baseline schedule.

    Returns:
        The two calendars, keyed by ``RuleShape.long_cadence``.
    """
    return {
        False: recurrence_baseline.build_shape_calendar(
            biweekly, recurrence_baseline.SCHEDULE_CADENCE_DAYS,
        ),
        True: recurrence_baseline.build_shape_calendar(
            long_cadence, recurrence_baseline.LONG_CADENCE_DAYS,
        ),
    }


@functools.cache
def _cached_baseline_calendars() -> dict:
    """Return :func:`_baseline_calendars` built ONCE for the whole module.

    The uncached pair costs two schedule builds per call, which is invisible
    at a handful of call sites and is not at 432: plan step R7c-a's
    walk-agreement class is parametrised over every baseline shape, and
    rebuilding there took the class from seconds to minutes.  Cached rather
    than made a fixture because the value is a pure function of module
    constants -- there is nothing per-test about it.

    The returned calendars are frozen values (``PayCalendar`` is immutable and
    its periods are a tuple), so sharing them across tests cannot leak state.

    Returns:
        ``{long_cadence flag: PayCalendar}``.
    """
    biweekly, long_cadence = _baseline_schedules()
    return _baseline_calendars(biweekly, long_cadence)
