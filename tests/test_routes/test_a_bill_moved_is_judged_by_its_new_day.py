"""
Shekel Budget App -- a bill its schedule moved is left over, or not, by the day it moved to

Step#5216, its task#6412, found by the card's adversarial review.  An edit removes an unpaid bill
only from a paycheck it can still fill, never one left over from a paycheck that has ended
(**ruling#4960**), and the row saves the day that says which (``first_due_on``).  Moving a bill's
due date moves the row it has (**ruling#5682**), and the saved day stayed on the day it left:

* moved later, the bill could not be stopped or replaced once the paycheck of its OLD day ended;
* moved earlier and gone overdue, it was dropped by the next edit while it was still owed.

Paydays are every second Friday from Nov 28, 2025 to Jul 24, 2026.  Every case is over a bill and
a transfer to savings.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import PeriodPlacementEnum, RecurrenceUnitEnum
from app.extensions import db
from tests._card_terms import a_visa
from tests._definition_edits import save_edit
from tests._empty import EMPTY_LIST
from tests._held_clock import signed_in_on
from tests._recurring_items import fund_from, recurring_item, row_answering
from tests._test_helpers import rebuild_calendar
from tests.oracles.recurrence_baseline import EVERY_PERIOD, MONTHLY
from tests.test_routes.test_a_change_of_rhythm import _repeats
from tests.test_routes.test_a_date_typed_after_a_new_rhythm import _to_pay, _typed
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_a_pay_rebuild_keeps_each_bill import _rebuild
from tests.test_routes.test_an_end_before_the_current_dates import _ended, _ends

_JAN_1 = date(2026, 1, 1)
_JAN_20 = date(2026, 1, 20)
_FEB_10 = date(2026, 2, 10)
_FEB_16 = date(2026, 2, 16)
_FEB_20 = date(2026, 2, 20)
_FEB_25 = date(2026, 2, 25)
_FEB_28 = date(2026, 2, 28)
_MAR_2 = date(2026, 3, 2)
_MAR_6 = date(2026, 3, 6)
_MAR_10 = date(2026, 3, 10)
_MAR_28 = date(2026, 3, 28)

_RENT = Decimal("1200.00")
_HUNDRED = Decimal("100.00")


@pytest.fixture(name="paydays", autouse=True)
def _paydays(seed_user):
    """Every second Friday, Nov 28, 2025 to Jul 24, 2026."""
    return rebuild_calendar(seed_user["user"].id, date(2025, 11, 28), 18, 14)


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Whose edit form the case is over."""
    return request.param


class TestABillMovedLater:
    """Rent, $1,200.00 on the 1st, Jan 1 paid; on Jan 20 its next is typed as due Feb 28.

    February's moves from Feb 1, in the paycheck that ends Feb 5, to Feb 28, and March's from
    Mar 1, in the one that ends Mar 5, to Mar 28.
    """

    @pytest.fixture(name="rent")
    def _rent(self, auth_client, seed_user, kind):
        """The rent, moved."""
        rent = recurring_item(seed_user, kind, MONTHLY, _JAN_1, "1200.00")
        with signed_in_on(auth_client, _JAN_20):
            _pay(auth_client, row_answering(rent, _JAN_1))
            save_edit(auth_client, rent, starts_on="2026-02-28")
            assert _to_pay(rent, _JAN_20)[:2] == [(_FEB_28, _RENT), (_MAR_28, _RENT)]
        return rent

    def test_an_end_stops_it(self, auth_client, rent):
        """Feb 28 paid, and on Mar 10 "ends Mar 15": nothing is left, and the list says so."""
        with signed_in_on(auth_client, _MAR_10):
            _pay(auth_client, row_answering(rent, _FEB_28))

            assert _ended(auth_client, rent, _MAR_10, **_ends(date(2026, 3, 15))) == EMPTY_LIST

    def test_a_number_of_times_stops_it(self, auth_client, rent):
        """On Feb 10, once in all: January's was that one."""
        with signed_in_on(auth_client, _FEB_10):
            assert _ended(
                auth_client, rent, _FEB_10,
                recurrence_end_mode="after_occurrences", max_occurrences="1",
            ) == EMPTY_LIST

    def test_a_new_repeat_takes_its_place(self, auth_client, rent):
        """On Feb 10, $600.00 every paycheck from Feb 20: Feb 28's $1,200.00 goes."""
        with signed_in_on(auth_client, _FEB_10):
            left = _typed(
                auth_client, rent, _FEB_10, amount="600.00", starts_on="2026-02-20",
                next_due_taken_by="2", **_repeats(RecurrenceUnitEnum.PERIOD),
            )

        assert left[:2] == [(_FEB_20, Decimal("600.00")), (_MAR_6, Decimal("600.00"))]
        assert {amount for _day, amount in left} == {Decimal("600.00")}


