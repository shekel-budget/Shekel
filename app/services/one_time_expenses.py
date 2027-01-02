"""
Shekel Budget App -- which one-time expenses belong to a paycheck

An owner's one-time expenses come out of the money he sets aside for them
(ruling#7566, step#6129), and his real average beside its amount is counted from them
(ruling#7565).  This module is the one read of which they are: every one in some paychecks
(:func:`one_time_expenses_in`), and those spent from one account's money
(:func:`one_time_expenses_of`); and of the rows that hold the money (:func:`rows_set_aside`),
those of one account in some paychecks with what was bought straight from each
(:func:`rows_set_aside_on`).  What each expense says of the money, and which paycheck's it is,
is :mod:`app.services.one_time_answer`'s.

Boundary discipline (``CLAUDE.md`` Architecture): no Flask import, no write and no clock.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from datetime import date

from sqlalchemy import or_
from sqlalchemy.orm import Query, selectinload

from app.extensions import db
from app.models.account import Account
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services.account_projection import is_revolving
from app.services.money_moved import recorded_for_each, recorded_load
from app.services.one_time_answer import paycheck_of
from app.utils.balance_predicates import is_balance_contributing


def rows_set_aside(user_id: int, scenario_id: int) -> list[Transaction]:
    """Return every row an owner sets aside for one-time expenses, first made first.

    Closed ones too, and those of an item he has archived.  Not one cancelled or deleted: it
    holds no money.

    Args:
        user_id: The owner.
        scenario_id: The scenario.
    """
    return _holding_money(_set_aside(user_id, scenario_id))


def rows_set_aside_on(
    paycheck_ids: Collection[int], account: Account, scenario_id: int,
) -> list[Transaction]:
    """Return those of :func:`rows_set_aside` on *account* in some paychecks.

    For a reader of what was bought straight from them, which is loaded with each.

    Args:
        paycheck_ids: The owner's saved paychecks to ask of.
        account: The checking account the money is set aside on.
        scenario_id: The scenario.
    """
    return _holding_money(
        _set_aside(account.user_id, scenario_id)
        .options(recorded_load())
        .filter(
            Transaction.pay_period_id.in_(paycheck_ids),
            Transaction.account_id == account.id,
        )
    )


def _set_aside(user_id: int, scenario_id: int) -> Query[Transaction]:
    """Return the query for an owner's rows of money set aside, first made first."""
    return (
        db.session.query(Transaction)
        .join(TransactionTemplate, Transaction.template)
        .filter(
            Transaction.user_id == user_id,
            Transaction.scenario_id == scenario_id,
            TransactionTemplate.takes_one_time_expenses.is_(True),
        )
        .order_by(Transaction.id)
    )


def _holding_money(rows: Query[Transaction]) -> list[Transaction]:
    """Return those of *rows* that hold money: not cancelled and not deleted."""
    return [row for row in rows if is_balance_contributing(row)]


def one_time_expenses_in(
    paycheck_ids: Collection[int], scenario_id: int,
) -> list[Transaction]:
    """Return the one-time expenses of some paychecks, paid or not, whatever each answers.

    **An expense that does not repeat**, on any account.  Whether it repeats is asked of its
    item now, so one given a schedule since is no longer among them.  Income and a card's own
    interest, fees and cash back are asked nothing
    (:data:`~app.services.one_time_answer.NOT_ASKED`), so none is here.

    **In the paycheck it comes out of** (:func:`~app.services.one_time_answer.paycheck_of`):
    a repair still unpaid when its paycheck ended is that one's, wherever it waits now.

    Args:
        paycheck_ids: The owner's saved paychecks to ask of.
        scenario_id: The scenario.

    Returns:
        The rows by id, each with its item and what was recorded for it loaded.
    """
    if not paycheck_ids:
        return []
    rows = (
        db.session.query(Transaction)
        .options(recorded_load(), selectinload(Transaction.template))
        .filter(
            Transaction.scenario_id == scenario_id,
            Transaction.is_deleted.is_(False),
            Transaction.one_time_answer_id.isnot(None),
            or_(
                Transaction.pay_period_id.in_(paycheck_ids),
                Transaction.comes_out_of_period_id.in_(paycheck_ids),
            ),
        )
        .order_by(Transaction.id)
        .all()
    )
    return [
        row for row in rows if row.is_placed and paycheck_of(row) in paycheck_ids
    ]


def is_spent_from(filed_on: Account, account_id: int) -> bool:
    """Return whether a one-time expense is spent from the money set aside on an account.

    **One filed on that account or on a credit card is**, whichever account paid it: a
    purchase on the card is money checking pays later, as groceries on it are.  One filed on
    a savings account is that account's spending.

    Args:
        filed_on: The account the expense is filed on, or would be.
        account_id: The checking account the money is set aside on.
    """
    return filed_on.id == account_id or is_revolving(filed_on)


def days_shown(rows: Sequence[Transaction]) -> dict[int, date]:
    """Return the day a list shows beside each of some one-time expenses, by the row's id.

    The last day something was bought or paid for it, or the day it is due while nothing
    was.

    Args:
        rows: One-time expenses, what was recorded for each loaded.
    """
    return {
        row.id: recorded[-1].happened.day if recorded else row.due_date
        for row, recorded in zip(rows, recorded_for_each(rows), strict=True)
    }


def one_time_expenses_of(
    paycheck_ids: Collection[int], account: Account, scenario_id: int,
) -> list[Transaction]:
    """Return those of :func:`one_time_expenses_in` that are spent from *account*'s money.

    Args:
        paycheck_ids: The owner's saved paychecks to ask of.
        account: The checking account the money is set aside on (:func:`is_spent_from`).
        scenario_id: The scenario.

    Returns:
        The rows by id, each with its item and what was recorded for it loaded.
    """
    return [
        row for row in one_time_expenses_in(paycheck_ids, scenario_id)
        if is_spent_from(row.account, account.id)
    ]


__all__ = [
    "days_shown",
    "is_spent_from",
    "one_time_expenses_in",
    "one_time_expenses_of",
    "rows_set_aside",
    "rows_set_aside_on",
]
