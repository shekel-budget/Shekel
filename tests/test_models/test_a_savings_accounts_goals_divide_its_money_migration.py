"""Migration ``d3b8f1a6c274``: a savings account's goals divide its money.

step#7072's task#7656, **ruling#7654**.  Each direction is EXECUTED on this test's own clone.
That the models build the same tables is ``test_schema_parity``'s case, and what the tables
refuse is ``test_goal_splits``'.
"""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.extensions import db
from app.models.ended_accounts import TransferEndedAccounts
from app.models.transfer_template import TransferTemplate
from tests._card_terms import a_visa
from tests._goal_splits import a_goal, a_named_goal, a_split
from tests._test_helpers import (
    create_savings_account,
    load_migration_module,
    run_migration_callable,
)

_MIGRATION = load_migration_module(
    "d3b8f1a6c274_a_savings_accounts_goals_divide_its_money.py",
)

#: What it adds, by table.
_ADDED = {
    "savings_goals": {"takes_the_rest", "put_in_by_hand"},
    "transfers": {"from_goal_split_id", "to_goal_split_id"},
    "transfer_templates": {"from_goal_split_id", "to_goal_split_id"},
    "transfer_ended_accounts": {"from_goal_split_id", "to_goal_split_id"},
}


def _shape():
    """Every column, constraint, index and trigger of the tables it touches, by catalogue."""
    return [
        [tuple(row) for row in db.session.execute(text(asked))]
        for asked in (
            "SELECT table_name, column_name, data_type, is_nullable, column_default "
            "FROM information_schema.columns WHERE table_schema = 'budget' "
            "AND table_name IN ('savings_goals', 'transfers', 'transfer_templates', "
            "'transfer_ended_accounts', 'goal_splits', 'goal_split_parts') ORDER BY 1, 2",
            "SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid) "
            "FROM pg_constraint WHERE connamespace = 'budget'::regnamespace ORDER BY 1, 2",
            "SELECT indexname, indexdef FROM pg_indexes "
            "WHERE schemaname = 'budget' ORDER BY 1",
            "SELECT tgname FROM pg_trigger WHERE NOT tgisinternal ORDER BY 1",
        )
    ]


def _stored():
    """Every row of the four tables that were there, without what the migration adds."""
    return {
        table: [
            {name: value for name, value in row.items() if name not in added}
            for row in db.session.execute(
                text(f"SELECT * FROM budget.{table} ORDER BY id"),
            ).mappings()
        ]
        for table, added in _ADDED.items()
    }


def _said():
    """What each goal says of its account's money, by name."""
    return {
        name: (rest, figure) for name, rest, figure in db.session.execute(text(
            "SELECT name, takes_the_rest, put_in_by_hand FROM budget.savings_goals"
        ))
    }


@pytest.fixture(name="accounts")
def _goals_of_every_kind(seed_user):
    """Two goals on one account, the older of two retired on another, and one on a debt."""
    shared, retired = (
        create_savings_account(seed_user, db.session, name, Decimal("900.00"))
        for name in ("Shared", "Retired")
    )
    card = a_visa(seed_user)
    a_goal(shared, "Emergency")
    trip = a_named_goal(shared, "Trip", "200.00")
    a_goal(retired, "Old car", is_active=False)
    a_goal(retired, "Car")
    a_named_goal(card, "Pay down")
    for_the_trip = a_split(shared, (trip, None)).id
    db.session.add(TransferTemplate(
        user_id=shared.user_id, name="Put by", newest_from_account_id=retired.id,
        newest_to_account_id=shared.id, to_goal_split_id=for_the_trip,
        ended_accounts=[TransferEndedAccounts(
            until_day=date(2026, 2, 28), from_account_id=retired.id,
            to_account_id=shared.id, to_goal_split_id=for_the_trip,
        )],
    ))
    db.session.commit()
    return shared, retired, card


@pytest.mark.usefixtures("accounts")
def test_the_round_trip():
    """Down drops it all, up makes it again, and nothing that was there moves either way."""
    shape, stored = _shape(), _stored()
    assert [len(rows) for rows in stored.values()] == [5, 0, 1, 1]
    assert {("audit_goal_splits",), ("audit_goal_split_parts",)} <= set(shape[3])

    run_migration_callable(_MIGRATION.downgrade, db.session)
    assert _stored() == stored
    left = str(_shape())
    for name in ("goal_split", "takes_the_rest", "put_in_by_hand", "the_rest"):
        assert name not in left

    run_migration_callable(_MIGRATION.upgrade, db.session)
    assert _shape() == shape
    assert _stored() == stored


@pytest.mark.usefixtures("accounts")
def test_what_each_goal_there_becomes():
    """The oldest active goal of an account that is no debt has the rest; no other has a cent."""
    run_migration_callable(_MIGRATION.downgrade, db.session)
    run_migration_callable(_MIGRATION.upgrade, db.session)

    nothing = Decimal("0.00")
    assert _said() == {
        "Emergency": (True, nothing),
        "Trip": (False, nothing),
        "Old car": (False, nothing),
        "Car": (True, nothing),
        "Pay down": (False, nothing),
    }
