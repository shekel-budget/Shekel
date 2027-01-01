"""
Shekel Budget App -- what an owner's one-time expenses really come to in a paycheck

He types the amount he sets aside for spending nobody has planned, and this is the average
shown beside it (ruling#7565, step#6129): what his one-time expenses came to in each finished
paycheck of the last year (:mod:`app.services.finished_paychecks`), with what was bought straight
from the money itself.

    average = money recorded on them, refunds taken off / the number of those paychecks

**A paycheck with none counts in the number.**  $300.00 in one of three paychecks is $100.00
a paycheck, which is what each later one must hold for the year to come out right.

**It holds what was on top of the money set aside too**, since that was spent as well, and
not what its owner left out: a roof the insurance paid back, which nothing recorded links to
the money that came in.  Each is listed so he can see why the figure is high and leave one
out.

**What was bought straight from the money set aside is one line for each paycheck**, and is
always counted: no expense of its own holds an answer to leave it out by, and what he was
paid back is a refund under it, taken off already.

Worked out on each read and stored nowhere.

Boundary discipline (``CLAUDE.md`` Architecture): plain data out, no Flask import, no write.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.enums import OneTimeAnswerEnum
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.balance_at import BalanceContext
from app.services.finished_paychecks import began_in_the_last_year, paychecks_on_record
from app.services.money_moved import spent_on
from app.services.one_time_answer import paycheck_of, terms_of
from app.services.one_time_expenses import (
    days_shown,
    one_time_expenses_of,
    rows_set_aside_on,
)
from app.services.pay_calendar import DerivedPeriod
from app.utils.money import ZERO, average_money


@dataclass(frozen=True)
class SpentOnce:
    """One line of what the average is made of, or that its owner left out.

    Attributes:
        row: The expense, or the money set aside that something was bought straight from.
        spent: What was recorded on it, refunds taken off, so below zero for a refund alone.
        last_on: The last day money moved for it.
    """

    row: Transaction
    spent: Decimal
    last_on: date

    @property
    def can_be_left_out(self) -> bool:
        """Whether its owner may leave it out: it is an expense of its own."""
        return terms_of(self.row).answer is not None

    @property
    def is_counted(self) -> bool:
        """Whether the average holds it: its owner did not leave it out."""
        return terms_of(self.row).answer is not OneTimeAnswerEnum.LEFT_OUT


@dataclass(frozen=True)
class OneTimeAverage:
    """What one-time expenses came to in each finished paycheck, and what that is made of.

    Attributes:
        paychecks: The finished paychecks it is counted over, first to last.
        expenses: Every one-time expense money was recorded on in them, the ones left out
            among them, and each row of the money set aside that something was bought straight
            from; largest first.
    """

    paychecks: tuple[DerivedPeriod, ...]
    expenses: tuple[SpentOnce, ...]

    @property
    def by_paycheck(self) -> tuple[tuple[DerivedPeriod, Decimal], ...]:
        """Each finished paycheck with what its one-time expenses came to, what was left out aside.

        ``$0.00`` for one with none.  An expense still unpaid when its paycheck ended is that
        one's (:func:`~app.services.one_time_answer.paycheck_of`).
        """
        totals = {paycheck.period_id: ZERO for paycheck in self.paychecks}
        for expense in self.expenses:
            if expense.is_counted:
                totals[paycheck_of(expense.row)] += expense.spent
        return tuple((paycheck, totals[paycheck.period_id]) for paycheck in self.paychecks)

    @property
    def figure(self) -> Decimal | None:
        """The average, to the cent; ``None`` before the first paycheck has finished."""
        return average_money([total for _, total in self.by_paycheck])

    @property
    def left_out(self) -> int:
        """How many of the expenses their owner left out of it."""
        return sum(not expense.is_counted for expense in self.expenses)


def one_time_average(account: Account, ctx: BalanceContext) -> OneTimeAverage:
    """Return what the owner's one-time expenses really come to in a paycheck.

    Args:
        account: The checking account the money is set aside on.
        ctx: The read pass, whose day is the owner's today.

    Returns:
        The :class:`OneTimeAverage`.
    """
    finished = paychecks_on_record(account, ctx).finished
    return average_over(began_in_the_last_year(finished, ctx), account, ctx)


def average_over(
    paychecks: tuple[DerivedPeriod, ...], account: Account, ctx: BalanceContext,
) -> OneTimeAverage:
    """Return :func:`one_time_average` for a caller that holds its finished paychecks already.

    Args:
        paychecks: *account*'s of the last year
            (:func:`~app.services.finished_paychecks.paychecks_on_record`).
        account: The checking account the money is set aside on.
        ctx: The read pass.

    Returns:
        The :class:`OneTimeAverage`.
    """
    asked = {paycheck.period_id for paycheck in paychecks}, account, ctx.scenario_id
    rows = [*one_time_expenses_of(*asked), *rows_set_aside_on(*asked)]
    last_on = days_shown(rows)
    spent = [
        SpentOnce(row, spent_on(row), last_on[row.id])
        for row in rows if spent_on(row) != ZERO
    ]
    spent.sort(key=lambda expense: (-expense.spent, expense.row.id))
    return OneTimeAverage(paychecks, tuple(spent))


__all__ = ["OneTimeAverage", "SpentOnce", "average_over", "one_time_average"]
