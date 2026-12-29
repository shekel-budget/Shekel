"""
Shekel Budget App -- migration ``fbd22e3dc59d``: a definition keeps the day it was archived

Step#5217, its task#7220.  ``archived_on`` takes the place of ``is_active`` on a bill's and on a
transfer's definition.  What an item archived before the revision takes is the day its archive
hid its unpaid rows, in the owner's time zone.
"""

from datetime import date

import pytest
from sqlalchemy import text

from app.extensions import db
from tests._recurring_items import every_row_of, monthly_item
from tests._test_helpers import load_migration_module, run_migration_callable

_MIGRATION = load_migration_module(
    "fbd22e3dc59d_a_definition_keeps_the_day_it_was_archived.py",
)

#: 10 PM on Apr 6 in New York, which is Apr 7 in UTC.
_ARCHIVED_AT = "2026-04-07 02:00:00+00"


def _run(sql, **values):
    """Run *sql* and return its rows, or none where it returns none."""
    result = db.session.execute(text(sql), values)
    return [tuple(row) for row in result] if result.returns_rows else []


def _stored(table, item, column):
    """What *item*'s row of *table* stores in *column*."""
    return _run(f"SELECT {column} FROM budget.{table} WHERE id = :item", item=item)[0][0]


def _changed(table, row, at):
    """Say *row* of *table* last changed at the instant *at*."""
    _run(f"UPDATE budget.{table} SET updated_at = :at WHERE id = :row", at=at, row=row)


def _hidden(table, row, at):
    """Hide *row* of *table* at the instant *at*, as an archive or a hand delete does."""
    _run(f"UPDATE budget.{table} SET is_deleted = TRUE WHERE id = :row", row=row)
    _changed(table, row, at)


@pytest.mark.usefixtures("seed_periods")
@pytest.mark.parametrize("kind, items, rows", [
    ("bill", "transaction_templates", "transactions"),
    ("transfer", "transfer_templates", "transfers"),
])
def test_down_and_up_again(seed_user, kind, items, rows):
    """An archived item takes the day its rows were hidden, and an active one takes none.

    $100.00 on the 10th from Jan 10.  March's was deleted by hand on Mar 2, and the archive hid
    the rest on Apr 6.  Its definition changed again on Jun 1, which archives nothing.
    """
    item = monthly_item(seed_user, kind, date(2026, 1, 10))
    ids = {row.occurs_on: row.id for row in every_row_of(item).values()}
    assert date(2026, 3, 10) in ids
    item = item.id

    run_migration_callable(_MIGRATION.downgrade, db.session)

    assert _stored(items, item, "is_active") is True
    for day, row in ids.items():
        march = day == date(2026, 3, 10)
        _hidden(rows, row, "2026-03-02 15:00:00+00" if march else _ARCHIVED_AT)
    _run(f"UPDATE budget.{items} SET is_active = FALSE WHERE id = :item", item=item)
    _changed(items, item, "2026-06-01 15:00:00+00")

    run_migration_callable(_MIGRATION.upgrade, db.session)

    assert _stored(items, item, "archived_on") == date(2026, 4, 6)

    run_migration_callable(_MIGRATION.downgrade, db.session)

    assert _stored(items, item, "is_active") is False
    _run(f"UPDATE budget.{items} SET is_active = TRUE WHERE id = :item", item=item)

    run_migration_callable(_MIGRATION.upgrade, db.session)

    assert _stored(items, item, "archived_on") is None


@pytest.mark.usefixtures("seed_periods")
def test_an_item_with_no_hidden_row_takes_the_day_it_last_changed(seed_user):
    """Archived with every row paid or none left: the definition's own last change is the day."""
    item = monthly_item(seed_user, "bill", date(2026, 1, 10)).id
    run_migration_callable(_MIGRATION.downgrade, db.session)
    _run(
        "UPDATE budget.transaction_templates SET is_active = FALSE WHERE id = :item", item=item,
    )
    _changed("transaction_templates", item, _ARCHIVED_AT)

    run_migration_callable(_MIGRATION.upgrade, db.session)

    assert _stored("transaction_templates", item, "archived_on") == date(2026, 4, 6)
