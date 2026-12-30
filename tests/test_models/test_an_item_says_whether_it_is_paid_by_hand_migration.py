"""
Shekel Budget App -- migration ``c7d41f0a9b36``: an item says whether its owner pays it by hand

step#7066, task#7635.  What is pinned, on this test's own clone, for each of the two tables:

* the DOWNGRADE drops the column and moves nothing else on a row;
* the UPGRADE puts it back, NOT NULL and no on every item, the one that said yes included.
"""

from decimal import Decimal

import pytest
import sqlalchemy

from app.extensions import db
from tests._test_helpers import (
    create_savings_account,
    load_migration_module,
    make_expense_template,
    make_transfer_template,
    run_migration_callable,
)

_MIGRATION = load_migration_module(
    "c7d41f0a9b36_an_item_says_whether_its_owner_pays_it_by_hand.py",
)

_COLUMN = """
SELECT data_type, is_nullable, column_default FROM information_schema.columns
 WHERE table_schema = 'budget' AND table_name = :table AND column_name = 'paid_by_hand'
"""


def _column(table):
    """The column as the database holds it, or ``None`` where it holds none."""
    found = db.session.execute(sqlalchemy.text(_COLUMN), {"table": table}).one_or_none()
    return None if found is None else tuple(found)


def _rows(table):
    """Every item's whole row, read off the table, by id."""
    return {
        row["id"]: dict(row) for row in db.session.execute(
            sqlalchemy.text(f"SELECT * FROM budget.{table}"),
        ).mappings()
    }


@pytest.mark.parametrize("table", ["transaction_templates", "transfer_templates"])
def test_down_and_up_again(table, seed_user):
    """A ticked item goes down with no answer and comes up at no, like every other."""
    bill = make_expense_template(db.session, seed_user)
    transfer = make_transfer_template(
        db.session, seed_user, create_savings_account(
            seed_user, db.session, "Savings", Decimal("0.00"),
        ),
    )
    bill.paid_by_hand = transfer.paid_by_hand = True
    db.session.commit()
    before = _rows(table)
    assert [row["paid_by_hand"] for row in before.values()] == [True]

    run_migration_callable(_MIGRATION.downgrade, db.session)
    assert _column(table) is None
    assert _rows(table) == {
        key: {name: value for name, value in row.items() if name != "paid_by_hand"}
        for key, row in before.items()
    }

    run_migration_callable(_MIGRATION.upgrade, db.session)
    assert _column(table) == ("boolean", "NO", "false")
    assert _rows(table) == {
        key: {**row, "paid_by_hand": False} for key, row in before.items()
    }


@pytest.mark.usefixtures("seed_periods")
def test_an_item_nobody_has_ticked_is_not_paid_by_hand(seed_user):
    """Both kinds are born at no where their maker says nothing of it."""
    bill = make_expense_template(db.session, seed_user)
    transfer = make_transfer_template(
        db.session, seed_user, create_savings_account(
            seed_user, db.session, "Savings", Decimal("0.00"),
        ),
    )
    db.session.commit()
    assert (bill.paid_by_hand, transfer.paid_by_hand) == (False, False)
