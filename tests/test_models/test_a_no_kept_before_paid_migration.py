"""
Shekel Budget App -- migration ``c8d15a7e3b90``: a No is kept before a transfer is Paid

step#7251, task#7395.  What is pinned, on this test's own clone:

* the DOWNGRADE drops the column with its key and index, and moves nothing else on the row;
* the UPGRADE adds them and says nothing of a transfer already stored;
* what the database refuses: a balance typed for another account than the money leaves.
"""

from datetime import date
from decimal import Decimal

import pytest
import sqlalchemy

from app.extensions import db
from app.services import transfer_service
from app.services.cash_ledger import account_opening_fact
from app.services.transfer_service import BalanceAnswer
from tests._test_helpers import (
    create_account_via_service,
    create_transfer,
    freeze_today,
    load_migration_module,
    run_migration_callable,
)

_MIGRATION = load_migration_module(
    "c8d15a7e3b90_a_no_is_kept_before_a_transfer_is_paid.py",
)

_JAN_13 = date(2026, 1, 13)

_PARTS = (
    "SELECT "
    "EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'budget' "
    "AND table_name = 'transfers' AND column_name = 'paying_after_balance_id'), "
    "EXISTS (SELECT 1 FROM pg_indexes WHERE indexname = 'idx_transfers_paying_after_balance'), "
    "EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_transfers_paying_after_balance')"
)


def _parts():
    """Whether the column, its index and its key exist."""
    return tuple(db.session.execute(sqlalchemy.text(_PARTS)).one())


def _row():
    """The one transfer's whole row, read off the table."""
    return dict(db.session.execute(
        sqlalchemy.text("SELECT * FROM budget.transfers")
    ).mappings().one())


@pytest.fixture(name="unpaid")
def _not_yet_out(app, seed_user, seed_periods, monkeypatch):
    """$200.00 to leave savings, not yet out of the $1,000.00 it was opened with that day."""
    with app.app_context():
        freeze_today(monkeypatch, _JAN_13)
        savings = create_account_via_service(
            seed_user, db.session, "Savings", "Savings", Decimal("1000.00"), _JAN_13,
        )
        row = create_transfer(
            seed_user, savings, seed_user["account"], seed_periods[0],
            amount=Decimal("200.00"), due_date=_JAN_13,
        )
        db.session.commit()
        transfer_service.update_transfer(row.id, row.user_id, opening_answers=(
            BalanceAnswer(account_opening_fact(savings.id).balance_id, False),
        ))
        db.session.commit()
        yield row


def test_down_and_up_again(unpaid):
    """Down drops the name and nothing else; up leaves it NULL."""
    before = _row()
    assert before["paying_after_balance_id"] == (
        account_opening_fact(unpaid.from_account_id).balance_id
    )

    run_migration_callable(_MIGRATION.downgrade, db.session)
    assert _parts() == (False, False, False)
    assert _row() == {
        column: value for column, value in before.items()
        if column != "paying_after_balance_id"
    }

    run_migration_callable(_MIGRATION.upgrade, db.session)
    assert _parts() == (True, True, True)
    assert _row() == {**before, "paying_after_balance_id": None}


def test_another_accounts_balance_is_refused(unpaid, seed_user):
    """No door writes it, so it is sent straight to the table."""
    reached = create_account_via_service(
        seed_user, db.session, "Savings", "Spare", Decimal("50.00"), _JAN_13,
    )
    db.session.commit()

    with pytest.raises(
        sqlalchemy.exc.IntegrityError, match="fk_transfers_paying_after_balance",
    ):
        db.session.execute(sqlalchemy.text(
            "UPDATE budget.transfers SET paying_after_balance_id = :theirs WHERE id = :id"
        ), {"theirs": account_opening_fact(reached.id).balance_id, "id": unpaid.id})
    db.session.rollback()
