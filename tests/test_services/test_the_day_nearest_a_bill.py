"""
Shekel Budget App -- the date nearest a bill's that falls on a day its owner typed

:func:`~app.services.line_places.day_nearest` (step#5216, its task#6413): what "the 10th" means
for a bill due Apr 1, whichever month the 10th was typed in.  The pages are graded in
``tests/test_routes/test_a_date_gone_by_keeps_the_month.py``; these are the days its calendar
does not reach.  Each date is read off a calendar by hand.
"""

from datetime import date

import pytest

from app.enums import BusinessDayShiftEnum, PeriodPlacementEnum, RecurrenceUnitEnum
from app.services.line_places import day_nearest
from app.services.recurrence import (
    FIRST_PLACE_IN_LINE,
    NEVER_ENDS,
    Closing,
    ResolvedRecurrence,
    WeekdayReading,
)

_MONTH = RecurrenceUnitEnum.MONTH
_WEEK = RecurrenceUnitEnum.WEEK
_YEAR = RecurrenceUnitEnum.YEAR


def _every(unit, typed, reading=None):
    """The repeat every 1 *unit* from the day *typed*, read by its weekday as *reading*."""
    return ResolvedRecurrence(
        unit=unit, interval_n=1, offset_periods=0,
        starts_on=typed, starts_at_place=FIRST_PLACE_IN_LINE,
        placement=PeriodPlacementEnum.CONTAINING_DATE, shift=BusinessDayShiftEnum.NONE,
        closing=Closing(authored=NEVER_ENDS),
        nominal_day=None, max_per_month=None, weekday_reading=reading,
    )


@pytest.mark.parametrize("unit, typed, bill, nearest", [
    # A month's own day, held to its length, and never the nearer one in the month beside it.
    (_MONTH, date(2026, 1, 31), date(2026, 4, 1), date(2026, 4, 30)),
    (_MONTH, date(2028, 1, 31), date(2028, 2, 5), date(2028, 2, 29)),
    (_MONTH, date(2026, 1, 1), date(2026, 12, 31), date(2026, 12, 1)),
    # Yearly: the nearest of the year before, the year and the year after.
    (_YEAR, date(2024, 12, 20), date(2026, 1, 5), date(2025, 12, 20)),
    (_YEAR, date(2026, 1, 5), date(2026, 12, 20), date(2027, 1, 5)),
    (_YEAR, date(2020, 7, 1), date(2026, 6, 1), date(2026, 7, 1)),
    # Feb 29 in a year without one.
    (_YEAR, date(2028, 2, 29), date(2027, 3, 1), date(2027, 2, 28)),
    # Friday, Mar 6, 2026: three days either side at most, and itself.
    (_WEEK, date(2026, 1, 5), date(2026, 3, 6), date(2026, 3, 9)),
    (_WEEK, date(2026, 1, 6), date(2026, 3, 6), date(2026, 3, 3)),
    (_WEEK, date(2026, 1, 9), date(2026, 3, 6), date(2026, 3, 6)),
])
def test_the_nearest(unit, typed, bill, nearest):
    """*bill*'s new date once *typed*, a day long gone by, says its day."""
    assert day_nearest(_every(unit, typed), bill) == nearest


@pytest.mark.parametrize("reading, nearest", [
    (WeekdayReading.FROM_START, date(2026, 5, 22)),
    (WeekdayReading.FROM_END, date(2026, 5, 29)),
])
def test_read_by_its_weekday(reading, nearest):
    """Feb 27, 2026 is the fourth Friday and the last: May's are the 22nd and the 29th."""
    typed = _every(_MONTH, date(2026, 2, 27), reading)

    assert day_nearest(typed, date(2026, 5, 1)) == nearest


@pytest.mark.parametrize("unit", [
    RecurrenceUnitEnum.PERIOD, RecurrenceUnitEnum.DUE_DATE,
])
def test_a_repeat_with_no_day_of_its_own(unit):
    """Paydays and a card's due dates."""
    typed = _every(unit, date(2026, 1, 9))

    assert day_nearest(typed, date(2026, 3, 6)) is None
