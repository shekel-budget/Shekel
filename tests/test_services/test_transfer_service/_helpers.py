"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_transfer_service.py``, moved verbatim by ``tools/split``.
"""

from decimal import Decimal

from app.extensions import db
from app.models.transfer import Transfer
from tests._test_helpers import create_transfer, create_spec_of


def _spec(td, **stated):
    """What the create service is asked for a transfer of *td*'s definition, *stated* over it."""
    return create_spec_of(td["transfer_template"], td["periods"][0], td["scenario"], **stated)


def _create_basic_transfer(td):
    """Helper: place a one-time transfer of $250.00 using the standard test data."""
    return create_transfer(
        td, td["account"], td["savings_account"], td["periods"][0],
        amount=Decimal("250.00"),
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
