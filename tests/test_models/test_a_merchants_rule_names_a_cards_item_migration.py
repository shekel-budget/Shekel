"""
Shekel Budget App -- a merchant's rule can name a card's own item (step#1247)

Revision ``f2a7c5e1d843`` (task#6725, ruling#6720) adds
``budget.merchant_rules.card_item_kind_id``, its key onto
``ref.card_item_kinds`` and the check that keeps it an answer alone.  Graded
here, on this test's clone:

* down and up on a database holding a rule of each older answer: every rule
  keeps every column it had, and the column, its key and its check come back
  as they were;
* down refuses while a rule names a kind, saying how many, and drops nothing.
"""

import pytest
from sqlalchemy import text

from app.enums import CardItemKindEnum
from app.extensions import db
from app.models.merchant_rule import MerchantRule
from app.services.statement_match import RuleAnswer
from tests._card_items import RULE_KIND_MIGRATION
from tests._test_helpers import run_migration_callable
from tests.test_services.test_statement_match._builders import (
    a_rule,
    a_transaction,
)

#: What each rule holds but for the column this revision is about.
_RULES = text(
    "SELECT id, user_id, account_id, merchant_id, template_id, envelope_name, "
    "category_id, income_category_id, never_a_purchase, created_at, updated_at "
    "FROM budget.merchant_rules ORDER BY id"
)


def _made():
    """The column, the key and the check of the revision, as the database holds them."""
    return (
        db.session.execute(text(
            "SELECT data_type, is_nullable, column_default "
            "FROM information_schema.columns WHERE table_schema = 'budget' "
            "AND table_name = 'merchant_rules' "
            "AND column_name = 'card_item_kind_id'"
        )).all(),
        dict(db.session.execute(text(
            "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conrelid = 'budget.merchant_rules'::regclass "
            "AND conname LIKE '%card_item%'"
        )).all()),
    )


def _down():
    """Run the revision's downgrade."""
    run_migration_callable(RULE_KIND_MIGRATION.downgrade, db.session)


def _up():
    """Run the revision's upgrade."""
    run_migration_callable(RULE_KIND_MIGRATION.upgrade, db.session)


def test_down_and_up_keeps_every_older_answer(app, seed_user):
    """One rule of each answer there was, whole on both sides of it."""
    with app.app_context():
        category_id = seed_user["categories"]["Groceries"].id
        a_rule(seed_user, "Food Lion", template_id=a_transaction(
            seed_user, name="Groceries", is_envelope=True,
        ).template_id)
        a_rule(
            seed_user, "Lowe's", envelope_name="Yard", category_id=category_id,
        )
        a_rule(seed_user, "Dividend", income_category_id=category_id)
        a_rule(seed_user, "Capital One")
        a_rule(seed_user, "Amazon", always_ask=True)
        db.session.commit()
        at_head, rules = _made(), db.session.execute(_RULES).all()
        assert at_head[0] == [("integer", "YES", None)]
        assert set(at_head[1]) == {
            "fk_merchant_rules_card_item_kind_id",
            "ck_merchant_rules_card_item_alone",
        }
        db.session.commit()

        _down()

        assert _made() == ([], {})
        assert db.session.execute(_RULES).all() == rules

        _up()

        assert _made() == at_head
        assert db.session.execute(_RULES).all() == rules
        assert {
            RuleAnswer.of(rule) for rule in db.session.query(MerchantRule)
        } == set(RuleAnswer) - {RuleAnswer.CARD_ITEM}


def test_down_refuses_while_a_rule_names_a_kind(app, seed_user):
    """The column is the whole of that answer, so dropping it would lose two of them."""
    with app.app_context():
        a_rule(seed_user, "Interest Charge", card_item=CardItemKindEnum.INTEREST)
        a_rule(seed_user, "Late Fee", card_item=CardItemKindEnum.FEE)
        a_rule(seed_user, "Capital One")
        db.session.commit()
        at_head = _made()
        db.session.commit()

        with pytest.raises(
            RuntimeError, match=r"2 standing merchant rule\(s\) file a card's",
        ):
            _down()
        db.session.rollback()

        assert _made() == at_head
        assert db.session.query(MerchantRule).count() == 3
