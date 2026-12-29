"""The three items a browser drive of the grid changes, one of each kind a cell draws.

Shared by ``verify_a_phone_follows_a_change.py`` and ``verify_a_press_in_its_paycheck.py``.
"""

from decimal import Decimal

from app.extensions import db
from app.models.pay_period import PayPeriod
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from tests._cards import add_savings
from tests._test_helpers import add_txn, create_envelope_txn, create_transfer


def three_items(seed_user, paycheck: PayPeriod) -> tuple[Transaction, Transaction, Transfer]:
    """Groceries at $200.00, Water at $61.00 and $50.00 to savings, in *paycheck*, uncommitted."""
    return (
        create_envelope_txn(seed_user, db.session, paycheck, "Groceries", "200.00"),
        add_txn(db.session, seed_user, paycheck, "Water", "61.00"),
        create_transfer(
            seed_user, seed_user["account"], add_savings(seed_user), paycheck, Decimal("50.00"),
        ),
    )
