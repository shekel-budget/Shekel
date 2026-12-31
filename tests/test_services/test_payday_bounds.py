"""
Shekel Budget App -- which days one paycheck can be put on (step#7747)

``payday_bounds``: a paycheck goes to a day that is still nearer its own usual day than
another paycheck's.  Paydays are every second Friday from Dec 5, 2025, the first six saved:
Dec 5 and 19, Jan 2, 16 and 30, Feb 13.  A day as near to one usual day as to the next is the
later paycheck's, so each can go seven days earlier and six later.  Every date is worked by
hand.
"""

from datetime import date

import pytest

from app.enums import BusinessDayShiftEnum
from app.exceptions import ValidationError
from app.services.pay_calendar import PayCalendar
from app.services.pay_rhythm import Era, FixedDays, Monthly, Rhythm
from app.services.payday_bounds import DaysOpen, days_open_to, reject_day_out_of_reach
from tests._test_helpers import freeze_today

_DEC_5, _DEC_19 = date(2025, 12, 5), date(2025, 12, 19)
_JAN_2, _JAN_16, _JAN_30 = date(2026, 1, 2), date(2026, 1, 16), date(2026, 1, 30)
_FEB_13 = date(2026, 2, 13)

_SAVED = (_DEC_5, _DEC_19, _JAN_2, _JAN_16, _JAN_30, _FEB_13)
_EVERY_TWO_WEEKS = ((_DEC_5, FixedDays(14)),)


def _calendar(paydays=_SAVED, eras=_EVERY_TWO_WEEKS):
    """An owner's calendar: *paydays* saved, each the row of its position."""
    return PayCalendar.from_paydays(
        paydays=list(enumerate(paydays, start=1)),
        eras=tuple(
            Era(effective_from=day, rhythm=Rhythm(
                cadence=cadence, shift=BusinessDayShiftEnum.NONE,
            )) for day, cadence in eras
        ),
        user_id=1, history_opens_on=None,
    )


@pytest.mark.parametrize("payday, days", [
    (_JAN_16, DaysOpen(date(2026, 1, 9), date(2026, 1, 22), _JAN_2, _JAN_30)),
    # The first saved one: the payday before it is planned, and was never saved.
    (_DEC_5, DaysOpen(date(2025, 11, 28), date(2025, 12, 11), date(2025, 11, 21), _DEC_19)),
    # The last: the payday after it is planned.
    (_FEB_13, DaysOpen(date(2026, 2, 6), date(2026, 2, 19), _JAN_30, date(2026, 2, 27))),
])
def test_seven_days_earlier_and_six_later(payday, days):
    """Of a paycheck on its usual day, whatever is on either side of it."""
    assert days_open_to(_calendar(), payday) == days


@pytest.mark.parametrize("now", [date(2026, 1, 9), date(2026, 1, 15), date(2026, 1, 22)])
def test_one_moved_already_has_the_same_days(now):
    """They are counted from its usual day, so it can always be put back."""
    paydays = [now if day == _JAN_16 else day for day in _SAVED]

    assert days_open_to(_calendar(paydays), now) == DaysOpen(
        date(2026, 1, 9), date(2026, 1, 22), _JAN_2, _JAN_30,
    )


def test_one_beside_a_moved_one_stops_before_it():
    """Jan 16's was put on Jan 22, its last day; Jan 30's can go to Jan 23, the next one."""
    paydays = [date(2026, 1, 22) if day == _JAN_16 else day for day in _SAVED]

    assert days_open_to(_calendar(paydays), _JAN_30) == DaysOpen(
        date(2026, 1, 23), date(2026, 2, 5), date(2026, 1, 22), _FEB_13,
    )


def test_a_payday_the_rhythm_does_not_plan_is_never_passed():
    """Jan 12 was recorded between Jan 2 and Jan 16, so Jan 16's cannot go back past it."""
    paydays = sorted([*_SAVED, date(2026, 1, 12)])

    assert days_open_to(_calendar(paydays), _JAN_16).first == date(2026, 1, 13)


def test_the_last_paycheck_before_the_rhythm_changes():
    """Paid each week from Feb 2: Jan 16's is eight days from Jan 24, and Feb 2's nine."""
    calendar = _calendar(
        (_JAN_2, _JAN_16, date(2026, 2, 2)),
        ((_JAN_2, FixedDays(14)), (date(2026, 2, 2), FixedDays(7))),
    )

    assert days_open_to(calendar, _JAN_16) == DaysOpen(
        date(2026, 1, 9), date(2026, 1, 24), _JAN_2, date(2026, 2, 2),
    )


def test_of_one_paid_once_a_month():
    """Feb 1's: Jan 17 is 15 days from it and 16 from Jan 1, Feb 14 is 13, Feb 15 is 14 of each."""
    calendar = _calendar(
        (date(2026, 1, 1), date(2026, 2, 1)), ((date(2026, 1, 1), Monthly(1)),),
    )

    assert days_open_to(calendar, date(2026, 2, 1)) == DaysOpen(
        date(2026, 1, 17), date(2026, 2, 14), date(2026, 1, 1), date(2026, 3, 1),
    )


@pytest.mark.parametrize("now, refusal", [
    (date(2026, 1, 8), "This paycheck can be paid from Jan 9 to Jan 22. "
                       "Before that it would be nearer the Jan 2 paycheck."),
    (date(2026, 1, 23), "This paycheck can be paid from Jan 9 to Jan 22. "
                        "After that it would be nearer the Jan 30 paycheck."),
])
def test_a_day_past_them_is_refused_by_name(monkeypatch, now, refusal):
    """The sentence says how far it can go, and which paycheck is next."""
    freeze_today(monkeypatch, _JAN_16)

    with pytest.raises(ValidationError) as refused:
        reject_day_out_of_reach(_calendar(), _JAN_16, now)

    assert str(refused.value) == refusal


@pytest.mark.parametrize("now", [date(2026, 1, 9), date(2026, 1, 22)])
def test_the_first_and_the_last_day_are_taken(now):
    """Both are days it can be put on."""
    assert reject_day_out_of_reach(_calendar(), _JAN_16, now) is None
