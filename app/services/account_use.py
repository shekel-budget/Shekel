"""
Shekel Budget App -- Which items move money in an account, now or later

What the doors that archive and delete an account ask before either (step#5218).  An item
moved to another account keeps the one it left for its earlier occurrences
(:mod:`app.models.ended_accounts`), so an account can hold occurrences of an item that is
no longer on it.  Two cases, and the doors answer them differently:

* **Some are still to come.**  A mortgage payment told to come out of Savings from March 1
  still comes out of Checking on February 1.  The item is in use there: archiving Checking
  would leave it writing payments onto an account withdrawn from every projection.  So is
  one with an unpaid bill there in a paycheck still open, whatever day its schedule gave it:
  carried forward from a paycheck that ended, or kept there by hand.
* **All of them are in paychecks that have ended.**  They are the account's history
  (:func:`~app.utils.archive_helpers.account_has_history`), and an item moved off an
  account for good never holds up archiving it.

Services-boundary discipline (``CLAUDE.md`` Architecture): a read pass and plain values in,
definitions out; no write, no Flask symbol.
"""

from datetime import date

from sqlalchemy import or_

from app.extensions import db
from app.models.pay_period import PayPeriod
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services.balance_at import BalanceContext
from app.services.definition_accounts import (
    accounts_of,
    moves_money_in,
    row_account_columns,
)
from app.services.recurrence import projected_occurrence_placements, stored_cadence
from app.services.recurring_definition import resolved_definition
from app.utils.balance_predicates import is_projected_clause


def bills_using(
    account_id: int, ctx: BalanceContext, today: date,
) -> list[TransactionTemplate]:
    """Return the owner's items that move money in *account_id*, now or still to come.

    Args:
        account_id: The owner-checked account's id.
        ctx: The door's read pass.
        today: The owner's day.

    Returns:
        Bills and income, active and archived, one that does not repeat included, by id.
    """
    return _using(TransactionTemplate, account_id, ctx, today)


def transfers_using(
    account_id: int, ctx: BalanceContext, today: date,
) -> list[TransferTemplate]:
    """Return the owner's transfers from or to *account_id*, now or still to come.

    Args:
        account_id: The owner-checked account's id.
        ctx: The door's read pass.
        today: The owner's day.

    Returns:
        The transfer definitions, active and archived, a card's own payment included, by id.
    """
    return _using(TransferTemplate, account_id, ctx, today)


def _using(
    model: type, account_id: int, ctx: BalanceContext, today: date,
) -> list:
    """Return the owner's *model* rows that move money in *account_id*, by id.

    Args:
        model: ``TransactionTemplate`` or ``TransferTemplate``.
        account_id: The account.
        ctx: The door's read pass.
        today: The owner's day.
    """
    unpaid_there = _with_one_unpaid_on(model, account_id, ctx, today)
    named = (
        db.session.query(model)
        .filter(model.user_id == ctx.user_id, or_(
            moves_money_in(model, account_id), model.id.in_(unpaid_there),
        ))
        .order_by(model.id)
        .all()
    )
    return [
        definition for definition in named
        if definition.id in unpaid_there
        or is_on_it_from_now(definition, account_id, ctx, today)
    ]


def _with_one_unpaid_on(
    model: type, account_id: int, ctx: BalanceContext, today: date,
) -> frozenset[int]:
    """Return which *model* items have an unpaid row on *account_id* in a paycheck not ended.

    Args:
        model: ``TransactionTemplate`` or ``TransferTemplate``.
        account_id: The account.
        ctx: The door's read pass.
        today: The owner's day.

    Returns:
        Their ids.
    """
    row, item = (
        (Transaction, Transaction.template_id) if model is TransactionTemplate
        else (Transfer, Transfer.transfer_template_id)
    )
    current = ctx.calendar().span_containing(today)
    return frozenset(db.session.scalars(
        db.select(item)
        .join(PayPeriod, PayPeriod.id == row.pay_period_id)
        .where(
            PayPeriod.user_id == ctx.user_id,
            PayPeriod.start_date >= (today if current is None else current.start_date),
            or_(*(column == account_id for column in row_account_columns(row))),
            item.isnot(None), row.is_deleted.is_(False), is_projected_clause(row),
        )
    ))


def is_on_it_from_now(
    definition: TransactionTemplate | TransferTemplate, account_id: int,
    ctx: BalanceContext, today: date,
) -> bool:
    """Whether *definition* is on *account_id*, or has an occurrence still to come there.

    Still to come is in a paycheck that has not ended.  One that does not repeat has none.
    An item whose dates cannot be worked out is taken to have one: a door refuses what it
    cannot read.

    Args:
        definition: An item that is on the account or was.
        account_id: The account.
        ctx: The door's read pass.
        today: The owner's day.

    Returns:
        ``True`` while the account is in use by it.
    """
    accounts = accounts_of(definition)
    if account_id in accounts.newest.ids:
        return True
    rule = definition.recurrence_rule
    if rule is None:
        return False
    resolved = (
        None if stored_cadence(rule) is None else resolved_definition(definition, ctx)
    )
    if resolved is None:
        return True
    calendar = ctx.calendar()
    last_paycheck = calendar.span_containing(max(
        until_day for until_day, ended in accounts.ended if account_id in ended.ids
    ))
    if last_paycheck is None:
        # It left before the first payday recorded, so no paycheck has one of its there.
        return False
    return any(
        placement.period.end_date >= today
        and account_id in accounts.on(resolved.day_off_a_card(placement)).ids
        for placement in projected_occurrence_placements(
            resolved, calendar, through=last_paycheck.end_date,
        )
        if placement.period is not None
    )


__all__ = ["bills_using", "is_on_it_from_now", "transfers_using"]
