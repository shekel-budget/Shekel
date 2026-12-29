"""Repeating items stated at a price, and a row of one its owner re-priced."""

from decimal import Decimal

from app.extensions import db
from app.models.ref import TransactionType
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services import recurrence_engine
from app.services.balance_at import BalanceContext
from app.services.generation_schedule import GenerationSchedule
from tests._test_helpers import (
    all_periods,
    leftover_answer_for,
    make_cadence_rule,
    repriced_by_the_owner,
    state_template_price,
)


def priced_template(seed_user, name="Rent", amount="1200.00",
                    txn_type="Expense", cadence=None):
    """Create a transaction template for the test user.

    Args:
        seed_user: The seed_user fixture dict.
        name: Template name.
        amount: Default amount string.
        txn_type: 'income' or 'expense'.
        cadence: A ``tests.oracles.recurrence_baseline`` cadence constant,
            or ``None`` for a template that does not repeat.

    Returns:
        TransactionTemplate: the created template.
    """
    txn_type_obj = db.session.query(TransactionType).filter_by(name=txn_type).one()
    category = seed_user["categories"]["Rent"]

    template = TransactionTemplate(
        user_id=seed_user["user"].id,
        newest_account_id=seed_user["account"].id,
        category_id=category.id,
        transaction_type_id=txn_type_obj.id,
        leftover_answer_id=leftover_answer_for(),
        name=name,
    )
    db.session.add(template)
    db.session.flush()
    state_template_price(template, Decimal(amount))
    if cadence:
        # Authored through the write door, which is what plan step R7c-b made
        # the only way to make a rule: ``unit_id``, ``placement_id``,
        # ``shift_id`` and ``starts_on`` are ``NOT NULL``, so naming a pattern
        # and nothing else no longer produces a row.  ONTO the template, which
        # plan step R-F6 made the order: the rule carries its owner's FK, so
        # the definition has to exist first.
        make_cadence_rule(template, cadence)
    db.session.commit()
    return template


def last_row_repriced(seed_user, template, amount="1500.00"):
    """Generate a template's instances and override the latest (future) one.

    The latest instance is comfortably on or after today, so it sits inside
    the update route's regeneration window and a subsequent amount-change
    edit collides with it.  Returns the committed override Transaction
    (is_override=True, carrying its own ``amount``).
    """
    scenario = seed_user["scenario"]
    periods = all_periods(seed_user["user"].id)
    recurrence_engine.generate_for_template(template, GenerationSchedule.for_period_ids(
        BalanceContext.build(template.user_id), {p.id for p in periods},
    ), scenario.id)
    db.session.flush()
    txn = (
        db.session.query(Transaction)
        .filter_by(template_id=template.id)
        .order_by(Transaction.due_date.desc())
        .first()
    )
    repriced_by_the_owner(txn, amount)
    db.session.commit()
    return txn
