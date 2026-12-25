"""
Shekel Budget App -- a later "Amount effective from" dates the amount and account, not the schedule

Step#5216, its task#6205.  That date also bounded how far back a save worked its schedule out,
so rent made to repeat every paycheck on Dec 10, its amount from Mar 1, left the old
schedule's Jan 1 and Feb 1 due and wrote none of the new one's Jan 9, Jan 23 and Feb 6.  Now
the schedule is worked out from today, and the price and the account wait for the date typed.

The paydays, and the definitions made, are :mod:`tests.test_routes.test_a_change_of_rhythm`'s:
every second Friday from Nov 28, 2025 (Dec 12, Dec 26, Jan 9, Jan 23, Feb 6, Feb 20, Mar 6).
Rent is $1,200.00 on the 1st from Dec 1, today is Dec 10, and December's is paid.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import RecurrenceUnitEnum
from app.extensions import db
from app.models.transfer import Transfer
from tests._test_helpers import rebuild_calendar
from tests.oracles.recurrence_baseline import MONTHLY
from tests.test_routes._notices import LEFT_IN_PLACE
from tests.test_routes.test_a_change_of_rhythm import _made, _repeats, _still_to_pay
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_an_answer_takes_the_whole_edit import (
    _answered,
    _follow,
    _savings,
    _type_over,
)
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _saved
from tests.test_routes.test_card_repeating_row_dated_when_it_came_on import _later
from tests.test_routes.test_card_repeating_row_moved import _reads, _row_of

_DEC_1 = date(2025, 12, 1)
_DEC_10 = date(2025, 12, 10)
_JAN_1 = date(2026, 1, 1)
_JAN_9 = date(2026, 1, 9)
_JAN_23 = date(2026, 1, 23)
_FEB_1 = date(2026, 2, 1)
_FEB_6 = date(2026, 2, 6)
_FEB_20 = date(2026, 2, 20)
_MAR_1 = date(2026, 3, 1)
_MAR_6 = date(2026, 3, 6)

_EVERY_PAYCHECK = RecurrenceUnitEnum.PERIOD


@pytest.fixture(name="paydays", autouse=True)
def _paydays(seed_user):
    """Every second Friday, Nov 28, 2025 to May 29, 2026."""
    return rebuild_calendar(seed_user["user"].id, date(2025, 11, 28), 14, 14)


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Whose edit form the case is over."""
    return request.param


@pytest.fixture(name="holiday_fund")
def _holiday_fund(seed_user):
    """Another savings account, made before a case holds the clock at Dec 10."""
    return _savings(seed_user, "Holiday Fund")


@pytest.fixture(name="rent")
def _rent(auth_client, seed_user, kind, holiday_fund):
    """Rent of $1,200.00 on the 1st from Dec 1, December's paid, today Dec 10."""
    assert holiday_fund
    rent = _made(seed_user, kind, MONTHLY, _DEC_1, "1200.00")
    with _later(auth_client, _DEC_10):
        _pay(auth_client, _row_of(rent, _DEC_1))
        yield rent


_FROM_MAR_1 = {"effective_from": _MAR_1.isoformat()}


def _moved_to(kind, account):
    """What the form posts to pay *account* (a transfer) or pay from it (a bill)."""
    return {"to_account_id" if kind == "transfer" else "account_id": str(account.id)}


def _account_of(row):
    """The account a bill's row is paid from, or a transfer's row pays into."""
    return row.to_account_id if isinstance(row, Transfer) else row.account_id


class TestTheScheduleIsWrittenFromToday:
    """A later "Amount effective from" dates the amount, and leaves no bill of the schedule out."""

    def test_an_amount_from_a_later_date(self, auth_client, rent):
        """Every paycheck, $600.00 from Mar 1: Jan 9, Jan 23, Feb 6, Feb 20, Mar 6.

        Jan 1's and Feb 1's go with the old schedule.
        """
        _saved(
            auth_client, rent, amount="600.00", **_FROM_MAR_1,
            **_repeats(_EVERY_PAYCHECK),
        )

        assert _still_to_pay(rent)[:5] == [_JAN_9, _JAN_23, _FEB_6, _FEB_20, _MAR_6]
        assert _reads(_row_of(rent, _MAR_6), _DEC_10) == Decimal("600.00")

    def test_one_changed_by_hand_before_it_is_asked_about(self, auth_client, rent):
        """February's typed as $1,250.00, then the same save: it asks, and removed, Feb 1 goes."""
        february = _row_of(rent, _FEB_1)
        _type_over(auth_client, february, "1250.00")

        _answered(
            auth_client, rent, _follow(february), amount="600.00", **_FROM_MAR_1,
            **_repeats(_EVERY_PAYCHECK),
        )

        assert _still_to_pay(rent)[:5] == [_JAN_9, _JAN_23, _FEB_6, _FEB_20, _MAR_6]


class TestWhatWaitsForTheDateTyped:
    """The price and the account reach a bill from the date typed, and not before."""

    def test_a_price_asks_nothing_of_a_bill_before_it(self, auth_client, rent):
        """February's typed as $1,250.00, then $1,300.00 from Mar 1: the save asks nothing.

        January's is $1,200.00, February's $1,250.00 and March's $1,300.00.
        """
        _type_over(auth_client, _row_of(rent, _FEB_1), "1250.00")

        _saved(auth_client, rent, amount="1300.00", **_FROM_MAR_1)

        assert [
            _reads(_row_of(rent, day), _DEC_10) for day in (_JAN_1, _FEB_1, _MAR_1)
        ] == [Decimal("1200.00"), Decimal("1250.00"), Decimal("1300.00")]

    def test_an_account_reaches_the_bills_from_its_paycheck_on(
        self, auth_client, rent, kind, holiday_fund,
    ):
        """Moved from Mar 1: Jan 1's and Feb 1's stay, February's typed one unasked.

        Mar 1 is in Feb 20's paycheck, so March's is the first to move.
        """
        before = _account_of(_row_of(rent, _JAN_1))
        _type_over(auth_client, _row_of(rent, _FEB_1), "1250.00")

        _saved(auth_client, rent, **_moved_to(kind, holiday_fund), **_FROM_MAR_1)

        assert [
            _account_of(_row_of(rent, day)) for day in (_JAN_1, _FEB_1, _MAR_1)
        ] == [before, before, holiday_fund.id]


    def test_one_answering_no_date_before_it_is_not_reported(self, auth_client, rent):
        """January's holds no date: a save from Mar 1 does not reach it, and one from today does.

        The notice says an edit could not be applied to it, which is so only once the edit
        takes effect.
        """
        january = _row_of(rent, _JAN_1)
        january.occurs_on = january.place_in_line = None
        db.session.commit()

        assert LEFT_IN_PLACE not in _saved(
            auth_client, rent, amount="1300.00", **_FROM_MAR_1,
        )
        assert LEFT_IN_PLACE in _saved(auth_client, rent, amount="1400.00")


class TestARepeatStoppedFromALaterDate:
    """"Does not repeat" has no date of its own, so the one typed says from when."""

    @pytest.mark.parametrize("kind", ["transfer"], indirect=True)
    def test_the_transfers_before_it_stay(self, auth_client, rent):
        """Stopped on Dec 10 from Mar 1: Jan 1's and Feb 1's are still due, Mar 1's on are not."""
        _saved(auth_client, rent, recurrence_unit="", **_FROM_MAR_1)

        assert _still_to_pay(rent) == [_JAN_1, _FEB_1]
