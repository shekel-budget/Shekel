"""
Shekel Budget App -- what each kind of item's page says a deleted month comes back at

Step#5217, its task#7229.  The amount beside "Bring it back" is what the month's own row would be
(:func:`~app.services.balance_at.cash_if_planned`), by whichever rule prices the item: a loan's
payment is its installment and a paycheck its take-home pay, neither of which the item states.  A
card works out its own payment from what it owes, so one not planned has no figure, and the page
says so.

Paydays are every second Friday from Jan 2, 2026, and today is Jan 22.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.services import recurrence_engine, transfer_recurrence
from app.utils.money import money_text
from tests._card_payments import payday_payoff
from tests._card_terms import a_visa
from tests._definition_edits import delete_by_its_popover
from tests._held_clock import held_at, signed_in_on
from tests._recurring_items import row_answering, schedule_of
from tests._test_helpers import (
    make_income_template,
    make_loan_payment_template,
    make_salary_profile,
    month_brought_back,
    resolved_amount,
    state_template_price,
)
from tests._typed_balances import true_up_card
from tests.test_routes.test_a_loans_start_keeps_each_place import _loan
from tests.test_routes.test_card_repeating_row_dated_when_it_came_on import (
    _EVERY_PAYCHECK,
    _JAN_16,
    _JAN_22,
    _JAN_28,
    _JAN_30,
    _edit,
    _set_up,
)
from tests.test_routes.test_the_deleted_months_list import _list_on, _listed

#: The day the card's balance is typed for, and the new price starts.
_JAN_20 = date(2026, 1, 20)


@pytest.fixture(name="on_jan_22", autouse=True)
def _on_jan_22(request):
    """Today is Jan 22, inside Jan 16's paycheck."""
    request.getfixturevalue("seed_periods")
    with held_at(_JAN_22):
        yield


def test_a_loans_payment(auth_client, seed_user):
    """$200,000.00 at 5% over 360 months is $1,073.64 a month: Mar 1's is offered at that."""
    payment = make_loan_payment_template(
        db.session, seed_user, _loan(seed_user, date(2025, 12, 10)),
    )
    transfer_recurrence.generate_for_template(
        payment, schedule_of(payment.user_id), seed_user["scenario"].id,
    )
    db.session.commit()
    march = date(2026, 3, 1)
    delete_by_its_popover(auth_client, row_answering(payment, march))

    assert _listed(auth_client, payment).shown == [("Mar 1, 2026", "$1,073.64")]


def test_a_paycheck(auth_client, seed_user):
    """What the job's Jan 30 paycheck takes home, and not the $1.00 the item once stated."""
    paycheck = make_income_template(db.session, seed_user, "1.00")
    make_salary_profile(seed_user, db.session).template_id = paycheck.id
    recurrence_engine.generate_for_template(
        paycheck, schedule_of(paycheck.user_id), seed_user["scenario"].id,
    )
    db.session.commit()
    takes_home = resolved_amount(row_answering(paycheck, _JAN_30))
    assert takes_home > 1
    delete_by_its_popover(auth_client, row_answering(paycheck, _JAN_30))

    assert _listed(auth_client, paycheck).shown == [
        ("Jan 30, 2026", money_text(takes_home)),
    ]

    month_brought_back(paycheck, _JAN_30)
    assert resolved_amount(row_answering(paycheck, _JAN_30)) == takes_home


def test_a_cards_own_payment(auth_client, seed_user):
    """Its card works it out once it is planned: the line says so, and it comes back."""
    card = a_visa(seed_user)
    payoff = payday_payoff(seed_user, card)
    db.session.commit()
    true_up_card(card, "300.00", date(2026, 1, 20))
    delete_by_its_popover(auth_client, row_answering(payoff, _JAN_30))

    (line,) = _listed(auth_client, payoff).lines
    assert (line.day, line.amount) == ("Jan 30, 2026", "Your card works it out")

    assert auth_client.post(line.door).status_code == 200
    assert row_answering(payoff, _JAN_30)


def test_a_bill_that_was_on_a_card(auth_client, seed_user):
    """Listed on the day it was due there: Jan 16's, on a card from Jan 22, was due Jan 22."""
    card = a_visa(seed_user)
    db.session.commit()
    bill = _set_up(auth_client, seed_user, card, _EVERY_PAYCHECK)
    assert row_answering(bill, _JAN_16).due_date == _JAN_22
    delete_by_its_popover(auth_client, row_answering(bill, _JAN_16))

    assert _listed(auth_client, bill).shown == [("Jan 22, 2026", "$100.00")]


def test_a_bill_on_a_card_since(auth_client, seed_user):
    """Listed on the day it was due, and the press says the day it is due now.

    $100.00 due Jan 16 on checking, deleted, and its item moved to a card whose balance is typed
    for Jan 20: back on Jan 28 it is due that day, or the card would take it for paid.
    """
    card = a_visa(seed_user)
    db.session.commit()
    true_up_card(card, "0.00", date(2026, 1, 20))
    bill = _set_up(auth_client, seed_user, seed_user["account"], _EVERY_PAYCHECK)
    delete_by_its_popover(auth_client, row_answering(bill, _JAN_16))
    _edit(auth_client, bill, account_id=str(card.id))
    with signed_in_on(auth_client, _JAN_28):
        (line,) = _listed(auth_client, bill).lines
        assert (line.day, line.amount) == ("Jan 16, 2026", "$100.00")

        answer = auth_client.post(line.door)

    assert _list_on(answer.data.decode()) == (
        "Jan 16, 2026 is back, due Jan 28, 2026.", [],
    )
    db.session.expire_all()
    assert row_answering(bill, _JAN_16).due_date == _JAN_28


def test_a_bill_on_a_card_since_with_a_new_price(auth_client, seed_user):
    """Offered at its own day's price, which is what its row costs once back.

    $100.00 due Jan 16 on checking, deleted, and the item $120.00 from Jan 20.  Its item is on
    a card whose balance is typed for Jan 20, so on Jan 28 it comes back due that day.  A card
    dates a bill later without changing what it costs (a Decision on step#5218), so the row is
    Jan 16's $100.00, and the page offers it at that.
    """
    card = a_visa(seed_user)
    db.session.commit()
    true_up_card(card, "0.00", _JAN_20)
    bill = _set_up(auth_client, seed_user, seed_user["account"], _EVERY_PAYCHECK)
    delete_by_its_popover(auth_client, row_answering(bill, _JAN_16))
    state_template_price(bill, Decimal("120.00"), effective_on=_JAN_20)
    db.session.commit()
    _edit(auth_client, bill, account_id=str(card.id))
    with signed_in_on(auth_client, _JAN_28):
        (line,) = _listed(auth_client, bill).lines
        offered = line.amount
        assert auth_client.post(line.door).status_code == 200

    db.session.expire_all()
    row = row_answering(bill, _JAN_16)
    assert row.due_date == _JAN_28
    assert (offered, resolved_amount(row)) == ("$100.00", Decimal("100.00"))
