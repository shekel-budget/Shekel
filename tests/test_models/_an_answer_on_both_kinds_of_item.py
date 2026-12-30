"""What a migration that gives every item a yes or no answer does, for the tests of each.

Both kinds of item take the column: a bill's or an income's table, and a transfer's.
:func:`goes_down_and_up_at_no` is run on the test's own clone.
"""

import sqlalchemy

from app.extensions import db
from tests._recurring_items import empty_savings
from tests._test_helpers import (
    make_expense_template,
    make_transfer_template,
    run_migration_callable,
)

#: The tables of the two kinds.
ITEM_TABLES = ("transaction_templates", "transfer_templates")

_COLUMN = """
SELECT data_type, is_nullable, column_default FROM information_schema.columns
 WHERE table_schema = 'budget' AND table_name = :table AND column_name = :answer
"""


def a_bill_and_a_transfer(seed_user):
    """Save one item of each kind, whose maker says nothing of the answer, and return both."""
    items = (
        make_expense_template(db.session, seed_user),
        make_transfer_template(db.session, seed_user, empty_savings(seed_user)),
    )
    db.session.commit()
    return items


def _column(table, answer):
    """The column as the database holds it, or ``None`` where it holds none."""
    found = db.session.execute(
        sqlalchemy.text(_COLUMN), {"table": table, "answer": answer},
    ).one_or_none()
    return None if found is None else tuple(found)


def _rows(table):
    """Every item's whole row, read off the table, by id."""
    return {
        row["id"]: dict(row) for row in db.session.execute(
            sqlalchemy.text(f"SELECT * FROM budget.{table}"),
        ).mappings()
    }


def goes_down_and_up_at_no(migration, table, answer):
    """Hold *migration* to dropping *answer* alone, and to putting it back at no.

    Args:
        migration: The migration's module.
        table: One of :data:`ITEM_TABLES`, holding one item, which says yes.
        answer: The column's name.
    """
    before = _rows(table)
    assert [row[answer] for row in before.values()] == [True]

    run_migration_callable(migration.downgrade, db.session)
    assert _column(table, answer) is None
    assert _rows(table) == {
        key: {name: value for name, value in row.items() if name != answer}
        for key, row in before.items()
    }

    run_migration_callable(migration.upgrade, db.session)
    assert _column(table, answer) == ("boolean", "NO", "false")
    assert _rows(table) == {key: {**row, answer: False} for key, row in before.items()}
