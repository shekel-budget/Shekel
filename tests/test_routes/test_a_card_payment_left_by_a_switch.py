"""
Shekel Budget App -- a card payment left from before its repeat was switched is what it was

Step#5218.  A card's payment is sent each payday or on each statement's due date, and the
card's page switches it.  One still unpaid from before the switch keeps the terms it was
planned under, so it is still the kind it was: the card company takes one planned on a due
date by itself (**ruling#2889**), and one planned for a paycheck is that paycheck's, which a
move to a later one cancels (**ruling#4910**).

**The failing control**: each asked how the card's payment repeats NOW.  A statement's
payment overdue at the switch was then recorded as leaving checking on the day of the press,
and one between a payoff row and the paycheck it was put off to was cancelled with it.

The card closes on the 5th and falls due on the 27th.  Paydays are Jan 2, Jan 16, Jan 30,
Feb 13 and Feb 27.  $800.00 is bought on the card Jan 3, on the statement due Jan 27.
"""

from datetime import date

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.services.settle_day import recorded_settle_day
from app.services.transfer_legs import transfer_sides
from app.utils.balance_predicates import is_projected
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_card_repeating_row_moved import _row_of, _save
from tests.test_routes.test_card_row_with_no_date import _held_at
from tests.test_routes.test_the_card_payment_door import _switch
from tests.test_services.test_card_payment_follows_what_is_owed import (
    _payoff,
    _scheduled,
)
from tests.test_services.test_card_payment_price import _card, _spend

_JAN_2 = date(2026, 1, 2)
_JAN_3 = date(2026, 1, 3)
_JAN_22 = date(2026, 1, 22)
_JAN_27 = date(2026, 1, 27)
_JAN_30 = date(2026, 1, 30)
_FEB_2 = date(2026, 2, 2)


@pytest.fixture(name="on_feb_2")
def _on_feb_2():
    """Today is Feb 2, inside Jan 30's paycheck, from before anyone signs in."""
    with _held_at(_FEB_2):
        yield


@pytest.fixture(name="on_jan_22")
def _on_jan_22():
    """Today is Jan 22, inside Jan 16's paycheck, from before anyone signs in."""
    with _held_at(_JAN_22):
        yield


def _switched(client, card, token, left):
    """Switch *card*'s payment to *token*, and assert *left* is on the older dates still."""
    assert _switch(client, card, token).status_code == 302
    db.session.expire_all()
    assert is_projected(left) and not left.is_deleted
    assert left.place_in_line < left.template.recurrence_rule.newest.from_place


@pytest.mark.usefixtures("on_feb_2")
class TestAStatementsPayment:
    """Jan 27's, overdue on Feb 2, when the payment is made each payday from Jan 30."""

    @pytest.fixture(name="overdue")
    def _overdue(self, on_feb_2, auth_client, seed_user, seed_periods):  # pylint: disable=unused-argument
        """Jan 27's payment, left by the switch.

        Pylint: ``unused-argument`` -- *on_feb_2* orders the clock before the sign-in.
        """
        card = _card(seed_user)
        _spend(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        row = _row_of(_scheduled(seed_user, card), _JAN_27)
        _switched(auth_client, card, "payoff", row)
        return row

    def test_paid_is_the_day_the_card_company_took_it(self, auth_client, overdue):
        """Paid on Feb 2: it left checking on Jan 27, its due date."""
        _pay(auth_client, overdue)

        db.session.expire_all()
        assert [
            recorded_settle_day(leg.record).day for leg in transfer_sides(overdue)
        ] == [_JAN_27, _JAN_27]

    def test_carried_forward_it_moves(self, auth_client, overdue, seed_periods):
        """It pays its own statement, so it goes to Jan 30's paycheck, dated today."""
        response = auth_client.post(
            f"/pay-periods/{seed_periods[1].id}/carry-forward", data={},
        )
        assert response.status_code < 400, response.data[:400]

        db.session.expire_all()
        assert is_projected(overdue)
        assert (overdue.pay_period_id, overdue.due_date) == (seed_periods[2].id, _FEB_2)


@pytest.mark.usefixtures("on_jan_22")
class TestAPayoffRow:
    """Jan 2's, unpaid on Jan 22, when the payment is made on each due date from Jan 27."""

    def test_put_off_it_cancels_no_statements_payment(
        self, on_jan_22, auth_client, seed_user, seed_periods,  # pylint: disable=unused-argument
    ):
        """Moved to Jan 30's paycheck: Jan 2's is cancelled, and Jan 27's still asks.

        Pylint: ``unused-argument`` -- *on_jan_22* orders the clock before the sign-in.
        """
        card = _card(seed_user)
        _spend(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        payment = _payoff(seed_user, card)
        row = _row_of(payment, _JAN_2)
        _switched(auth_client, card, "statement", row)
        statements = _row_of(payment, _JAN_27)

        response = _save(auth_client, row, pay_period_id=str(seed_periods[2].id))

        assert response.status_code == 200, response.data[:400]
        db.session.expire_all()
        assert row.status_id == ref_cache.status_id(StatusEnum.CANCELLED)
        assert row.pay_period_id == seed_periods[0].id
        assert is_projected(statements)
