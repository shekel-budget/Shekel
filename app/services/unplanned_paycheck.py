"""
Shekel Budget App -- what one paycheck's Unplanned money went on

An owner sets money aside in every paycheck for spending nobody has planned, and his
one-time expenses come out of it (ruling#7566, step#6129).  Its popup on the grid lists them
(ruling#7572): each that came out of it over the figure they add up to, and each that was on
top of it.

**The list and the figure are one answer.**  What each expense took is the amount model's
(:func:`app.services.cash_ledger.taken_by`), and so is their total, so no page can list
$229.66 of them under $230.66.

**For its owner's eyes.**  An expense a companion may not see is in the list, so only a page
that is the owner's asks this.

Boundary discipline (``CLAUDE.md`` Architecture): plain data out, no Flask import, no write
and no clock of its own.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.enums import OneTimeAnswerEnum
from app.models.transaction import Transaction
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import money_by_key, taken_by, whole_amounts_by_key
from app.services.one_time_answer import terms_of
from app.services.one_time_expenses import days_shown, one_time_expenses_of
from app.services.pay_calendar import FiledRow
from app.services.planned_and_spent import PlannedAndSpent
from app.utils.balance_predicates import is_balance_contributing, is_projected
from app.utils.money import ZERO


@dataclass(frozen=True)
class OneTimeLine:
    """One one-time expense, as the popup lists it.

    Attributes:
        name: What it is called.
        day: The last day money moved for it, or the day it is due while none has.
        amount: What it took from the money set aside, or, on top of it, what it comes to;
            below zero for a refund.
    """

    name: str
    day: date
    amount: Decimal


@dataclass(frozen=True)
class UnplannedPaycheck:
    """One paycheck's Unplanned money: how much there was, and where it went.

    Attributes:
        money: What was set aside, what was bought straight from it and what came out of it.
        came_out: The expenses that came out of it, largest first.  They add up to
            ``money.taken``.
        on_top: The paycheck's other one-time expenses, largest first.
        is_open: Whether it still holds what is left of it: it is not closed.
        has_begun: Whether its paycheck has begun.
    """

    money: PlannedAndSpent
    came_out: tuple[OneTimeLine, ...]
    on_top: tuple[OneTimeLine, ...]
    is_open: bool
    has_begun: bool

    @property
    def can_be_put_back(self) -> bool:
        """Whether closing it now gives something back: it is under way and holds some.

        One whose paycheck has not begun is left out of it by cancelling it.
        """
        return self.is_open and self.has_begun and self.money.left > ZERO


def unplanned_paycheck(
    row: Transaction, ctx: BalanceContext,
) -> UnplannedPaycheck | None:
    """Return where the money *row* sets aside went, or ``None`` for a row that sets none.

    Args:
        row: Any plan row of the pass's owner.  One that takes no one-time expenses sets
            none aside, and one cancelled holds none.
        ctx: The read pass, opened after whatever the request wrote.
    """
    if not row.takes_one_time_expenses or not is_balance_contributing(row):
        return None
    basis = ctx.amounts()
    on_top = [
        expense for expense in one_time_expenses_of(
            [row.pay_period_id], row.account, row.scenario_id,
        ) if terms_of(expense).answer is not OneTimeAnswerEnum.COMES_OUT
    ]
    worth = whole_amounts_by_key(on_top, basis)
    paycheck = ctx.calendar().require_period(FiledRow.for_row(row))
    return UnplannedPaycheck(
        money=money_by_key([row], basis)[row.id],
        came_out=_lines(taken_by(row, basis)),
        on_top=_lines([(expense, worth[expense.id]) for expense in on_top]),
        is_open=is_projected(row),
        has_begun=paycheck.start_date <= ctx.as_of,
    )


def _lines(
    expenses: Sequence[tuple[Transaction, Decimal]],
) -> tuple[OneTimeLine, ...]:
    """Return the expenses that come to something, largest first and by name within a figure.

    One cancelled comes to nothing.  A refund comes to less, so it is last.
    """
    shown = days_shown([expense for expense, _amount in expenses])
    lines = [
        OneTimeLine(expense.name, shown[expense.id], amount)
        for expense, amount in expenses if amount != ZERO
    ]
    return tuple(sorted(lines, key=lambda line: (-line.amount, line.name)))


__all__ = ["OneTimeLine", "UnplannedPaycheck", "unplanned_paycheck"]
