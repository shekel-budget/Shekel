"""
Shekel Budget App -- migration ``e1f7a3c95b28``: the balance a payment was not yet out of

step#6528, task#6765 (**ruling#6763**).  What is pinned, on this test's own clone:

* the DOWNGRADE drops the column with its key, index and checks, and moves nothing else on the
  row;
* the UPGRADE adds them all and names no balance on a payment already stored, so each goes on
  being read by its day;
* what the database refuses: another account's balance, the card's side, and the balance the same
  record says had shown the money.
"""

from datetime import date
from decimal import Decimal

import pytest
import sqlalchemy

from app.extensions import db
from app.services import cash_ledger, money_writer, transfer_service
from app.services.transfer_legs import transfer_sides
from tests._events import event_of
from tests._test_helpers import (
    freeze_today,
    load_migration_module,
    run_migration_callable,
)
from tests.test_routes.test_a_typed_payoff_asks_about_the_balance import _checking_typed
from tests.test_services.test_card_payment_follows_what_is_owed import _true_up
from tests.test_services.test_card_payment_price import _card, _one_off

_MIGRATION = load_migration_module(
    "e1f7a3c95b28_the_balance_a_payment_was_not_yet_out_of.py",
)

_JAN_13 = date(2026, 1, 13)

_PARTS = (
    "SELECT "
    "EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'budget' "
    "AND table_name = 'transaction_entries' AND column_name = 'after_balance_id'), "
    "EXISTS (SELECT 1 FROM pg_indexes WHERE indexname = 'idx_transaction_entries_after_balance'), "
    "(SELECT count(*) FROM pg_constraint WHERE conname LIKE '%transaction_entries_after_balance%')"
)


def _parts():
    """Whether the column and its index exist, and how many of its key and checks do."""
    return tuple(db.session.execute(sqlalchemy.text(_PARTS)).one())


def _records():
    """Every payment record's whole row, read off the table, the paying side's first."""
    return [dict(row) for row in db.session.execute(sqlalchemy.text(
        "SELECT * FROM budget.transaction_entries ORDER BY expense_transfer_id NULLS LAST"
    )).mappings()]


@pytest.fixture(name="paid")
def _a_payment_not_yet_out(app, seed_user, seed_periods, monkeypatch):
    """$200.00 paid on Jan 13 and not yet out of the $2,000.00 typed for checking that day."""
    with app.app_context():
        freeze_today(monkeypatch, _JAN_13)
        card = _card(seed_user)
        row = _one_off(seed_user, card, seed_periods[0], "200.00", _JAN_13)
        _checking_typed(seed_user, "2000.00", _JAN_13)
        _true_up(card, "0.00", _JAN_13)
        transfer_service.settle_transfer(row.id, row.user_id)
        money_writer.not_in_balance(
            transfer_sides(row)[0].record.id,
            cash_ledger.governing_anchor(seed_user["account"].id).anchor_id,
        )
        db.session.commit()
        yield row


def test_down_and_up_again(paid):
    """Down drops the name and nothing else; up leaves it NULL."""
    before = _records()
    assert [row["after_balance_id"] is None for row in before] == [False, True]
    assert event_of(paid).amount == Decimal("200.00")

    run_migration_callable(_MIGRATION.downgrade, db.session)
    assert _parts() == (False, False, 0)
    assert _records() == [
        {column: value for column, value in row.items() if column != "after_balance_id"}
        for row in before
    ]

    run_migration_callable(_MIGRATION.upgrade, db.session)
    assert _parts() == (True, True, 3)
    assert _records() == [{**row, "after_balance_id": None} for row in before]


@pytest.mark.parametrize(("change", "refused_by"), [
    (
        "UPDATE budget.transaction_entries SET after_balance_id = :cards "
        "WHERE expense_transfer_id = :id",
        "fk_transaction_entries_after_balance",
    ),
    (
        "UPDATE budget.transaction_entries SET after_balance_id = :cards "
        "WHERE income_transfer_id = :id",
        "ck_transaction_entries_after_balance_paying_side",
    ),
    (
        "UPDATE budget.transaction_entries SET reconciled_by_id = after_balance_id "
        "WHERE expense_transfer_id = :id",
        "ck_transaction_entries_after_balance_not_shown",
    ),
], ids=["another account's", "the card's side", "the one that showed it"])
def test_what_it_refuses(paid, change, refused_by):
    """Each state no door writes, sent straight to the table."""
    cards = cash_ledger.governing_anchor(paid.to_account_id).anchor_id
    with pytest.raises(sqlalchemy.exc.IntegrityError, match=refused_by):
        db.session.execute(sqlalchemy.text(change), {"cards": cards, "id": paid.id})
    db.session.rollback()
