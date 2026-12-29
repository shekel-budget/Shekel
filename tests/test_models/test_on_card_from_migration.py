"""
Shekel Budget App -- migration ``f6d3a9c1e7b4``: the day a row came onto its card

task#4810, **ruling#4836**.  What is pinned, on this test's own clone:

* the UPGRADE saves, for a repeating row already on a card, the earlier of its due date
  and the day it was created in New York, so the row's date stands; and leaves NULL every
  row no card counts from such a day: one on checking, an envelope's, a row of a
  definition that does not repeat, and the payment the card works out;
* the DOWNGRADE drops both columns and moves no due date.
"""

from datetime import date
from decimal import Decimal

import sqlalchemy

from app import ref_cache
from app.enums import CardPaymentModeEnum, TxnTypeEnum
from app.extensions import db
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.services import recurrence_engine, transfer_recurrence
from app.services.balance_at import BalanceContext
from app.services.generation_schedule import GenerationSchedule
from tests._card_payments import worked_out_payment
from tests._card_terms import a_visa
from tests._test_helpers import (
    create_account_of_type,
    load_migration_module,
    make_every_period_rule,
    one_off_row_of,
    run_migration_callable,
    leftover_answer_for,
    with_the_envelope_flag_back,
)

_MIGRATION = load_migration_module("f6d3a9c1e7b4_the_day_a_row_came_onto_its_card.py")

_JAN_16 = date(2026, 1, 16)
_JAN_30 = date(2026, 1, 30)


def _has_column(table):
    """Whether ``budget.<table>.on_card_from`` exists."""
    return db.session.execute(sqlalchemy.text(
        "SELECT EXISTS (SELECT 1 FROM information_schema.columns "
        "WHERE table_schema = 'budget' AND table_name = :table "
        "AND column_name = 'on_card_from')"
    ), {"table": table}).scalar()


def _generated(seed_user, engine, template):
    """*template*, repeating every paycheck, its rows written by *engine*."""
    make_every_period_rule(template)
    db.session.flush()
    engine.generate_for_template(
        template,
        GenerationSchedule.for_pass(BalanceContext.build(template.user_id)),
        seed_user["scenario"].id,
    )
    return template


def _bill(seed_user, account, name, *, is_envelope=False):
    """A bill on *account* repeating every paycheck, its rows generated."""
    template = TransactionTemplate(
        user_id=seed_user["user"].id, newest_account_id=account.id, name=name,
        category_id=seed_user["categories"]["Rent"].id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        leftover_answer_id=leftover_answer_for(is_envelope=is_envelope),
    )
    db.session.add(template)
    db.session.flush()
    return _generated(seed_user, recurrence_engine, template)


def _standing(seed_user, account, name):
    """A transfer from checking into *account* each paycheck, its rows generated."""
    template = TransferTemplate(
        user_id=seed_user["user"].id, name=name,
        newest_from_account_id=seed_user["account"].id, newest_to_account_id=account.id,
    )
    db.session.add(template)
    db.session.flush()
    return _generated(seed_user, transfer_recurrence, template)


def _rows(table, link, template):
    """``{due_date: on_card_from}`` of *template*'s rows, read off the table."""
    return {
        row.due_date: row.on_card_from
        for row in db.session.execute(sqlalchemy.text(
            f"SELECT due_date, on_card_from FROM budget.{table} "
            f"WHERE {link} = :template"
        ), {"template": template})
    }


def _created(table, link, template, at):
    """Say *template*'s rows were created *at*, an instant."""
    db.session.execute(sqlalchemy.text(
        f"UPDATE budget.{table} SET created_at = :at WHERE {link} = :template"
    ), {"at": at, "template": template})


class TestTheDayARowCameOntoItsCard:
    """Down to the shape without the column, up again over rows already there."""

    def test_a_row_on_a_card_keeps_its_date_and_no_other_row_saves_a_day(
        self, app, seed_user, seed_periods,
    ):
        """Created 03:30 UTC on Jan 23, which is Jan 22 in New York.

        The card's Jan 16 row was dated before that day, so it saves Jan 16; its
        Jan 30 row is ahead of it, so it saves Jan 22.
        """
        with app.app_context():
            card = a_visa(seed_user)
            savings = create_account_of_type(
                seed_user, db.session, "Savings", "Savings",
                observed_on=date(2026, 1, 2),
            )
            on_the_card = _bill(seed_user, card, "Streaming").id
            on_checking = _bill(seed_user, seed_user["account"], "Gym").id
            envelope = _bill(seed_user, card, "Groceries", is_envelope=True).id
            into_the_card = _standing(seed_user, card, "Extra").id
            into_savings = _standing(seed_user, savings, "Save").id
            payoff = worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE).id
            once = one_off_row_of(
                seed_periods[1], name="Gift", amount=Decimal("100.00"),
                user_id=seed_user["user"].id, account_id=card.id,
                scenario_id=seed_user["scenario"].id,
                transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            ).template_id
            db.session.commit()

            run_migration_callable(_MIGRATION.downgrade, db.session)
            assert not _has_column("transactions") and not _has_column("transfers")
            for template in (on_the_card, on_checking, envelope, once):
                _created("transactions", "template_id", template, "2026-01-23 03:30+00")
            for template in (into_the_card, into_savings, payoff):
                _created(
                    "transfers", "transfer_template_id", template, "2026-01-23 03:30+00",
                )
            run_migration_callable(
                with_the_envelope_flag_back(_MIGRATION.upgrade), db.session,
            )

            bills = _rows("transactions", "template_id", on_the_card)
            assert bills[_JAN_16] == _JAN_16
            assert bills[_JAN_30] == date(2026, 1, 22)
            sent = _rows("transfers", "transfer_template_id", into_the_card)
            assert sent[_JAN_16] == _JAN_16
            assert sent[_JAN_30] == date(2026, 1, 22)
            for template in (on_checking, envelope, once):
                rows = _rows("transactions", "template_id", template)
                assert rows and set(rows.values()) == {None}
            for template in (into_savings, payoff):
                rows = _rows("transfers", "transfer_template_id", template)
                assert rows and set(rows.values()) == {None}
