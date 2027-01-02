"""What a transfer's Save, Paid and Cancel answer when the database refuses the write.

Each door says so in the cell it was pressed in: a row that moved on since it was read is a 409,
and a reference no row carries is a 400 (finding#1532).  The refusal comes at the flush, which
expires every row the session holds and answers no read until it is rolled back, so a handler that
reads the transfer first raises instead, and the press is a server error.

The database refuses by a trigger of this test's own, on its own database: no request reaches
either refusal, since one owner's saves wait for each other and the doors check each reference
before they write.
"""

from decimal import Decimal

import pytest
from sqlalchemy import text

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.utils.error_fragments import DESIGNED_FRAGMENT_HEADER, INVALID_REFERENCE_MSG
from tests._test_helpers import create_savings_account, create_transfer

#: What the trigger does with the write: lets no row be written, which is what a row that moved
#: on since it was read gives, or refuses a reference.
_MOVED_ON = "RETURN NULL;"
_BAD_REFERENCE = "RAISE EXCEPTION 'planted' USING ERRCODE = 'foreign_key_violation';"


def _refuse_every_write_of_a_transfer(body):
    """Have the database meet each UPDATE of a transfer with *body*, from now on."""
    db.session.execute(text(
        "CREATE FUNCTION budget.planted_refusal() RETURNS trigger LANGUAGE plpgsql "
        f"AS $$ BEGIN {body} END $$"
    ))
    db.session.execute(text(
        "CREATE TRIGGER planted_refusal BEFORE UPDATE ON budget.transfers "
        "FOR EACH ROW EXECUTE FUNCTION budget.planted_refusal()"
    ))
    db.session.commit()


@pytest.fixture(name="xfer_id")
def _xfer_id(seed_user, seed_periods_today):
    """The id of an unpaid $75.00 transfer from Checking to Savings, with no note."""
    savings = create_savings_account(seed_user, db.session, "Savings", Decimal("0.00"))
    xfer = create_transfer(
        seed_user, seed_user["account"], savings, seed_periods_today[0], Decimal("75.00"),
    )
    db.session.commit()
    return xfer.id


def _save(client, xfer_id):
    """Save a note typed on the transfer."""
    return client.patch(f"/transfers/instance/{xfer_id}", data={"notes": "typed"})


def _paid(client, xfer_id):
    """Press Paid."""
    return client.post(f"/transfers/instance/{xfer_id}/mark-done")


def _cancel(client, xfer_id):
    """Press Cancel."""
    return client.post(f"/transfers/instance/{xfer_id}/cancel")


def _assert_nothing_was_saved(xfer_id):
    """The transfer is as it was made: no note, and still to be paid."""
    db.session.rollback()
    db.session.expire_all()
    xfer = db.session.get(Transfer, xfer_id)
    assert (xfer.notes, xfer.status_id) == (
        None, ref_cache.status_id(StatusEnum.PROJECTED),
    )


@pytest.mark.parametrize("press", [_save, _paid, _cancel])
def test_a_transfer_that_moved_on_is_a_conflict(auth_client, xfer_id, press):
    """The press is a 409 whose cell says another action changed the transfer."""
    _refuse_every_write_of_a_transfer(_MOVED_ON)

    response = press(auth_client, xfer_id)

    assert response.status_code == 409
    assert b"This transfer was changed by another action" in response.data
    _assert_nothing_was_saved(xfer_id)


@pytest.mark.parametrize("press", [_save, _paid, _cancel])
def test_a_reference_no_row_carries_is_a_refusal(auth_client, xfer_id, press):
    """The press is a 400 whose cell says the reference is bad, drawn where it was pressed."""
    _refuse_every_write_of_a_transfer(_BAD_REFERENCE)

    response = press(auth_client, xfer_id)

    assert response.status_code == 400
    assert response.headers[DESIGNED_FRAGMENT_HEADER] == "1"
    assert INVALID_REFERENCE_MSG.encode() in response.data
    _assert_nothing_was_saved(xfer_id)
