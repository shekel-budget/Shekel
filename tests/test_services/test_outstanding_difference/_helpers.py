"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_outstanding_difference.py``, moved verbatim by ``tools/split``.
"""

from datetime import date
from decimal import Decimal

from app.extensions import db
from app.services import balance_at, outstanding_difference as service
from app.services.balance_at import BalanceContext
from tests._test_helpers import create_account_of_type


#: The seeded owner's Checking books open the day BEFORE its origination
#: assertion (``tests/_seed_owner_fixtures.py``: ``open_books_before_the_first_assertion``),
#: and that assertion is dated :data:`~tests._seed_owner_fixtures.SEED_USER_BOOTSTRAP_START`
#: at ``$1,000.00``.  Named here because every figure below is that opening plus
#: what the test itself records.
_SEED_OPENING = Decimal("1000.00")


_SEED_ASSERTED_ON = date(2024, 1, 5)


_SEED_BOOKS_OPEN_ON = date(2024, 1, 4)


_ZERO = Decimal("0.00")


def _difference(seed_user, account=None):
    """Return the outstanding difference for an account of the seeded owner."""
    return balance_at.cash_outstanding_difference(
        account or seed_user["account"],
        BalanceContext.build(seed_user["user"].id),
    )


def _resolved(seed_user, account=None):
    """Return the whole instrument -- the figure AND the span verdict."""
    return service.outstanding_difference(
        account or seed_user["account"],
        BalanceContext.build(seed_user["user"].id),
    )


def _card_owing(seed_user, owed):
    """Create a Credit Card owing *owed*, its books open before every row here, flushed."""
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Visa",
        anchor_balance=-Decimal(owed), observed_on=date(2026, 1, 2),
    )
    db.session.flush()
    return card
