"""Planned rows and the books they sit on: an account whose books open before the schedule, the
rows a rule generates on it, and what a restatement or an archive may leave of them.
"""

from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import AccountOpeningSourceEnum, TxnTypeEnum
from app.extensions import db
from app.models.account_opening import AccountOpening
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import recurrence_engine, transfer_recurrence
from app.services.balance_at import BalanceContext
from app.services.generation_schedule import GenerationSchedule
from app.utils.balance_predicates import is_projected_clause
from tests._test_helpers import (
    account_never_asserted,
    leftover_answer_for,
    make_cadence_rule,
    state_template_price,
)
from tests.oracles.recurrence_baseline import EVERY_PERIOD


def schedule_over(seed_user, seed_periods):
    """Return a generation schedule over every seeded period."""
    return GenerationSchedule.for_period_ids(
        BalanceContext.build(seed_user["user"].id),
        {period.id for period in seed_periods},
    )


def account_opened_early(seed_user, name="Planned-rows account"):
    """Return a never-asserted account whose books open before the schedule."""
    account = account_never_asserted(seed_user, db.session, name=name)
    db.session.flush()
    db.session.add(AccountOpening(
        account_id=account.id,
        opened_on=date(2025, 12, 1),
        opening_equity=Decimal("0.00"),
        source_id=ref_cache.account_opening_source_id(
            AccountOpeningSourceEnum.USER_DECLARED,
        ),
    ))
    db.session.flush()
    return account


def account_with_planned_rows(seed_user, seed_periods, *, is_envelope=False):
    """Return an early-opened account and the Projected rows its rule generated.

    Every paycheck, so each row is dated on its payday; *is_envelope* makes
    the definition an envelope, whose rows the books compare on their
    paycheck's LAST day instead (ruling R-PC89).
    """
    account = account_opened_early(seed_user)
    template = TransactionTemplate(
        user_id=seed_user["user"].id,
        newest_account_id=account.id,
        category_id=seed_user["categories"]["Rent"].id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        name="Groceries" if is_envelope else "Recurring rent",
        leftover_answer_id=leftover_answer_for(is_envelope=is_envelope),
    )
    db.session.add(template)
    db.session.flush()
    state_template_price(template, Decimal("10.00"))
    make_cadence_rule(
        template, EVERY_PERIOD, starts_on=seed_periods[0].start_date,
    )
    db.session.refresh(template)
    rows = recurrence_engine.generate_for_template(
        template, schedule_over(seed_user, seed_periods), seed_user["scenario"].id,
    )
    db.session.flush()
    assert rows, "the fixture must generate rows for the rule to bound"
    return account, rows


def definition_moved_to_a_new_account(seed_user, template):
    """Point *template* at a new early-opened account, leaving its rows where they are.

    The state a definition's account move leaves for the rows no maintain
    pass reached (ruling R-CC36): the definition names the new account, its
    rows still sit on the old one.
    """
    account = account_opened_early(seed_user, name="Moved-to account")
    template.newest_account_id = account.id
    db.session.flush()
    return account


def opening_count(account):
    """Return how many opening records *account* carries."""
    return db.session.query(AccountOpening).filter_by(
        account_id=account.id,
    ).count()


def paycheck_save_into(seed_user, seed_periods, savings):
    """An every-paycheck transfer from checking into *savings*, its rows generated."""
    template = TransferTemplate(
        user_id=seed_user["user"].id,
        newest_from_account_id=seed_user["account"].id,
        newest_to_account_id=savings.id,
        name="Monthly save",
    )
    db.session.add(template)
    db.session.flush()
    state_template_price(template, Decimal("50.00"))
    make_cadence_rule(
        template, EVERY_PERIOD, starts_on=seed_periods[0].start_date,
    )
    db.session.refresh(template)
    created = transfer_recurrence.generate_for_template(
        template, schedule_over(seed_user, seed_periods), seed_user["scenario"].id,
    )
    assert created, "the fixture must generate transfers"
    db.session.commit()
    return template


def planned_transfers_of(template_id, *, deleted=None):
    """The template's still-Projected transfers, optionally by deleted state."""
    query = db.session.query(Transfer).filter(
        Transfer.transfer_template_id == template_id,
        is_projected_clause(Transfer),
    )
    if deleted is not None:
        query = query.filter(Transfer.is_deleted.is_(deleted))
    return query.all()
