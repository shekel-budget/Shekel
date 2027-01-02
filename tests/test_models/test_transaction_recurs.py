"""
Shekel Budget App -- ``recurs``: whether an item repeats, and whether a schedule wrote a row

``TransactionTemplate.recurs`` states whether a definition has a recurrence
rule (plan step ``balance:X-bi-7a``).  ``Transaction.recurs`` states whether a
schedule wrote the row, which its item cannot say: one that repeats holds
purchases somebody added beside its schedule's bills (task#8006, ruling#7985).
What is pinned here is the two accessors: what each answers on each shape, and
that neither class-level name can key a query (a plain property compares
``False`` to everything, so ``filter_by(recurs=True)`` would return no rows
with no error -- the silent shape ``_derived_flag`` exists to refuse).
"""
import operator
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services.one_off import place_row_of
from tests._test_helpers import (
    bare_expense_template,
    clear_the_schedule,
    derived_span,
    generate_row_of,
    make_every_period_rule,
    make_expense_template,
    one_off_row_of,
    row_to_place,
)


def _row_fields(seed_user, period):
    """The kwargs the one-off builder below takes."""
    return {
        "name": "One-off",
        "amount": Decimal("100.00"),
        "user_id": period.user_id,
        "account_id": seed_user["account"].id,
        "scenario_id": seed_user["scenario"].id,
        "transaction_type_id": ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        "category_id": list(seed_user["categories"].values())[0].id,
    }


def _placed(seed_user, period):
    """Place and commit a one-off's row through the producer."""
    txn = one_off_row_of(period, **_row_fields(seed_user, period))
    db.session.commit()
    return txn


class TestTheDefinitionAnswers:
    """``TransactionTemplate.recurs`` is the rule's presence, nothing else."""

    def test_a_definition_with_a_rule_recurs(self, app, seed_user):
        """The every-paycheck builder's definition answers True."""
        with app.app_context():
            template = make_expense_template(db.session, seed_user)
            db.session.commit()
            assert template.recurrence_rule is not None
            assert template.recurs is True

    def test_a_definition_with_no_rule_does_not(self, app, seed_user):
        """A definition born without a cadence answers False."""
        with app.app_context():
            template = bare_expense_template(db.session, seed_user)
            db.session.commit()
            assert template.recurs is False

    def test_clearing_the_rule_flips_the_answer(self, app, seed_user):
        """A cleared schedule (``clear_the_schedule``) is read live.

        A definition's rule can go after the definition was read, so the
        answer must follow the rule as it stands and never a cached reading
        of it.
        """
        with app.app_context():
            template = make_expense_template(db.session, seed_user)
            db.session.commit()
            assert template.recurs is True
            clear_the_schedule(template)
            db.session.commit()
            db.session.expire_all()
            assert db.session.get(TransactionTemplate, template.id).recurs is False

    def test_authoring_a_rule_onto_a_bare_definition_flips_it_back(self, app, seed_user):
        """*Make this repeat* is the other direction, and it reads the same."""
        with app.app_context():
            template = bare_expense_template(db.session, seed_user)
            assert template.recurs is False
            make_every_period_rule(template)
            db.session.commit()
            assert template.recurs is True


class TestTheRowSaysForItself:
    """``Transaction.recurs`` is whether a schedule wrote the row, and not its item's answer."""

    def test_a_generated_row_recurs(self, app, seed_user, seed_periods_today):
        """The engine's row of a recurring definition answers True."""
        with app.app_context():
            template = make_expense_template(db.session, seed_user)
            row = generate_row_of(template, seed_periods_today[0])
            db.session.commit()
            assert row.template_id == template.id
            assert row.recurs is True
            assert row.is_placed is False

    def test_one_added_to_an_item_that_repeats_does_not(
        self, app, seed_user, seed_periods_today,
    ):
        """A second purchase beside the schedule's bill, of the same item (ruling#7985)."""
        with app.app_context():
            template = make_expense_template(db.session, seed_user)
            bill = generate_row_of(template, seed_periods_today[0])
            added = place_row_of(
                template, derived_span(seed_periods_today[0]), row_to_place("25.00"),
                scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()
            assert template.recurs is True
            assert (bill.recurs, bill.is_placed) == (True, False)
            assert (added.recurs, added.is_placed) == (False, True)

    def test_a_rule_less_definitions_row_does_not(self, app, seed_user, seed_periods_today):
        """A one-time item's row: it names an item, and no schedule wrote it."""
        with app.app_context():
            template = make_expense_template(db.session, seed_user)
            row = generate_row_of(template, seed_periods_today[0])
            clear_the_schedule(template)
            db.session.commit()
            db.session.expire_all()
            row = db.session.get(Transaction, row.id)
            assert row.template_id == template.id
            assert row.recurs is False

    def test_the_row_refuses_assignment(self, app, seed_user, seed_periods_today):
        """A derivation with no setter; a write would shadow the descriptor."""
        with app.app_context():
            row = _placed(seed_user, seed_periods_today[0])
            with pytest.raises(AttributeError):
                row.recurs = True
            assert row.recurs is False


class TestNeitherNameKeysAQuery:
    """The class-level name refuses to BUILD a query, on both models.

    Five spellings each, the shape ``test_transaction_flag_resolution`` pins
    for the sealed flags: a plain property at class level would let every
    one of them build and match nothing.  The definition's is the one a
    reader would reach for first -- *the recurring definitions on this
    account* is exactly the account-delete refusal's question -- and it
    loads and asks instead.
    """

    @pytest.mark.parametrize("model", [Transaction, TransactionTemplate])
    def test_a_query_keyed_on_recurs_refuses_to_build(self, app, model):
        """Every spelling of a query over ``recurs`` raises at BUILD time."""
        with app.app_context():
            with pytest.raises(TypeError, match="cannot key a query"):
                db.session.query(model).filter_by(recurs=True)
            with pytest.raises(TypeError, match="cannot key a query"):
                operator.eq(model.recurs, True)
            with pytest.raises(TypeError, match="cannot key a query"):
                model.recurs.is_(True)
            with pytest.raises(TypeError, match="cannot key a query"):
                bool(model.recurs)
            with pytest.raises(TypeError, match="cannot key a query"):
                db.session.query(model).filter(model.recurs)
