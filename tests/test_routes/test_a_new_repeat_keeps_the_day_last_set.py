"""
Shekel Budget App -- a change of how often, its date left alone, keeps the day last set

Step#5216, its task#6754.  $100.00 is due the 25th, and "Feb 10" typed on Feb 16 makes it the
10th: Mar 10, Apr 10.  Feb 25's is still due, since its new day has passed (**ruling#5204**), so
the "Next due" box opens on Feb 25.  Made every 2 months with the box left alone, it went back to
the 25th, because the save read the new repeat's day off the box.  A box left alone states
nothing, so the day is the schedule's own.

**The list is read before each save and graded against every row after it**
(:func:`~tests.test_routes.test_a_date_typed_after_a_new_rhythm._typed`).

Paydays are every second Friday from Nov 28, 2025 (... Feb 6, Feb 20, Mar 6, Mar 20 ...) to
Jul 24, 2026, whose paycheck ends Aug 6.  Every figure is worked by hand.
"""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.enums import RecurrenceUnitEnum
from tests._held_clock import signed_in_on
from tests._recurring_items import recurring_item, row_answering
from tests._test_helpers import rebuild_calendar
from tests.oracles.recurrence_baseline import EVERY_PERIOD, MONTHLY
from tests.test_routes.test_a_change_of_rhythm import _repeats
from tests.test_routes.test_a_date_typed_after_a_new_rhythm import _each, _on, _typed
from tests.test_routes.test_a_line_re_dated import _pay

_EVERY_WEEK = replace(EVERY_PERIOD, unit=RecurrenceUnitEnum.WEEK)
_EVERY_2_MONTHS = replace(MONTHLY, interval_n=2)
_MONTH, _YEAR = RecurrenceUnitEnum.MONTH, RecurrenceUnitEnum.YEAR
_PAYCHECK, _WEEK = RecurrenceUnitEnum.PERIOD, RecurrenceUnitEnum.WEEK

_DEC_25 = date(2025, 12, 25)
_DEC_31 = date(2025, 12, 31)
_JAN_20 = date(2026, 1, 20)
_JAN_25 = date(2026, 1, 25)
_JAN_31 = date(2026, 1, 31)
_FEB_6 = date(2026, 2, 6)
_FEB_13 = date(2026, 2, 13)
_FEB_16 = date(2026, 2, 16)
_FEB_20 = date(2026, 2, 20)
_FEB_23 = date(2026, 2, 23)
_FEB_25 = date(2026, 2, 25)
_FEB_27 = date(2026, 2, 27)
_MAR_3 = date(2026, 3, 3)
_MAR_6 = date(2026, 3, 6)
_MAR_25 = date(2026, 3, 25)
_MAR_30 = date(2026, 3, 30)
_APR_2 = date(2026, 4, 2)
_APR_3 = date(2026, 4, 3)
_APR_30 = date(2026, 4, 30)
_MAY_30 = date(2026, 5, 30)
_MAY_31 = date(2026, 5, 31)
_JUN_2 = date(2026, 6, 2)
_JUN_30 = date(2026, 6, 30)
_JUL_7 = date(2026, 7, 7)
_JUL_31 = date(2026, 7, 31)

_HUNDRED = Decimal("100.00")


@pytest.fixture(name="paydays", autouse=True)
def _paydays(seed_user):
    """Every second Friday, Nov 28, 2025 to Jul 24, 2026."""
    return rebuild_calendar(seed_user["user"].id, date(2025, 11, 28), 18, 14)


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Whose edit form the case is over."""
    return request.param


@pytest.fixture(name="moved_to_the_10th")
def _moved_to_the_10th(auth_client, seed_user, kind):
    """$100.00 on the 25th, January's paid, moved to the 10th on Feb 16, which stays today."""
    bill = recurring_item(seed_user, kind, MONTHLY, _JAN_25, "100.00")
    with signed_in_on(auth_client, _FEB_16):
        _pay(auth_client, row_answering(bill, _JAN_25))
        assert _typed(auth_client, bill, _FEB_16, starts_on="2026-02-10") == _each(
            [_FEB_25, *_on(10, 3, 4, 5, 6, 7)], _HUNDRED,
        )
        yield bill


