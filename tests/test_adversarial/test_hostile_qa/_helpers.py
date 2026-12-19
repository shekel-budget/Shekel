"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_adversarial/test_hostile_qa.py``, moved verbatim by ``tools/split``.
"""

from decimal import Decimal

from tests._test_helpers import (
    cover_bare_settled_row,
    default_settle_day,
    one_off_row_of,
    settle_day_columns,
)

from app.extensions import db
from app.models.ref import AccountType, Status, TransactionType
from app.services import account_service


# ── Helpers ──────────────────────────────────────────────────────────


def _make_transaction(seed_user, seed_periods, *, period_index=0, status_name="Projected",
                      txn_type_name="Expense", amount="100.00", name="Test Item",
                      category_key="Rent", settled_amount=None):
    """Create and flush a transaction with sensible defaults.

    A row built in a SETTLED status carries the whole record -- the day, the
    figure and how the figure is known -- through the one door a bare-built
    fixture uses (``_test_helpers.cover_bare_settled_row``, which writes the
    covering movement; plan steps X-au-c3 and balance:X-bi-4b-2).
    *settled_amount* is a figure a HUMAN typed, which makes the record
    ``corrected``; with none the record is ``derived`` at the row's own plan.
    """
    status = db.session.query(Status).filter_by(name=status_name).one()
    planned = Decimal(amount)
    settled_on = default_settle_day(seed_periods[period_index], status.id)
    txn = one_off_row_of(
        seed_periods[period_index],
        name=name,
        amount=planned,
        user_id=seed_periods[period_index].user_id,
        account_id=seed_user["account"].id,
        scenario_id=seed_user["scenario"].id,
        transaction_type_id=(
            db.session.query(TransactionType).filter_by(name=txn_type_name).one().id
        ),
        category_id=seed_user["categories"][category_key].id,
    )
    # The status and the settle state laid on BARE, as ``add_txn`` lays them:
    # the row is the producer's (plan step balance:X-bi-7c), the state on top
    # is this builder's purpose.
    txn.status_id = status.id
    for _column, _value in settle_day_columns(settled_on).items():
        setattr(txn, _column, _value)
    db.session.flush()
    if settled_on is not None:
        # The record is the covering movement (X-bi-4b-1; the row's one home
        # for it since X-bi-4b-2).
        cover_bare_settled_row(db.session, txn, planned, settled_amount)
    return txn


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
