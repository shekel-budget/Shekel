"""Migration ``c6e1d4f8a27b`` -- a card's spending is budgeted on Checking.

task#5051 of ``bank_import:X-hf`` (step#1242).  What each new key
refuses is ``test_statement_match_schema``'s; what a card's statement does with
them is ``test_a_cards_statement``'s.  These cases drive the revision's own
downgrade over a database that HOLDS rows, and grade its claim about itself:
it refuses exactly the rows the old keys cannot hold.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import text

from app.extensions import db
from app.models.merchant import Merchant
from app.models.merchant_rule import MerchantRule
from app.models.statement_match import StatementMatchCreation
from tests._test_helpers import (
    a_match_of_one_purchase,
    create_account_of_type,
    generate_row_of,
    load_migration_module,
    make_expense_template,
    run_migration_callable as _run,
)

_MIGRATION = load_migration_module(
    "c6e1d4f8a27b_a_cards_spending_is_budgeted_on_checking.py",
)

#: The four tables whose constraints the revision touches.
_TABLES = (
    "merchant_rules", "statement_match_creations", "transactions",
    "transaction_templates",
)


def _constraints():
    """``{name: definition}`` of every constraint on the four tables."""
    return dict(db.session.execute(text(
        "SELECT c.conname, pg_get_constraintdef(c.oid) FROM pg_constraint c "
        "  JOIN pg_class t ON t.oid = c.conrelid "
        "  JOIN pg_namespace n ON n.oid = t.relnamespace "
        " WHERE n.nspname = 'budget' AND t.relname = ANY(:tables)"
    ), {"tables": list(_TABLES)}).all())


def _an_envelope(bundle, name="Groceries"):
    """One row of an envelope definition on *bundle*'s Checking."""
    return generate_row_of(
        make_expense_template(
            db.session, bundle, amount="200.00", name=name,
            category_key="Groceries", is_envelope=True,
        ),
        bundle["bootstrap_period"],
    )


def _an_act_that_made(bundle, row, account):
    """One act on *account*'s statement, recorded as having made *row*."""
    match = a_match_of_one_purchase(bundle, account)
    creation = StatementMatchCreation(
        match_id=match.id, account_id=account.id,
        user_id=bundle["user"].id, transaction_id=row.id,
    )
    db.session.add(creation)
    db.session.flush()
    return creation


def _an_answer_naming(bundle, row, account):
    """One merchant of *account*'s, answered with *row*'s definition."""
    merchant = Merchant(account_id=account.id, name="Corner Market")
    db.session.add(merchant)
    db.session.flush()
    rule = MerchantRule(
        account_id=account.id, user_id=bundle["user"].id,
        merchant_id=merchant.id, template_id=row.template_id,
        never_a_purchase=False,
    )
    db.session.add(rule)
    db.session.flush()
    return rule


def _a_card(bundle):
    """The owner's credit card."""
    return create_account_of_type(
        bundle, db.session, "Credit Card", "Everyday Card",
        anchor_balance=Decimal("0.00"),
    )


class TestTheDowngradeRefuses:
    """What the old keys cannot hold is the owner's to undo, never a downgrade's."""

    def test_while_a_cards_answer_names_a_checking_envelope(self, seed_user):
        """One answer and no act: each count is stated on its own."""
        _an_answer_naming(seed_user, _an_envelope(seed_user), _a_card(seed_user))
        held = _constraints()

        with pytest.raises(
            RuntimeError, match=r"^1 merchant answer\(s\).* and 0 statement",
        ):
            _run(_MIGRATION.downgrade, db.session)

        assert _constraints() == held

    def test_while_a_cards_act_made_a_checking_envelope(self, seed_user):
        """One act and no answer."""
        _an_act_that_made(seed_user, _an_envelope(seed_user), _a_card(seed_user))
        held = _constraints()

        with pytest.raises(
            RuntimeError, match=r"^0 merchant answer\(s\).* and 1 statement",
        ):
            _run(_MIGRATION.downgrade, db.session)

        assert _constraints() == held
