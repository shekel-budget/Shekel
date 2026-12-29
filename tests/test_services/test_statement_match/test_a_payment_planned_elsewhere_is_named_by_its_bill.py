"""A payment whose bill is planned on another account is named by its bill alone.

finding#6072.  The page calls such a payment ``Hotel (budgeted on Amazon
Savings)``, so whoever reads the statement knows which plan it settles.  The
merchant's name was looked for in all of that, so an Amazon line asked about a
hotel at any figure, and was suggested one at nearly its own.

Every case runs the real pass over one shape: a ``$120.00`` bill planned on an
account called Amazon Savings and paid from Checking, whose statement it is.
The bill is called ``Hotel``, or ``Amazon Prime``, which IS named for Amazon
and proves the pass reaches the row.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.services.statement_match import review_set
from app.services.transaction_service import settle_transaction
from tests._events import payment_of
from tests._cards import add_savings
from tests._ledger_rows import a_transaction
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import an_entered_day


_MERCHANT = "Amazon"


def _a_payment_from_checking(seed_user, bill_name):
    """Pay a ``$120.00`` bill planned on Amazon Savings from Checking.

    Args:
        seed_user: The seeded user bundle.
        bill_name: What the bill is called.

    Returns:
        The payment, on Checking.
    """
    bill = a_transaction(
        seed_user, name=bill_name, amount="120.00",
        account=add_savings(seed_user, "Amazon Savings"),
    )
    settle_transaction(
        bill, tender_account_id=seed_user["account"].id,
        settle_day=an_entered_day(seed_user["bootstrap_period"].start_date + timedelta(days=2)),
    )
    db.session.commit()
    payment = payment_of(bill)
    assert payment is not None, "the plant: Paid recorded the money that left Checking"
    return payment


def _an_amazon_line(seed_user, amount):
    """Record one Amazon charge of *amount* on Checking, a day after the payment."""
    line = a_bank_line(
        seed_user, an_import(seed_user), amount=amount, merchant=_MERCHANT,
        posted_on=seed_user["bootstrap_period"].start_date + timedelta(days=3),
        description=f"POINT OF SALE DEBIT L340 ({_MERCHANT})",
    )
    db.session.commit()
    return line


def _the_card_for(review, line):
    """Return *line*'s creatable card, failing where the pass suggests a match for it."""
    [card] = [one for one in review.creatable if one.line.line_id == line.id]
    return card


class TestADDAsksOnlyWhereTheBillIsNamedForTheMerchant:
    """At a figure no suggestion reaches: ``$54.12`` beside ``$120.00``."""

    def test_a_hotel_is_not_asked_about(self, app, seed_user):
        """The row is held, under the words the page says, and names nothing."""
        with app.app_context():
            payment = _a_payment_from_checking(seed_user, "Hotel")
            line = _an_amazon_line(seed_user, "-54.12")

            review = review_set(a_scope(seed_user))

            assert [
                (row.row_id, row.name, row.label, row.cash_amount)
                for row in review.held_rows.unexplained
            ] == [(
                payment.ref, "Hotel", "Hotel (budgeted on Amazon Savings)",
                Decimal("-120.00"),
            )]
            assert _the_card_for(review, line).already_held is None

    def test_a_bill_called_after_the_store_is(self, app, seed_user):
        """``Amazon Prime`` is asked about, and the sentence keeps the words."""
        with app.app_context():
            payment = _a_payment_from_checking(seed_user, "Amazon Prime")
            line = _an_amazon_line(seed_user, "-54.12")

            held = _the_card_for(
                review_set(a_scope(seed_user)), line,
            ).already_held

            assert [
                (row.row_id, row.label) for row in held.named_for_merchant
            ] == [(payment.ref, "Amazon Prime (budgeted on Amazon Savings)")]
            assert held.total == Decimal("-120.00")


class TestANearMissIsSuggestedOnlyThereToo:
    """``$120.05`` beside ``$120.00``: `$0.05` out, inside 0.5% (`$0.60`)."""

    @pytest.mark.parametrize(("bill_name", "suggested"), [
        ("Hotel", False), ("Amazon Prime", True),
    ])
    def test_the_bills_name_decides(self, app, seed_user, bill_name, suggested):
        """One figure and one day apart, so nothing but the name differs."""
        with app.app_context():
            payment = _a_payment_from_checking(seed_user, bill_name)
            line = _an_amazon_line(seed_user, "-120.05")

            pairs = [
                (proposal.lines[0].line_id, proposal.rows[0].row_id)
                for proposal in review_set(a_scope(seed_user)).proposals
            ]

            assert pairs == ([(line.id, payment.ref)] if suggested else [])
