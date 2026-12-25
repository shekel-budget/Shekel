"""The transfer's hard delete takes EVERY entry the transfer holds (leaf ``X-bi-6-4d-1``).

The transfer's hard delete hands the one removal act every entry its transfer
holds, asked of ``transfer_legs.held_transfer_entries``.  The case grades the
SCOPE: ANY record on either side of the transfer, because that is what the side
keys (NO ACTION, ruling **R-CC64**) refuse the transfer's delete for.  A
collection narrowed to one side's leaves the other's behind and the delete
fails at the flush.  Until step#6229 the case deleted a transfer set back to
Projected, whose two records a revert had kept with no day.
"""

from decimal import Decimal

from app.extensions import db
from app.models.transfer import Transfer
from app.services import transfer_service
from tests._events import Plan, event_of, events_of
from tests._test_helpers import (
    create_account_of_type,
    create_settled_transfer,
)


def _a_paid_transfer(seed_user, seed_periods):
    """The id of a Paid $250.00 checking -> Rainy Day transfer, a record on each side."""
    savings = create_account_of_type(
        seed_user, db.session, "Savings", "Rainy Day",
    )
    db.session.commit()
    transfer = create_settled_transfer(
        seed_user, db.session, seed_user["account"], savings,
        seed_periods[0], amount=Decimal("250.00"),
    )
    db.session.commit()
    assert len(event_of(transfer).sides) == 2
    return transfer.id


def _gone(transfer_id):
    """Assert the transfer and what moved on it no longer exist."""
    db.session.expire_all()
    assert db.session.get(Transfer, transfer_id) is None
    assert not events_of(Plan(transfer_id, is_transfer=True))


class TestTheHardDeleteTakesEveryEntryTheTransferHolds:
    """The two records a paid transfer holds, one on each side."""

    def test_a_paid_transfers_records_leave_with_it(
        self, app, seed_user, seed_periods,
    ):
        """Hard-deleting the Paid $250.00 transfer takes both records."""
        with app.app_context():
            transfer_id = _a_paid_transfer(seed_user, seed_periods)

            transfer_service.delete_transfer(
                transfer_id, seed_user["user"].id, soft=False,
            )
            db.session.commit()

            _gone(transfer_id)
