"""
Shekel Budget App -- migration ``f2d8b6a4c935``: a No is kept with the balance it is about

step#7183, task#7213.  What is pinned, on this test's own clone:

* the UPGRADE makes the table, audited, and writes the balance each automatic payment was
  answered No about, and none for a payment with an amount of its own;
* the DOWNGRADE drops it where the payments still say every answer, changing none of them, and
  refuses, naming the card, where one stands in the table alone;
* the table holds an answer to the card's own balance, and one to a balance.
"""

from datetime import date

import pytest
import sqlalchemy

from app.extensions import db
from app.models.transfer import Transfer
from app.models.unexplained_drop_answer import UnexplainedDropAnswer
from app.services import cash_ledger
from tests._card_payments import one_off_payment, payday_payoff, payment_due
from tests._card_terms import a_visa
from tests._test_helpers import (
    load_migration_module,
    run_migration_callable,
)
from tests._typed_balances import true_up_card
from tests.test_routes.test_card_row_with_no_date import _held_at

_MIGRATION = load_migration_module("f2d8b6a4c935_a_no_is_kept_with_its_balance.py")

_JAN_16 = date(2026, 1, 16)
_JAN_30 = date(2026, 1, 30)

_PARTS = (
    "SELECT to_regclass('budget.unexplained_drop_answers') IS NOT NULL, "
    "EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'audit_unexplained_drop_answers')"
)


def _parts():
    """Whether the table and its audit trigger each exist."""
    return tuple(db.session.execute(sqlalchemy.text(_PARTS)).one())


def _kept():
    """Every answer stored, as ``(card, balance)``."""
    return sorted(tuple(row) for row in db.session.execute(sqlalchemy.text(
        "SELECT account_id, anchor_id FROM budget.unexplained_drop_answers"
    )))


def _payments():
    """Every transfer's row, read off the table."""
    return [dict(row) for row in db.session.execute(
        sqlalchemy.text("SELECT * FROM budget.transfers ORDER BY id"),
    ).mappings()]


@pytest.fixture(name="on_jan_16", autouse=True)
def _on_jan_16():
    """Today is Jan 16."""
    with _held_at(_JAN_16):
        yield


@pytest.fixture(name="said_no")
def _said_no(seed_user, seed_periods):
    """A card, and the two balances its automatic payment and a $50.00 one say they are not in."""
    card = a_visa(seed_user)
    automatic = payment_due(payday_payoff(seed_user, card), _JAN_16)
    of_its_own = one_off_payment(seed_user, card, seed_periods[1], "50.00", _JAN_30)
    true_up_card(card, "300.00", date(2026, 1, 15))
    true_up_card(card, "200.00", _JAN_16)
    first, last = [fact.anchor_id for fact in cash_ledger.cash_anchor_facts(card.id)][-2:]
    automatic.after_balance_id, of_its_own.after_balance_id = first, last
    db.session.add(UnexplainedDropAnswer(account_id=card.id, anchor_id=first))
    db.session.commit()
    return card, automatic.id, first, last


def test_down_and_up_again(said_no):
    """The automatic payment's answer comes back, and the $50.00 one's says nothing of a drop."""
    card, _automatic, first, _last = said_no
    before = _payments()
    assert _parts() == (True, True)

    run_migration_callable(_MIGRATION.downgrade, db.session)
    assert _parts() == (False, False)
    assert _payments() == before

    run_migration_callable(_MIGRATION.upgrade, db.session)
    assert _parts() == (True, True)
    assert _kept() == [(card.id, first)]
    assert _payments() == before


def test_down_refuses_where_an_answer_stands_alone(said_no):
    """$75.00 typed over the payment since: the code before would ask again, so it stays."""
    card, automatic, first, _last = said_no
    db.session.execute(
        sqlalchemy.text(
            "UPDATE budget.transfers SET amount = 75, amount_source_id = NULL WHERE id = :id"
        ), {"id": automatic},
    )
    db.session.commit()

    with pytest.raises(RuntimeError, match=rf"card {card.id} \(balance {first}\)"):
        run_migration_callable(_MIGRATION.downgrade, db.session)
    db.session.rollback()

    assert _parts() == (True, True)
    assert _kept() == [(card.id, first)]


@pytest.mark.parametrize(("of_the_card", "constraint"), [
    pytest.param(False, "fk_unexplained_drop_answers_anchor", id="another_accounts_balance"),
    pytest.param(True, "uq_unexplained_drop_answers_anchor", id="answered_twice"),
])
def test_what_it_holds(seed_user, said_no, of_the_card, constraint):
    """An answer names its own card's balance, once."""
    card, automatic, first, _last = said_no
    checking = cash_ledger.cash_anchor_facts(seed_user["account"].id)[-1]
    assert db.session.get_one(Transfer, automatic).after_balance_id == first
    db.session.add(UnexplainedDropAnswer(
        account_id=card.id, anchor_id=first if of_the_card else checking.anchor_id,
    ))

    with pytest.raises(sqlalchemy.exc.IntegrityError, match=constraint):
        db.session.commit()
    db.session.rollback()
