"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_transfer_service.py``, moved verbatim by ``tools/split``.
"""

from decimal import Decimal

from app.extensions import db
from app.models.transfer import Transfer
from app.services import transfer_service
from app.models.amount_ownership import AmountOwnership


def _create_basic_transfer(td):
    """Helper: create a transfer using the standard test data."""
    return transfer_service.create_transfer(
        transfer_service.TransferSpec(
            user_id=td["user"].id,
            from_account_id=td["account"].id,
            to_account_id=td["savings_account"].id,
            pay_period_id=td["periods"][0].id,
            scenario_id=td["scenario"].id,
            amount_ownership=AmountOwnership.own(Decimal("250.00")),
            status_id=td["projected_status"].id,
            category_id=td["categories"]["Rent"].id,
        ),
    )


def _reread(xfer_id):
    """Commit, expire every loaded object, and return the transfer's row re-read.

    What a door WROTE is what the database holds after the commit, not what
    the session's in-memory object says, so an edit case reads the row this
    returns (ruling R-BAL290 part 1).
    """
    db.session.commit()
    db.session.expire_all()
    return db.session.get(Transfer, xfer_id)
