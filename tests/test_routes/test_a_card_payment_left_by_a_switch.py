"""
Shekel Budget App -- a card payment left from before its repeat was switched is what it was

Step#5218.  A card's payment is sent each payday or on each statement's due date, and the
card's page switches it.  The switch takes off an unpaid one nobody typed an amount on
(step#4601).  One with an amount typed on it is money of its own and stays, on the terms it
was planned under, so it is still the kind it was: the card company takes one planned on a
due date by itself (**ruling#2889**), on that date.  Put in another paycheck, or carried
forward, it moves with its amount.

**The failing control**: each asked how the card's payment repeats NOW.  A statement's
payment overdue at the switch was then recorded as leaving checking on the day of the press.

The card closes on the 5th and falls due on the 27th.  Paydays are Jan 2, Jan 16, Jan 30,
Feb 13, Feb 27 and Mar 13.  $800.00 is bought on the card Jan 3, on the statement due Jan 27, and
$300.00 is typed over the payment left from before the switch.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transfer import Transfer
from app.services.settle_day import recorded_settle_day
from app.services.transfer_legs import transfer_sides
from app.utils.balance_predicates import is_projected
from tests.test_routes._not_in_the_balance import not_in_it
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_a_terms_change_moves_the_payments import _figure
from tests.test_routes.test_an_answer_takes_the_whole_edit import _type_over
from tests.test_routes.test_card_repeating_row_moved import _row_of, _save
from tests.test_routes.test_card_row_with_no_date import _held_at
from tests.test_routes.test_the_card_payment_door import _switch
from tests.test_services.test_card_payment_follows_what_is_owed import (
    _payoff,
    _scheduled,
)
from tests.test_services.test_card_payment_price import _card, _spend

_JAN_3 = date(2026, 1, 3)
_JAN_16 = date(2026, 1, 16)
_JAN_27 = date(2026, 1, 27)
_FEB_2 = date(2026, 2, 2)
_FEB_27 = date(2026, 2, 27)


@pytest.fixture(name="on_feb_2")
def _on_feb_2():
    """Today is Feb 2, inside Jan 30's paycheck, from before anyone signs in."""
    with _held_at(_FEB_2):
        yield


def _switched(client, card, token, left):
    """Type $300.00 over *left*, not in the first balance, and switch *card*'s payment to *token*.

    Asserts it is on the older dates still.  It is read again by its id: a row the switch
    had removed is no longer the session's, and the one held would go on saying it is there.
    """
    left_id = left.id
    _type_over(client, left, "300.00", **not_in_it(left))
    assert _switch(client, card, token).status_code == 302
    db.session.expire_all()
    left = db.session.get(Transfer, left_id)
    assert left is not None and is_projected(left) and not left.is_deleted
    assert left.place_in_line < left.template.recurrence_rule.newest.from_place
    return left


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
        return _switched(auth_client, card, "payoff", row)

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


@pytest.mark.usefixtures("on_feb_2")
class TestAPaydaysPayment:
    """Jan 16's, overdue on Feb 2, when the payment is made on each due date from Feb 27."""

    def test_put_off_it_moves_with_its_amount_and_cancels_nothing(
        self, on_feb_2, auth_client, seed_user, seed_periods,  # pylint: disable=unused-argument
    ):
        """Put in Mar 13's paycheck: its $300.00 goes there, and Feb 27's still asks.

        Cancelled, as a payday's own payment is (**ruling#4910**), its $300.00 would be
        planned nowhere: paid on due dates, Mar 13's paycheck has no payment to take over.

        Pylint: ``unused-argument`` -- *on_feb_2* orders the clock before the sign-in.
        """
        card = _card(seed_user)
        _spend(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        payment = _payoff(seed_user, card)
        row = _switched(auth_client, card, "statement", _row_of(payment, _JAN_16))
        statements = _row_of(payment, _FEB_27)

        response = _save(auth_client, row, pay_period_id=str(seed_periods[5].id))

        assert response.status_code == 200, response.data[:400]
        db.session.expire_all()
        assert is_projected(row)
        assert (row.pay_period_id, _figure(row.id, seed_user)) == (
            seed_periods[5].id, Decimal("300.00"),
        )
        assert is_projected(statements)
        assert statements.pay_period_id == seed_periods[4].id
