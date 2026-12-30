"""
Shekel Budget App -- migration ``b8e3f1a6c274``: a category has no order of its own

step#1928, task#7643.  What is pinned, on this test's own clone:

* the DOWNGRADE puts the column back, NOT NULL and 0 on every category, as the older app reads it,
  and moves nothing else on a row;
* the UPGRADE drops it and moves nothing else.
"""

import pytest
import sqlalchemy

from app.extensions import db
from tests._test_helpers import load_migration_module, run_migration_callable

_MIGRATION = load_migration_module("b8e3f1a6c274_a_category_has_no_order_of_its_own.py")

_COLUMN = """
SELECT data_type, is_nullable, column_default FROM information_schema.columns
 WHERE table_schema = 'budget' AND table_name = 'categories' AND column_name = 'sort_order'
"""


def _column():
    """The column as the database holds it, or ``None`` where it holds none."""
    found = db.session.execute(sqlalchemy.text(_COLUMN)).one_or_none()
    return None if found is None else tuple(found)


def _rows():
    """Every category's whole row, read off the table, by id."""
    return {
        row["id"]: dict(row) for row in db.session.execute(
            sqlalchemy.text("SELECT * FROM budget.categories"),
        ).mappings()
    }


@pytest.mark.usefixtures("seed_user")
def test_down_and_up_again():
    """Five categories go down with an order of 0 and come up as they were."""
    before = _rows()
    assert len(before) == 5
    assert _column() is None

    run_migration_callable(_MIGRATION.downgrade, db.session)
    assert _column() == ("integer", "NO", "0")
    assert _rows() == {key: {**row, "sort_order": 0} for key, row in before.items()}

    run_migration_callable(_MIGRATION.upgrade, db.session)
    assert _column() is None
    assert _rows() == before
