"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_adversarial/test_hostile_qa.py``, moved verbatim by ``tools/split``.
"""

from decimal import Decimal

from app.enums import StatusEnum, TxnTypeEnum
from app.extensions import db
from app.models.ref import AccountType
from app.services import account_service
from tests._test_helpers import add_txn


# ── Helpers ──────────────────────────────────────────────────────────


def _make_transaction(seed_user, seed_periods, *, period_index=0, status_name="Projected",
                      txn_type_name="Expense", amount="100.00", name="Test Item",
                      category_key="Rent", settled_amount=None):
    """Create and flush a transaction with sensible defaults.

    *settled_amount* is a figure a HUMAN typed; with none, a settled row's is
    its own plan.
    """
    return add_txn(
        db.session, seed_user, seed_periods[period_index], name, amount,
        status_enum=StatusEnum(status_name),
        is_income=TxnTypeEnum(txn_type_name) is TxnTypeEnum.INCOME,
        category_key=category_key, settled_amount=settled_amount,
    )


def _make_savings_account(seed_user):
    """Create a second (savings) account for transfer tests."""
    savings_type = db.session.query(AccountType).filter_by(name="Savings").one()
    acct = account_service.create_account(
        account_service.AccountSpec(
            user_id=seed_user["user"].id,
            account_type_id=savings_type.id,
            name="Savings",
            anchor_balance=Decimal("500.00"),
        ),
    )
    db.session.add(acct)
    db.session.flush()
    return acct
