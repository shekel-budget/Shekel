"""
Shekel Budget App -- which one-time expenses belong to a paycheck

An owner's one-time expenses come out of the money he sets aside for them
(ruling#7566, step#6129), and his real average beside its amount is counted from them
(ruling#7565).  This module is the one read of which they are (:func:`one_time_expenses_of`).
What each says of the money, and which paycheck's it is, is
:mod:`app.services.one_time_answer`'s.

Boundary discipline (``CLAUDE.md`` Architecture): no Flask import, no write and no clock.
"""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import or_
from sqlalchemy.orm import selectinload

from app.extensions import db
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.account_projection import is_revolving
from app.services.money_moved import recorded_load
from app.services.one_time_answer import paycheck_of


def one_time_expenses_of(
    paycheck_ids: Collection[int], account: Account, scenario_id: int,
) -> list[Transaction]:
    """Return the one-time expenses of some paychecks, paid or not, whatever each answers.

    **An expense that does not repeat, filed on *account* or on a credit card**, whichever
    account paid it: a purchase on the card is money checking pays later, as groceries on it
    are.  One filed on a savings account is that account's spending.  Whether it repeats is
    asked of its item now, so one given a schedule since is no longer among them.  Income and
    a card's own interest, fees and cash back are asked nothing
    (:data:`~app.services.one_time_answer.NOT_ASKED`), so none is here.

    **In the paycheck it comes out of** (:func:`~app.services.one_time_answer.paycheck_of`):
    a repair still unpaid when its paycheck ended is that one's, wherever it waits now.

    Args:
        paycheck_ids: The owner's saved paychecks to ask of.
        account: The checking account the money is set aside on.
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
        row for row in rows
        if row.is_placed
        and paycheck_of(row) in paycheck_ids
        and (row.account_id == account.id or is_revolving(row.account))
    ]


__all__ = ["one_time_expenses_of"]
