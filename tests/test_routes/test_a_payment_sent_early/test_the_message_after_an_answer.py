"""step#7758: the short message after Paid has no Undo once he has said No to its question.

Marking a payment Paid can ask whether a balance he typed already had its money.  A No is kept
when the payment is undone, since it is true of the money and not of the press.  Pressed by
mistake and taken back by the message, it would stand: Paid would not ask again, and $250.00
would be recorded where $600.00 was sent.  So a press that says No has no Undo, and the answer
is changed in the payment's own window.

A Yes goes with the payment it made, and a No kept from before stays where it was, so there the
Undo leaves every stored fact as it was.

Three questions can be asked (each graded in its own file): whether a card's lower balance was
this payment, whether an extra payment is in the card's balance, and whether what an account
was opened with had the money.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from tests._act_said import Message, said_by, stored, undo
from tests._card_charges import groceries_envelope, swipe_card
from tests._card_payments import one_off_payment, payday_payoff
from tests._cards import tick_the_purchases
from tests._form_controls import press
from tests._recurring_items import row_answering
from tests._test_helpers import create_account_via_service, create_transfer
from tests._typed_balances import true_up_card

from .test_paid_asks_what_the_card_was_lowered_by import _choice, _said

_JAN_5, _JAN_16, _JAN_20 = date(2026, 1, 5), date(2026, 1, 16), date(2026, 1, 20)
_JAN_28, _JAN_30 = date(2026, 1, 28), date(2026, 1, 30)

#: Each question: the fixture that asks it, and the field its answer is in.
_ASKED = pytest.mark.parametrize(("asks", "field"), (
    ("a lower balance", "balance_answer"),
    ("an extra payment", "balance_answer"),
    ("an opening", "opening_answer_to"),
    ("an opening it leaves", "opening_answer_from"),
))


@pytest.fixture(name="asked")
def _asked(request, asks):
    """The payment that asks *asks*."""
    return request.getfixturevalue(asks.replace(" ", "_"))


@pytest.fixture(name="a_lower_balance")
def _a_lower_balance(request, payment):
    """The example's: $600.00 sent, and the card's balance typed $600.00 lower than recorded."""
    request.getfixturevalue("ticked")
    return payment


@pytest.fixture(name="an_extra_payment")
def _an_extra_payment(seed_user, seed_periods, card):
    """$200.00 planned for the day $800.00 is typed for the card."""
    extra = one_off_payment(seed_user, card, seed_periods[1], "200.00", _JAN_28)
    true_up_card(card, "800.00", _JAN_28)
    return extra


@pytest.fixture(name="savings")
def _savings(seed_user):
    """Savings, opened with $1,000.00 on Jan 16."""
    return create_account_via_service(
        seed_user, db.session, "Savings", "Savings", Decimal("1000.00"), _JAN_16,
    )


def _moved_that_day(seed_user, seed_periods, leaves, reaches):
    """$200.00 planned from one account to the other for Jan 16."""
    transfer = create_transfer(
        seed_user, leaves, reaches, seed_periods[1], amount=Decimal("200.00"),
        due_date=_JAN_16, name="By hand",
    )
    db.session.commit()
    return transfer


@pytest.fixture(name="an_opening")
def _an_opening(seed_user, seed_periods, savings):
    """Into savings on the day it was opened."""
    return _moved_that_day(seed_user, seed_periods, seed_user["account"], savings)


@pytest.fixture(name="an_opening_it_leaves")
def _an_opening_it_leaves(seed_user, seed_periods, savings):
    """Out of savings on the day it was opened."""
    return _moved_that_day(seed_user, seed_periods, savings, seed_user["account"])


def _window(client, transfer):
    """The window *transfer* opens."""
    drawn = client.get(f"/transfers/{transfer.id}/full-edit")
    assert drawn.status_code == 200
    return drawn.get_data(as_text=True)


def _answered(client, transfer, field, button, *, already_in):
    """Press *button* in the window with its question answered; the message it leads to."""
    html = _window(client, transfer)
    typed = (
        _said(html, already_in) if field == "balance_answer"
        else {field: _choice(html, already_in, field)}
    )
    return said_by(client, press(html, button, **typed).send(client))


@_ASKED
class TestAfterAnAnswer:
    """Paid pressed with the question answered."""

    def test_a_no_has_no_undo(self, client, asked, field):
        """It says the payment was made, and offers nothing that would leave the No behind."""
        message = _answered(client, asked, field, "Mark paid", already_in=False)

        assert message.says.startswith(f"{asked.name} paid, $")
        assert message.undo is None

    def test_a_yes_is_taken_back_whole(self, client, asked, field):
        """Nothing stored is left of it, so Paid asks again."""
        before = stored()

        message = _answered(client, asked, field, "Mark paid", already_in=True)

        assert stored() != before
        said_by(client, undo(client, message))
        assert stored() == before

    def test_a_no_kept_from_before_stays(self, client, asked, field):
        """Saved first and paid later, the payment alone is taken back."""
        _answered(client, asked, field, "Save", already_in=False)
        before = stored()

        message = said_by(
            client, press(_window(client, asked), "Mark paid").send(client),
        )

        assert stored() != before
        said_by(client, undo(client, message))
        assert stored() == before


def test_a_yes_that_leaves_something_no_payment_explains(client, seed_user, seed_periods, card):
    """It closes the question about the card's balance, and an undo would not open it again.

    $500.00 bought Jan 5 and $800.00 Jan 20, then $0.00 typed for Jan 28: $1,300.00 lower than
    recorded.  Jan 16's $500.00 payment was not it.  Jan 30's $800.00 was, and with nobody left
    to ask, the other $500.00 is kept as explained by no payment.
    """
    payoff = payday_payoff(seed_user, card)
    for period, amount, day in ((0, "500.00", _JAN_5), (1, "800.00", _JAN_20)):
        swipe_card(
            seed_user, groceries_envelope(seed_user, seed_periods[period], amount), card, amount,
            day,
        )
    true_up_card(card, "0.00", _JAN_28)
    tick_the_purchases(card)
    first, second = (row_answering(payoff, day) for day in (_JAN_16, _JAN_30))
    _answered(client, first, "balance_answer", "Save", already_in=False)

    message = _answered(client, second, "balance_answer", "Mark paid", already_in=True)

    assert message == Message(f"{second.name} paid, $800.00.", None)
