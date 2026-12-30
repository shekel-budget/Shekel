"""Migration ``c8f2a6d1e457``: an item's earlier accounts are kept, with the last day each held.

step#5218's task#7041 and task#7044, **ruling#5374**.  Each direction is EXECUTED on this test's
own clone, over items the application wrote.  That the models build the same tables is
``test_schema_parity``'s case, and what the tables refuse is ``test_ended_accounts``'.
"""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.extensions import db
from app.models.ended_accounts import BillEndedAccount
from app.models.transfer_template import TransferTemplate
from tests._test_helpers import (
    bare_expense_template,
    create_savings_account,
    load_migration_module,
    make_every_period_rule,
    run_migration_callable,
)

_MIGRATION = load_migration_module("c8f2a6d1e457_an_items_earlier_accounts_are_kept.py")
#: The later one that says which goals a transfer was for beside its two accounts (step#7072).
_THE_GOALS = load_migration_module(
    "d3b8f1a6c274_a_savings_accounts_goals_divide_its_money.py",
)
_TABLES = ("bill_ended_accounts", "transfer_ended_accounts")


@pytest.fixture(name="bill_id")
def _a_bill_and_a_transfer(request, seed_user):
    """A bill and a transfer, each of every paycheck, committed: the bill's id."""
    request.getfixturevalue("seed_periods")
    bill = bare_expense_template(db.session, seed_user)
    make_every_period_rule(bill)
    savings = create_savings_account(seed_user, db.session, "Savings", Decimal("0.00"))
    transfer = TransferTemplate(
        user_id=seed_user["user"].id, name="Put by",
        newest_from_account_id=seed_user["account"].id, newest_to_account_id=savings.id,
    )
    db.session.add(transfer)
    db.session.flush()
    make_every_period_rule(transfer)
    db.session.commit()
    return bill.id


def _shape(table):
    """The table's columns, constraints, indexes and triggers, by catalogue."""
    return [
        [tuple(row) for row in db.session.execute(text(asked), {"table": table})]
        for asked in (
            "SELECT column_name, data_type, is_nullable, column_default "
            "FROM information_schema.columns "
            "WHERE table_schema = 'budget' AND table_name = :table ORDER BY 1",
            "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conrelid = to_regclass('budget.' || :table) ORDER BY 1",
            "SELECT indexname, indexdef FROM pg_indexes "
            "WHERE schemaname = 'budget' AND tablename = :table ORDER BY 1",
            "SELECT tgname FROM pg_trigger "
            "WHERE tgrelid = to_regclass('budget.' || :table) AND NOT tgisinternal "
            "ORDER BY 1",
        )
    ]


def _items_stored():
    """Every item as stored, by its table and id."""
    return [
        [dict(row) for row in db.session.execute(text(
            f"SELECT * FROM budget.{table} ORDER BY id"
        )).mappings()]
        for table in ("transaction_templates", "transfer_templates")
    ]


@pytest.mark.usefixtures("bill_id")
def test_the_round_trip():
    """Down leaves neither table and up makes both again, and no item moves either way.

    Asked at this revision's own schema, so the later one's columns go first.
    """
    run_migration_callable(_THE_GOALS.downgrade, db.session)
    shapes = [_shape(name) for name in _TABLES]
    stored = _items_stored()
    assert [len(items) for items in stored] == [1, 1]
    assert [trigger for (*_rest, triggers) in shapes for trigger in triggers] == [
        ("audit_bill_ended_accounts",), ("audit_transfer_ended_accounts",),
    ]

    run_migration_callable(_MIGRATION.downgrade, db.session)
    assert [_shape(name) for name in _TABLES] == [[[], [], [], []]] * 2
    assert _items_stored() == stored

    run_migration_callable(_MIGRATION.upgrade, db.session)
    assert [_shape(name) for name in _TABLES] == shapes
    assert _items_stored() == stored


def test_down_with_an_earlier_account_kept(bill_id, seed_user):
    """The table goes with what it holds, and the item keeps the account it is on now."""
    savings = create_savings_account(seed_user, db.session, "Rainy day", Decimal("0.00"))
    db.session.flush()
    db.session.add(BillEndedAccount(
        transaction_template_id=bill_id, until_day=date(2026, 2, 28),
        account_id=savings.id,
    ))
    db.session.commit()

    run_migration_callable(_MIGRATION.downgrade, db.session)

    assert db.session.execute(text(
        "SELECT account_id FROM budget.transaction_templates WHERE id = :bill"
    ), {"bill": bill_id}).scalar_one() == seed_user["account"].id
