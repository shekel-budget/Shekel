"""
Shekel Budget App -- migration ``5b1e7d94c2a8``: an amount suggested and turned down

step#7650, task#7912.  What is pinned, on this test's own clone:

* the DOWNGRADE drops the two columns and moves nothing else on an item;
* the UPGRADE puts them back, empty on every item, the one that had turned one down included;
* the database refuses one of the two without the other, and either below zero.
"""

from decimal import Decimal

import pytest
import sqlalchemy
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from tests._test_helpers import (
    load_migration_module,
    make_expense_template,
    run_migration_callable,
)

_MIGRATION = load_migration_module("5b1e7d94c2a8_an_amount_suggested_and_turned_down.py")
_PAIR = ("amount_turned_down", "amount_kept")


def _items():
    """Every item's whole row, read off the table, by id."""
    return {
        row["id"]: dict(row) for row in db.session.execute(
            sqlalchemy.text("SELECT * FROM budget.transaction_templates"),
        ).mappings()
    }


def _with(row, *pair):
    """*row* saying *pair* of the two columns."""
    return {**row, **dict(zip(_PAIR, pair, strict=True))}


def test_down_and_up_again(seed_user):
    """$604.00 turned down for $500.00 goes, and comes back as never suggested."""
    item = make_expense_template(db.session, seed_user)
    item.amount_turned_down, item.amount_kept = Decimal("604.00"), Decimal("500.00")
    db.session.commit()
    before = _items()
    assert [before[item.id][name] for name in _PAIR] == [Decimal("604.00"), Decimal("500.00")]

    run_migration_callable(_MIGRATION.downgrade, db.session)
    assert _items() == {
        key: {name: value for name, value in row.items() if name not in _PAIR}
        for key, row in before.items()
    }

    run_migration_callable(_MIGRATION.upgrade, db.session)
    assert _items() == {key: _with(row, None, None) for key, row in before.items()}
    _refuses(item, "604.00", None, _TOGETHER)


_TOGETHER = "ck_transaction_templates_turned_down_beside_kept"


def _refuses(item, turned_down, kept, constraint):
    """Hold the database to refusing *item* the two amounts, by *constraint*."""
    item.amount_turned_down, item.amount_kept = turned_down, kept
    with pytest.raises(IntegrityError, match=constraint):
        db.session.flush()
    db.session.rollback()


@pytest.mark.parametrize("turned_down, kept, constraint", [
    ("604.00", None, _TOGETHER),
    (None, "500.00", _TOGETHER),
    ("-0.01", "500.00", "ck_transaction_templates_nonneg_amount_turned_down"),
    ("604.00", "-0.01", "ck_transaction_templates_nonneg_amount_kept"),
])
def test_what_the_database_refuses(seed_user, turned_down, kept, constraint):
    """One without the other, and either below zero."""
    item = make_expense_template(db.session, seed_user)
    db.session.commit()

    _refuses(item, turned_down, kept, constraint)