class TestABillMovedEarlier:
    """$100.00 on the 25th, Feb 25 paid; on Mar 2 its next is typed as due Mar 10."""

    def test_one_gone_overdue_is_still_owed(self, auth_client, seed_user, kind):
        """On Mar 21, "ends Mar 5": Mar 10's paycheck ended Mar 19, so it stays due.

        Mar 25, the day it left, is in the paycheck still open, and by that day it was dropped.
        """
        bill = recurring_item(seed_user, kind, MONTHLY, _FEB_25, "100.00")
        with signed_in_on(auth_client, _MAR_2):
            _pay(auth_client, row_answering(bill, _FEB_25))
            save_edit(auth_client, bill, starts_on="2026-03-10")

        with signed_in_on(auth_client, date(2026, 3, 21)):
            assert _ended(
                auth_client, bill, date(2026, 3, 21), **_ends(date(2026, 3, 5)),
            ) == [(_MAR_10, _HUNDRED)]


def test_one_funded_from_the_paycheck_after_it(auth_client, seed_user, kind):
    """$100.00 on the 25th, paid from the next paycheck: Feb 25's, from Mar 6's, moves to Mar 2.

    On Mar 10 "ends Feb 27".  Mar 2 is in a paycheck that has ended, but Mar 6's pays it and is
    still open, so the bill goes.
    """
    bill = recurring_item(seed_user, kind, MONTHLY, date(2026, 1, 25), "100.00")
    fund_from(bill, PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER)
    with signed_in_on(auth_client, _FEB_16):
        _pay(auth_client, row_answering(bill, date(2026, 1, 25)))
        save_edit(auth_client, bill, starts_on="2026-03-02", next_due_taken_by="2")
        moved = row_answering(bill, _MAR_2)
        assert (moved.pay_period.start_date, moved.due_date) == (_MAR_6, _MAR_6)

    with signed_in_on(auth_client, _MAR_10):
        assert _ended(auth_client, bill, _MAR_10, **_ends(date(2026, 2, 27))) == EMPTY_LIST


def test_a_rebuilt_payday_moves_it_too(auth_client, seed_user, kind):
    """$100.00 every paycheck, Mar 6's payday now Mar 9; on Mar 10 "ends Mar 8".

    Mar 6 is then in the paycheck before, over by Mar 10.  Mar 9's is not, so the bill goes.
    """
    bill = recurring_item(seed_user, kind, EVERY_PERIOD, _FEB_20, "100.00")
    with signed_in_on(auth_client, _FEB_25):
        _pay(auth_client, row_answering(bill, _FEB_20))
        _rebuild(auth_client, date(2026, 3, 9), num_periods="10")
        assert _to_pay(bill, _FEB_25)[0] == (date(2026, 3, 9), _HUNDRED)

    with signed_in_on(auth_client, _MAR_10):
        assert _ended(auth_client, bill, _MAR_10, **_ends(date(2026, 3, 8))) == EMPTY_LIST


def test_a_bill_leaving_its_card_keeps_the_day_it_was_moved_to(auth_client, seed_user):
    """On a card, Feb 25's typed as due Feb 28, then the next as due Apr 20; then off the card.

    Feb 28's and Mar 28's are due on days of their own.  The days the 25th gave them are not
    theirs any more.
    """
    card = a_visa(seed_user)
    bill = recurring_item(seed_user, "bill", MONTHLY, _FEB_25, "100.00")
    with signed_in_on(auth_client, _FEB_16):
        save_edit(auth_client, bill, account_id=str(card.id))
        save_edit(auth_client, bill, starts_on="2026-02-28")
        save_edit(auth_client, bill, starts_on="2026-04-20", next_due_taken_by="3")
        left = [_FEB_28, _MAR_28, date(2026, 4, 20)]
        assert [day for day, _amount in _to_pay(bill, _FEB_16)][:3] == left

        save_edit(auth_client, bill, account_id=str(seed_user["account"].id))

        db.session.expire_all()
        assert [row_answering(bill, day).due_date for day in left] == left
