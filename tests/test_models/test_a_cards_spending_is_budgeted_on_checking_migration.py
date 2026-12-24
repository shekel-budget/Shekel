"""Migration ``c6e1d4f8a27b`` -- a card's spending is budgeted on Checking.

task#5051 of ``bank_import:X-hf`` (step#1242).  What each new key
refuses is ``test_statement_match_schema``'s; what a card's statement does with
them is ``test_a_cards_statement``'s.  These cases drive the revision's own two
callables over a database that HOLDS rows (the template is built empty, so the
backfill's join would otherwise reach none) and grade its claims about itself:
the backfill takes each act's own owner, the round trip leaves the schema it
found, and the downgrade refuses exactly the rows the old keys cannot hold.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import text

from app.extensions import db
from app.models.merchant import Merchant
from app.models.merchant_rule import MerchantRule
from app.models.statement_match import StatementMatch, StatementMatchCreation
from tests._card_items import (
    down_past_the_card_items,
    up_past_the_card_items,
)
from tests._test_helpers import (
    create_account_of_type,
    generate_row_of,
    load_migration_module,
    make_expense_template,
    run_migration_callable as _run,
)

_MIGRATION = load_migration_module(
    "c6e1d4f8a27b_a_cards_spending_is_budgeted_on_checking.py",
)

#: The NEWER revision that put back one of the two superkeys this one drops
#: (task#5575): a card's Cash back item names its definition by
#: ``uq_transaction_templates_id_account``.  This revision's downgrade makes
#: that superkey itself, so the round trip steps the newer one down FIRST,
#: before it reads the schema this revision left, and up LAST.
_M_ITEM = load_migration_module("b5c8e2d7f914_a_card_owns_one_cash_back_item.py")

#: The newer revision that names a definition by the superkey this one adds,
#: ``uq_transaction_templates_id_user`` (task#6655: one paycheck's choice for
#: money left over), so it steps down before this one and up after it.
_M_CHOICE = load_migration_module("d4b7e1a90c36_one_paycheck_can_differ.py")

#: The three revisions above that hold a made transfer's record to the owner
#: column this revision's downgrade drops, newest first (task#5267's transfer
#: key and the two checks written over it since).  The round trip steps down
#: through them first and back up after, as the chain does.
_ABOVE = tuple(load_migration_module(name) for name in (
    "e11ecf940de6_a_record_of_a_made_transfer_keeps_its_definitions_revision.py",
    "b5e1d8c3a7f2_a_record_an_act_was_handed_says_so.py",
    "846687c4c05e_an_act_can_record_the_transfer_it_made.py",
))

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
    match = StatementMatch(
        account_id=account.id, user_id=bundle["user"].id,
        filed_at_import=False,
    )
    db.session.add(match)
    db.session.flush()
    creation = StatementMatchCreation(
        match_id=match.id, account_id=account.id,
        user_id=bundle["user"].id, transaction_id=row.id,
        created_version_id=1,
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


class TestBothDirections:
    """Down puts the account keys back, and up moves them to the owner again."""

    def test_the_round_trip_leaves_the_schema_and_the_rows_it_found(
        self, app, db, seed_user, seed_second_user,
    ):
        """TWO owners, so a backfill writing one constant cannot pass.

        **It steps down through the revisions above first and back up last**
        (task#5267): this revision's downgrade drops the owner column, which
        would take their transfer key and checks with it and leave this
        upgrade unable to put them back.  ``after`` is therefore the schema
        just above THIS revision, which is what the round trip grades.
        Developer confirmation 2026-12-21 (rule 5), asked with that
        migration: "Approve the step-down".
        """
        owners = {}
        for bundle in (seed_user, seed_second_user):
            row = _an_envelope(bundle)
            creation = _an_act_that_made(bundle, row, bundle["account"])
            _an_answer_naming(bundle, row, bundle["account"])
            owners[creation.id] = bundle["user"].id
        assert len(set(owners.values())) == 2
        at_head = _constraints()
        down_past_the_card_items(db.session)
        _run(_M_CHOICE.downgrade, db.session)
        _run(_M_ITEM.downgrade, db.session)
        for newer in _ABOVE:
            _run(newer.downgrade, db.session)
        after = _constraints()

        _run(_MIGRATION.downgrade, db.session)

        before = _constraints()
        assert {name: before[name] for name in before.keys() - after.keys()} == {
            "fk_merchant_rules_template_account": (
                "FOREIGN KEY (template_id, account_id) REFERENCES "
                "budget.transaction_templates(id, account_id) ON DELETE CASCADE"
            ),
            "fk_statement_match_creations_transaction_account": (
                "FOREIGN KEY (transaction_id, account_id) REFERENCES "
                "budget.transactions(id, account_id) ON DELETE CASCADE"
            ),
            "uq_transaction_templates_id_account": "UNIQUE (id, account_id)",
            "uq_transactions_id_account": "UNIQUE (id, account_id)",
        }
        gone = {name: after[name] for name in after.keys() - before.keys()}
        # PostgreSQL 18 names each NOT NULL; the dropped column's goes with it.
        gone = {
            name: text_ for name, text_ in gone.items()
            if not text_.startswith("NOT NULL")
        }
        assert gone == {
            "fk_merchant_rules_template_owner": (
                "FOREIGN KEY (template_id, user_id) REFERENCES "
                "budget.transaction_templates(id, user_id) ON DELETE CASCADE"
            ),
            "fk_statement_match_creations_owner": (
                "FOREIGN KEY (account_id, user_id) REFERENCES "
                "budget.accounts(id, user_id) ON DELETE CASCADE"
            ),
            "fk_statement_match_creations_transaction_owner": (
                "FOREIGN KEY (transaction_id, user_id) REFERENCES "
                "budget.transactions(id, user_id) ON DELETE CASCADE"
            ),
            "uq_transaction_templates_id_user": "UNIQUE (id, user_id)",
        }

        _run(_MIGRATION.upgrade, db.session)

        assert _constraints() == after
        assert dict(db.session.execute(text(
            "SELECT id, user_id FROM budget.statement_match_creations"
        )).all()) == owners
        assert db.session.execute(text(
            "SELECT is_nullable FROM information_schema.columns "
            " WHERE table_schema = 'budget' AND column_name = 'user_id' "
            "   AND table_name = 'statement_match_creations'"
        )).scalar() == "NO"

        for newer in reversed(_ABOVE):
            _run(newer.upgrade, db.session)
        _run(_M_ITEM.upgrade, db.session)
        _run(_M_CHOICE.upgrade, db.session)
        up_past_the_card_items(db.session)

        assert _constraints() == at_head


class TestTheDowngradeRefuses:
    """What the old keys cannot hold is the owner's to undo, never a downgrade's."""

    def test_while_a_cards_answer_names_a_checking_envelope(
        self, app, db, seed_user,
    ):
        """One answer and no act: each count is stated on its own."""
        _an_answer_naming(seed_user, _an_envelope(seed_user), _a_card(seed_user))
        held = _constraints()

        with pytest.raises(
            RuntimeError, match=r"^1 merchant answer\(s\).* and 0 statement",
        ):
            _run(_MIGRATION.downgrade, db.session)

        assert _constraints() == held

    def test_while_a_cards_act_made_a_checking_envelope(
        self, app, db, seed_user,
    ):
        """One act and no answer."""
        _an_act_that_made(seed_user, _an_envelope(seed_user), _a_card(seed_user))
        held = _constraints()

        with pytest.raises(
            RuntimeError, match=r"^0 merchant answer\(s\).* and 1 statement",
        ):
            _run(_MIGRATION.downgrade, db.session)

        assert _constraints() == held
