"""
Shekel Budget App -- what the delete dialog says of money on a card (task#5095)

The dialog said "Your books record $800.00 as having left your account" of a row
on the card, whose money left no account of the owner's: the card owes it.  A row
with any money on a card now says what was spent on it, or what is planned for
it, and names no account.  A row with none keeps its words
(``test_cc5_4a4_hidden_row_doors``' $120.00, and the control here).

**The example**: a Visa, and Groceries dated today in the paycheck holding today.
"""

import html as html_lib
import re
from decimal import Decimal

import pytest

from app.extensions import db
from app.services import entry_service, transaction_service
from app.utils.dates import display_today
from tests._cards import add_card
from tests._test_helpers import add_txn, generate_row_of, make_expense_template, typed
from tests.test_routes.test_a_row_on_the_card_is_drawn_as_credit import (
    _TODAY_PERIOD,
    _popover,
)


def _asks(auth_client, row_id):
    """The question the row's delete dialog asks, whitespace folded."""
    page = _popover(auth_client, row_id)
    found = re.search(r'hx-confirm="(Delete [^"]*)"', page)
    assert found is not None, "the popover draws no delete dialog"
    return " ".join(html_lib.unescape(found.group(1)).split())


def _row(seed_user, periods, name="Groceries", amount="800.00", **fields):
    """A Projected *name* row dated today in the paycheck holding today, committed."""
    row = add_txn(
        db.session, seed_user, periods[_TODAY_PERIOD], name, Decimal(amount),
        due_date=display_today(), **fields,
    )
    db.session.commit()
    return row


@pytest.fixture(name="card")
def _card(request, seed_user):
    """The owner's Visa."""
    request.getfixturevalue("seed_periods_today")
    card = add_card(seed_user)
    db.session.commit()
    return card


@pytest.mark.usefixtures("card")
def test_a_row_put_on_the_card_was_spent(auth_client, seed_user, seed_periods_today):
    """Credit pressed on $800.00: spent on it, and nothing left "your account"."""
    row = _row(seed_user, seed_periods_today)
    transaction_service.mark_as_credit(row)
    db.session.commit()

    asks = _asks(auth_client, row.id)

    assert "Your books record $800.00 as spent on it." in asks
    assert "your account" not in asks


def test_a_bill_that_lives_on_the_card_is_planned(
    auth_client, seed_user, seed_periods_today, card,
):
    """Unmarked, the card counts it from its date: no balance waits for it to leave."""
    row = _row(seed_user, seed_periods_today, account=card)

    asks = _asks(auth_client, row.id)

    assert "Your plan counts $800.00 for it." in asks
    assert "to leave" not in asks


def test_a_refund_received_into_the_card_was_received(
    auth_client, seed_user, seed_periods_today, card,
):
    """$25.00 planned on Checking and Received into the Visa arrived in no account of the
    owner's.
    """
    row = _row(
        seed_user, seed_periods_today, name="Visa refund", amount="25.00", is_income=True,
    )
    transaction_service.settle_transaction(row, tender_account_id=card.id)
    db.session.commit()

    asks = _asks(auth_client, row.id)

    assert "Your books record $25.00 as received for it." in asks
    assert "your account" not in asks


@pytest.mark.usefixtures("card")
def test_an_envelope_holding_a_purchase_ticked_cc(
    auth_client, seed_user, seed_periods_today,
):
    """$60.00 of a $500.00 envelope went on the Visa, so not all of it is to leave Checking."""
    template = make_expense_template(
        db.session, seed_user, amount="500.00", name="Groceries",
        category_key="Groceries", is_envelope=True,
    )
    row = generate_row_of(template, seed_periods_today[_TODAY_PERIOD])
    db.session.commit()
    entry_service.create_entry(row.id, seed_user["user"].id, entry_service.EntryDetails(
        figure=typed(Decimal("60.00")), description="Kroger",
        purchased_on=display_today(), on_card=True,
    ))
    db.session.commit()

    assert "Your plan counts $500.00 for it." in _asks(auth_client, row.id)


@pytest.mark.usefixtures("card")
def test_a_row_with_no_money_on_the_card_keeps_its_words(
    auth_client, seed_user, seed_periods_today,
):
    """The control: $800.00 on Checking, planned and then Paid from it."""
    row = _row(seed_user, seed_periods_today)
    assert "Your balance still expects $800.00 to leave for it." in _asks(auth_client, row.id)

    transaction_service.settle_transaction(row)
    db.session.commit()

    assert "Your books record $800.00 as having left your account for it." in (
        _asks(auth_client, row.id)
    )
