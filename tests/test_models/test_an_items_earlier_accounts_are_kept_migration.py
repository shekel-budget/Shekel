"""Migration ``c8f2a6d1e457``: an item's earlier accounts are kept, with the last bill each held.

step#5218's task#7041, **ruling#5374**.  Each direction is EXECUTED on this test's own clone,
over schedules the application wrote.  That the models build the same tables is
``test_schema_parity``'s case, and what the tables refuse is ``test_ended_accounts``'.
"""

from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models.ended_accounts import BillEndedAccount
from app.models.transfer_template import TransferTemplate
from tests._test_helpers import (
    bare_expense_template,
    constraint_name_from,
    create_savings_account,
    load_migration_module,
    make_every_period_rule,
    run_migration_callable,
)

_MIGRATION = load_migration_module("c8f2a6d1e457_an_items_earlier_accounts_are_kept.py")
_TABLES = ("bill_ended_accounts", "transfer_ended_accounts")
_ITEMS = ("transaction_template_id", "transfer_template_id")


@pytest.fixture(name="schedules")
def _schedules(seed_user, seed_periods):
    """A bill's schedule and a transfer's, committed: ``(bill's id, transfer's id)``."""
    del seed_periods
    bill = bare_expense_template(db.session, seed_user)
    make_every_period_rule(db.session, bill)
    savings = create_savings_account(seed_user, db.session, "Savings", Decimal("0.00"))
    transfer = TransferTemplate(
        user_id=seed_user["user"].id, name="Put by",
        newest_from_account_id=seed_user["account"].id, newest_to_account_id=savings.id,
    )
    db.session.add(transfer)
    db.session.flush()
    make_every_period_rule(db.session, transfer)
    db.session.commit()
    return bill.id, transfer.id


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


def _schedules_stored():
    """Every schedule as stored, by its id."""
    return [dict(row) for row in db.session.execute(text(
        "SELECT * FROM budget.recurrence_rules ORDER BY id"
    )).mappings()]


@pytest.mark.usefixtures("schedules")
def test_the_round_trip():
    """Down leaves neither table and up makes both again, and no schedule moves either way."""
    names = ("recurrence_rules", *_TABLES)
    shapes = [_shape(name) for name in names]
    stored = _schedules_stored()
    assert len(stored) == 2
    assert [trigger for (*_rest, triggers) in shapes[1:] for trigger in triggers] == [
        ("audit_bill_ended_accounts",), ("audit_transfer_ended_accounts",),
    ]

    run_migration_callable(_MIGRATION.downgrade, db.session)
    assert [_shape(name) for name in _TABLES] == [[[], [], [], []]] * 2
    assert _schedules_stored() == stored

    run_migration_callable(_MIGRATION.upgrade, db.session)
    assert [_shape(name) for name in names] == shapes
    assert _schedules_stored() == stored


@pytest.mark.usefixtures("schedules")
def test_below_it_each_item_is_unique_by_a_partial_index():
    """The indexes the downgrade puts back are the ones there were, empty rows left out."""
    run_migration_callable(_MIGRATION.downgrade, db.session)

    indexes = dict(_shape("recurrence_rules")[2])
    for item in _ITEMS:
        assert indexes[f"uq_recurrence_rules_{item}"] == (
            f"CREATE UNIQUE INDEX uq_recurrence_rules_{item} ON budget.recurrence_rules "
            f"USING btree ({item}) WHERE ({item} IS NOT NULL)"
        )


@pytest.mark.parametrize("item", _ITEMS)
@pytest.mark.parametrize("below", [True, False], ids=["below it", "at it"])
def test_a_second_schedule_for_one_item_is_refused_either_side(schedules, item, below):
    """One schedule an item, by the index below this revision and by the constraint at it."""
    if below:
        run_migration_callable(_MIGRATION.downgrade, db.session)
    owner = dict(zip(_ITEMS, schedules, strict=True))[item]

    with pytest.raises(IntegrityError) as caught:
        db.session.execute(text(
            f"INSERT INTO budget.recurrence_rules ({item}) VALUES (:owner)"
        ), {"owner": owner})

    assert constraint_name_from(caught.value) == f"uq_recurrence_rules_{item}"
    db.session.rollback()


def test_down_with_an_earlier_account_kept(schedules, seed_user):
    """The table goes with what it holds, and the item keeps the account it is on now."""
    savings = create_savings_account(seed_user, db.session, "Rainy day", Decimal("0.00"))
    db.session.flush()
    db.session.add(BillEndedAccount(
        transaction_template_id=schedules[0], until_place=2, account_id=savings.id,
    ))
    db.session.commit()

    run_migration_callable(_MIGRATION.downgrade, db.session)

    assert db.session.execute(text(
        "SELECT account_id FROM budget.transaction_templates WHERE id = :bill"
    ), {"bill": schedules[0]}).scalar_one() == seed_user["account"].id
