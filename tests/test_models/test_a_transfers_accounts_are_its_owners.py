"""A transfer moves money between two accounts of its owner's (ruling R-BAL107)."""

from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from tests._test_helpers import constraint_name_from, create_account_of_type, create_transfer

_MOVE = "UPDATE budget.transfers SET {} = :account WHERE id = :id"


@pytest.fixture(name="transfer_id")
def _transfer_id(seed_user):
    """A $500.00 transfer from Checking to Savings that waits."""
    savings = create_account_of_type(seed_user, db.session, "Savings", "Savings")
    transfer = create_transfer(
        seed_user, seed_user["account"], savings, seed_user["bootstrap_period"],
        amount=Decimal("500.00"),
    )
    db.session.commit()
    return transfer.id


@pytest.mark.parametrize("end", ["from_account", "to_account"])
def test_neither_end_is_another_owners(transfer_id, second_user, end):
    """Re-pointed at another owner's account, around every door."""
    with pytest.raises(IntegrityError) as caught:
        db.session.execute(
            text(_MOVE.format(f"{end}_id")),
            {"account": second_user["account"].id, "id": transfer_id},
        )
    db.session.rollback()

    assert constraint_name_from(caught.value) == f"fk_transfers_owner_{end}"


@pytest.mark.parametrize("end", ["from_account", "to_account"])
def test_either_end_moves_to_another_of_the_owners(transfer_id, seed_user, end):
    """CONTROL: the same statement, onto a third account of the owner's own."""
    third = create_account_of_type(seed_user, db.session, "Savings", "Van fund")

    db.session.execute(
        text(_MOVE.format(f"{end}_id")), {"account": third.id, "id": transfer_id},
    )
    db.session.commit()
