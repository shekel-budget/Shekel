"""
Shekel Budget App -- migration ``a7c4e9b2d6f1``: the balance a card payment came after

task#5093.  What is pinned, on this test's own clone:

* the DOWNGRADE drops the column with its key and index, and moves nothing else on the row;
* the UPGRADE adds all three and names no balance on a payment already stored, so each goes
  on being read by its dates, and it holds the key it adds to the payment's own card.
"""

from datetime import date
from decimal import Decimal

import pytest
import sqlalchemy

from app.extensions import db
from app.services import transfer_service
from tests._card_charges import plan_charge
from tests._card_payments import payday_payoff, payment_due
from tests._card_terms import a_visa
from tests._test_helpers import (
    freeze_today,
    load_migration_module,
    run_migration_callable,
)
from tests._typed_balances import true_up_card

_MIGRATION = load_migration_module(
    "a7c4e9b2d6f1_the_balance_a_card_payment_came_after.py",
)

_JAN_3 = date(2026, 1, 3)
_JAN_16 = date(2026, 1, 16)

_PARTS = (
    "SELECT "
    "EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'budget' "
    "AND table_name = 'transfers' AND column_name = 'after_balance_id'), "
    "EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_transfers_after_balance'), "
    "EXISTS (SELECT 1 FROM pg_indexes WHERE indexname = 'idx_transfers_after_balance')"
)


def _parts():
    """Whether the column, its key and its index each exist."""
    return tuple(db.session.execute(sqlalchemy.text(_PARTS)).one())


def _stored(transfer_id):
    """*transfer_id*'s whole row, read off the table."""
    return dict(db.session.execute(
        sqlalchemy.text("SELECT * FROM budget.transfers WHERE id = :id"),
        {"id": transfer_id},
    ).mappings().one())


def test_down_and_up_again(app, seed_user, seed_periods, monkeypatch):
    """A payoff marked the day its balance was typed: down drops the name, up leaves it NULL."""
    with app.app_context():
        freeze_today(monkeypatch, _JAN_16)
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        row = payment_due(payday_payoff(seed_user, card), _JAN_16)
        true_up_card(card, "800.00", _JAN_16)
        transfer_service.settle_transfer(row.id, row.user_id)
        db.session.commit()
        transfer_id = row.id
        before = _stored(transfer_id)
        assert before["after_balance_id"] is not None
        assert before["settled_figure"] == Decimal("800.00")

        run_migration_callable(_MIGRATION.downgrade, db.session)
        assert _parts() == (False, False, False)
        assert _stored(transfer_id) == {
            column: value for column, value in before.items()
            if column != "after_balance_id"
        }

        run_migration_callable(_MIGRATION.upgrade, db.session)
        assert _parts() == (True, True, True)
        assert _stored(transfer_id) == {**before, "after_balance_id": None}

        other_balance = db.session.execute(sqlalchemy.text(
            "SELECT id FROM budget.account_anchor_history WHERE account_id = :account"
        ), {"account": seed_user["account"].id}).scalars().first()
        with pytest.raises(
            sqlalchemy.exc.IntegrityError, match="fk_transfers_after_balance",
        ):
            db.session.execute(sqlalchemy.text(
                "UPDATE budget.transfers SET after_balance_id = :balance WHERE id = :id"
            ), {"balance": other_balance, "id": transfer_id})
        db.session.rollback()
