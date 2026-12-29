"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_recurrence_occurrence.py``, moved verbatim by ``tools/split``.
"""

from datetime import date

from app.services.pay_calendar import PayCalendar
from app.services.recurrence import ResolvedRecurrence, occurrence_placements, occurrences

from tests._test_helpers import eras_of
from tests.oracles import recurrence_baseline


#: The owner every calendar and spec this package builds names.
_USER_ID = 1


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
    return [
        occurrence.day
        for occurrence in occurrences(resolved, calendar, through=through)
    ]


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
