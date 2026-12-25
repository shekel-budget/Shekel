"""``remove``, ``move_account`` and ``state_bank_day``, asked of a transfer's sides (step#6235).

What each does to a purchase, a payment and the bank lines they explained is graded through
the pages' own doors.  The first two are asked here what no door asks, so only the writer can
refuse it, and the third what its refusal calls a payment already recorded.
"""

import re
from datetime import timedelta
from decimal import Decimal

import pytest

from app.exceptions import ValidationError
from app.extensions import db
from app.services import money_writer, transfer_service
from app.services.cash_ledger import account_opening_fact
from app.services.transfer_legs import transfer_sides
from tests._events import event_of
from tests._test_helpers import an_entered_day, create_account_of_type, create_transfer

_AMOUNT = Decimal("500.00")


@pytest.fixture(name="paid")
def _paid(app, seed_user):
    """A Paid $500.00 transfer from Checking to Savings."""
    with app.app_context():
        savings = create_account_of_type(
            seed_user, db.session, "Savings", "Savings",
            anchor_balance=Decimal("2000.00"),
            observed_on=seed_user["bootstrap_period"].start_date,
        )
        transfer = create_transfer(
            seed_user, seed_user["account"], savings,
            seed_user["bootstrap_period"], _AMOUNT,
        )
        transfer_service.settle_transfer(transfer.id, seed_user["user"].id)
        db.session.commit()
        yield transfer


def _both(transfer):
    """The ids of its two sides' records, the paying one first."""
    return [leg.record.id for leg in transfer_sides(transfer)]


def test_one_side_alone_is_refused_and_nothing_is_written(paid):
    """$500.00 left Checking and reached Savings: neither happened without the other."""
    paying, _ = _both(paid)

    with pytest.raises(ValueError, match="sides leave the books together"):
        money_writer.remove(
            [paying], paid.user_id, because=money_writer.UNDONE, press=None,
        )

    db.session.commit()
    moved = event_of(paid)
    assert (len(moved.sides), moved.amount) == (2, _AMOUNT)


def test_a_side_does_not_move_to_another_account_alone(paid, seed_user):
    """Its account is the transfer's own, which a paid one keeps."""
    other = create_account_of_type(
        seed_user, db.session, "Savings", "Second savings",
        anchor_balance=Decimal("10.00"),
        observed_on=seed_user["bootstrap_period"].start_date,
    )
    paying, _ = _both(paid)

    with pytest.raises(ValueError, match="does not move alone"):
        money_writer.move_account(paying, other.id, day=None, press=None)

    db.session.commit()
    assert [side.account_id for side in event_of(paid).sides] == [
        paid.from_account_id, paid.to_account_id,
    ]


def test_a_day_the_other_accounts_opening_holds_names_the_payment(paid):
    """Checking takes the day and Savings opened on it: the refusal says which payment.

    One day corrected dates both sides, so the account in the way can be the one the owner
    is not looking at (finding#3050).  Neither side is written.
    """
    opened_on = account_opening_fact(paid.to_account_id).opened_on
    paying, receiving = _both(paid)
    before = [side.bank_day for side in event_of(paid).sides]

    with pytest.raises(ValidationError, match=(
        rf"Savings's books open on {opened_on}.*"
        rf"The payment is {re.escape(paid.name)}\.$"
    )):
        money_writer.state_bank_day({
            paying: an_entered_day(opened_on + timedelta(days=1)),
            receiving: an_entered_day(opened_on),
        })

    db.session.commit()
    assert [side.bank_day for side in event_of(paid).sides] == before