class TestTheDayIsTheSchedulesOwn:
    """Feb 25's stays due, and what follows is on the day its owner last set."""

    @pytest.mark.parametrize("unit, every, then", [
        (_MONTH, 2, _on(10, 3, 5, 7)),
        (_MONTH, 3, _on(10, 3, 6)),
        (_YEAR, 1, _on(10, 3)),
        # Mar 10 is a Tuesday, and Feb 25 covers February.
        (_WEEK, 1, [_MAR_3 + timedelta(weeks=week) for week in range(23)]),
        # A payday has no day of its own to keep.
        (_PAYCHECK, 1, [_MAR_6 + timedelta(weeks=2 * paid) for paid in range(11)]),
    ])
    def test_the_box_left_alone(self, auth_client, moved_to_the_10th, unit, every, then):
        """$100.00 on Feb 25, then on each date of the new repeat, from March."""
        assert _typed(
            auth_client, moved_to_the_10th, _FEB_16, **_repeats(unit, every),
        ) == _each([_FEB_25, *then], _HUNDRED)

    def test_the_weekday_is_one_a_bill_has(self, auth_client, seed_user, kind):
        """Every 2 months, Feb 25's kept, next Apr 10, a Friday: weekly is Fridays from Apr 3.

        Feb 10, the date Feb 25's would have had, is a Tuesday, and no bill is due on it.
        Feb 25's covers February and March.
        """
        bill = recurring_item(seed_user, kind, _EVERY_2_MONTHS, _DEC_25, "100.00")
        fridays = [_APR_3 + timedelta(weeks=week) for week in range(18)]
        with signed_in_on(auth_client, _FEB_16):
            _pay(auth_client, row_answering(bill, _DEC_25))
            assert _typed(auth_client, bill, _FEB_16, starts_on="2026-02-10") == _each(
                [_FEB_25, *_on(10, 4, 6)], _HUNDRED,
            )

            assert _typed(auth_client, bill, _FEB_16, **_repeats(_WEEK)) == _each(
                [_FEB_25, *fridays], _HUNDRED,
            )

    def test_a_weekly_one_made_monthly(self, auth_client, seed_user, kind):
        """Fridays from Feb 6, none paid, moved to Mondays on Feb 16: monthly is the 16th.

        Feb 6's is kept, and Feb 16's and Feb 23's, due already, cover the rest of February.
        """
        bill = recurring_item(seed_user, kind, _EVERY_WEEK, _FEB_6, "100.00")
        with signed_in_on(auth_client, _FEB_16):
            _typed(auth_client, bill, _FEB_16, starts_on="2026-02-09")

            assert _typed(auth_client, bill, _FEB_16, **_repeats(_MONTH)) == _each(
                [_FEB_6, _FEB_16, _FEB_23, *_on(16, 3, 4, 5, 6, 7)], _HUNDRED,
            )

    def test_changed_twice(self, auth_client, moved_to_the_10th):
        """Every 2 months, then every 3: Mar 10 and Jun 10, still the 10th."""
        _typed(auth_client, moved_to_the_10th, _FEB_16, **_repeats(_MONTH, 2))

        assert _typed(
            auth_client, moved_to_the_10th, _FEB_16, **_repeats(_MONTH, 3),
        ) == _each([_FEB_25, *_on(10, 3, 6)], _HUNDRED)

    def test_the_kept_one_picked_to_start_it(self, auth_client, moved_to_the_10th):
        """Its dot marked: the new repeat starts with Feb 25's, so on the 25th from then."""
        assert _typed(
            auth_client, moved_to_the_10th, _FEB_16, next_due_taken_by="2",
            **_repeats(_MONTH, 2),
        ) == _each(_on(25, 2, 4, 6), _HUNDRED)

    def test_a_weekday_of_the_month(self, auth_client, seed_user, kind):
        """Moved to the second Tuesday, Feb 10's: every 2 months is Mar 10, May 12, Jul 14."""
        bill = recurring_item(seed_user, kind, MONTHLY, _JAN_25, "100.00")
        tuesdays = [date(2026, 3, 10), date(2026, 5, 12), date(2026, 7, 14)]
        with signed_in_on(auth_client, _FEB_16):
            _pay(auth_client, row_answering(bill, _JAN_25))
            _typed(
                auth_client, bill, _FEB_16, starts_on="2026-02-10", repeats_on="from_start",
            )

            assert _typed(auth_client, bill, _FEB_16, **_repeats(_MONTH, 2)) == _each(
                [_FEB_25, *tuesdays], _HUNDRED,
            )

    def test_two_kept(self, auth_client, seed_user, kind):
        """January's unpaid too, so the 25th of both stays: then Mar 10, May 10, Jul 10."""
        bill = recurring_item(seed_user, kind, MONTHLY, _JAN_25, "100.00")
        with signed_in_on(auth_client, _FEB_16):
            _typed(auth_client, bill, _FEB_16, starts_on="2026-02-10")

            assert _typed(auth_client, bill, _FEB_16, **_repeats(_MONTH, 2)) == _each(
                [_JAN_25, _FEB_25, *_on(10, 3, 5, 7)], _HUNDRED,
            )

    def test_moved_to_the_31st(self, auth_client, seed_user, kind):
        """"Mar 31" typed on Apr 2: Mar 25's stays, and every 3 months is on the 31st.

        The date read is Apr 30, which means the 31st.  Apr 30's is this month's and stays
        (**ruling#5684**), then May 31; Aug 31 is past the last paycheck.
        """
        bill = recurring_item(seed_user, kind, MONTHLY, _MAR_25, "100.00")
        with signed_in_on(auth_client, _APR_2):
            assert _typed(auth_client, bill, _APR_2, starts_on="2026-03-31") == _each(
                [_MAR_25, _APR_30, _MAY_31, _JUN_30, _JUL_31], _HUNDRED,
            )

            assert _typed(auth_client, bill, _APR_2, **_repeats(_MONTH, 3)) == _each(
                [_MAR_25, _APR_30, _MAY_31], _HUNDRED,
            )

    def test_never_the_day_of_one_already_paid(self, auth_client, seed_user, kind):
        """The 30th made the 31st on Jun 2, May 30's kept: weekly is Tuesdays, as Jun 30 is.

        Apr 30's, paid, is a date of the new schedule too, and a Thursday.  Jun 30's covers
        June, so the first is Jul 7.
        """
        bill = recurring_item(seed_user, kind, MONTHLY, _MAR_30, "100.00")
        tuesdays = [_JUL_7 + timedelta(weeks=week) for week in range(5)]
        with signed_in_on(auth_client, _JUN_2):
            for day in (_MAR_30, _APR_30):
                _pay(auth_client, row_answering(bill, day))
            assert _typed(
                auth_client, bill, _JUN_2, starts_on="2026-05-31", repeats_on="",
            ) == _each([_MAY_30, _JUN_30, _JUL_31], _HUNDRED)

            assert _typed(auth_client, bill, _JUN_2, **_repeats(_WEEK)) == _each(
                [_MAY_30, _JUN_30, *tuesdays], _HUNDRED,
            )

    def test_one_kept_on_the_31st(self, auth_client, seed_user, kind):
        """Due the 31st, "Jan 10" typed on Jan 20: Jan 31's stays, then Feb 10, Apr 10."""
        bill = recurring_item(seed_user, kind, MONTHLY, _DEC_31, "100.00")
        with signed_in_on(auth_client, _JAN_20):
            _pay(auth_client, row_answering(bill, _DEC_31))
            _typed(auth_client, bill, _JAN_20, starts_on="2026-01-10", repeats_on="")

            assert _typed(auth_client, bill, _JAN_20, **_repeats(_MONTH, 2)) == _each(
                [_JAN_31, *_on(10, 2, 4, 6)], _HUNDRED,
            )


class TestABillOnItsScheduleIsUnchanged:
    """The box shows one of the schedule's own dates, and that is the day it goes on from."""

    def test_every_week_made_monthly(self, auth_client, seed_user, kind):
        """Fridays from Feb 6, two paid, the box on Feb 20: monthly is the 20th, not the 6th.

        Feb 20's and Feb 27's stay due and cover February, so the first is Mar 20.
        """
        bill = recurring_item(seed_user, kind, _EVERY_WEEK, _FEB_6, "100.00")
        with signed_in_on(auth_client, _FEB_16):
            for day in (_FEB_6, _FEB_13):
                _pay(auth_client, row_answering(bill, day))

            assert _typed(auth_client, bill, _FEB_16, **_repeats(_MONTH)) == _each(
                [_FEB_20, _FEB_27, *_on(20, 3, 4, 5, 6, 7)], _HUNDRED,
            )
