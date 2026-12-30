"""
Shekel Budget App -- what a one-time expense's page says of its paycheck's Unplanned money

An owner sets money aside in every paycheck for spending nobody has planned, and each
one-time expense says whether it comes out of it (:mod:`app.services.one_time_answer`,
step#6129).  Its popup says which in one line of words, with what that does to later
balances and the other two answers behind a press (ruling#7574), and the grid's forms that
add one say what it will be before it is saved.  This module is the figures of those words.

**They are said with every other expense counted first.**  $350.00 set aside, $200.00 of it
used by others and a $300.00 expense: it finds $150.00, and later balances fall by the other
$150.00, whichever of them was added first.  That is what giving it the other answer would
change, which is what the words are read for.

**Asked where the answer means something**: while its owner sets money aside, or in a
paycheck that has some.  An expense on a savings account is that account's spending
(:func:`~app.services.one_time_expenses.is_spent_from`), so each answer would say the same.

Boundary discipline (``CLAUDE.md`` Architecture): plain data out, no Flask import, no write
and no clock of its own.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import OneTimeAnswerEnum
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import (
    money_by_key,
    set_aside_for,
    taken_by,
    whole_amounts_by_key,
)
from app.services.one_time_answer import (
    OneTimeTerms,
    paycheck_of,
    terms_as_picked,
    terms_of,
    terms_when_added,
)
from app.services.one_time_expenses import is_spent_from
from app.services.pay_calendar import DerivedPeriod
from app.services.planned_and_spent import PlannedAndSpent
from app.services.unplanned_expense import live_item
from app.utils.balance_predicates import is_balance_contributing, is_projected
from app.utils.dates import to_display_date
from app.utils.money import ZERO


@dataclass(frozen=True)
class MoneyThere:
    """What is set aside in the paycheck an expense is spent from, that expense left out.

    Attributes:
        payday: The first day of the paycheck, which it is named by.
        amount: What was set aside, money carried into it included, and what refunds added
            to it past everything else that came out of it; ``None`` where nothing is.
        room: What is left of it by everything else, never below zero.
        is_open: Whether it still holds what is left of it: it is not closed.
        over: How far everything else went past it; zero while any is left.
    """

    payday: date
    amount: Decimal | None
    room: Decimal
    is_open: bool
    over: Decimal = ZERO

    @property
    def is_there(self) -> bool:
        """Whether anything is set aside in that paycheck."""
        return self.amount is not None

    @property
    def is_whole(self) -> bool:
        """Whether nothing else has used any of it."""
        return self.room >= self.amount


@dataclass(frozen=True)
class UnplannedAnswer:
    """What the line of words on one one-time expense is made of.

    Attributes:
        name: What its owner calls the money set aside.
        answer: What the expense says, or would once it is added.
        drawn: What it says while nobody picks another: what it is stored with, or what it
            would be added with.
        is_ahead: Whether it was added before its paycheck began, or is being.
        money: What is set aside in the paycheck it is spent from.
        comes_to: What the expense comes to in all; ``None`` on a form that adds one, whose
            amount is not typed yet.
        is_paid: Whether it is paid.
    """

    name: str
    answer: OneTimeAnswerEnum
    drawn: OneTimeAnswerEnum
    is_ahead: bool
    money: MoneyThere
    comes_to: Decimal | None = None
    is_paid: bool = False

    @property
    def answer_id(self) -> int:
        """The id of :attr:`answer`, as the form posts it."""
        return ref_cache.one_time_answer_id(self.answer)

    @property
    def drawn_id(self) -> int:
        """The id of :attr:`drawn`, as the form posts it."""
        return ref_cache.one_time_answer_id(self.drawn)

    @property
    def past(self) -> Decimal:
        """How far the expense goes past what the others leave of the money there."""
        return max(self.comes_to - self.money.room, ZERO)

    @property
    def came_back(self) -> Decimal:
        """What a refund on a row of its own brought back; zero for anything else.

        And for one still open, which holds what came back as room to spend, until it is
        closed.
        """
        return max(-self.comes_to, ZERO)

    @property
    def came_back_at_once(self) -> Decimal:
        """What of :attr:`came_back` later balances rose by.

        It makes up first for how far the others went past the money, which later balances
        had fallen by.
        """
        return min(self.came_back, self.money.over)

    @property
    def came_back_into_it(self) -> Decimal:
        """The rest of :attr:`came_back`, which is left in the money until it is closed."""
        return self.came_back - self.came_back_at_once


def answer_on(row: Transaction, ctx: BalanceContext) -> UnplannedAnswer | None:
    """Return what *row*'s popup says of its paycheck's Unplanned money, or ``None``.

    ``None`` for a row that is not asked: one that is no one-time expense, one cancelled, and
    one no answer would mean anything on (the module docstring).

    Args:
        row: Any plan row of the pass's owner.
        ctx: The read pass, opened after whatever the request wrote.
    """
    terms = terms_of(row)
    if terms.answer is None or not row.is_placed or not is_balance_contributing(row):
        return None
    paycheck = ctx.calendar().period_by_id(paycheck_of(row))
    asked = _asked(row.account, paycheck, ctx)
    if asked is None:
        return None
    name, standing = asked
    return UnplannedAnswer(
        name=name,
        answer=terms.answer,
        drawn=terms.answer,
        is_ahead=_is_ahead(terms_when_added(
            is_income=False, payday=paycheck.start_date,
            today=to_display_date(row.created_at),
        )),
        money=_money_there(standing, paycheck, ctx, but=row),
        comes_to=whole_amounts_by_key([row], ctx.amounts())[row.id],
        is_paid=not is_projected(row),
    )


def answer_to_add(
    filed_on: Account, paycheck: DerivedPeriod, ctx: BalanceContext, *,
    is_income: bool, picked: OneTimeAnswerEnum | None = None,
) -> UnplannedAnswer | None:
    """Return what a form that adds a one-time item says of Unplanned money, or ``None``.

    Args:
        filed_on: The account the form files it on.
        paycheck: The saved paycheck the form puts it in.
        ctx: The read pass, whose day is the owner's today.
        is_income: Whether it adds income, which is not asked.
        picked: The answer its owner picked on the form, if he has.
    """
    by_itself = terms_when_added(
        is_income=is_income, payday=paycheck.start_date, today=ctx.as_of,
    )
    asked = None if by_itself.answer is None else _asked(filed_on, paycheck, ctx)
    if asked is None:
        return None
    name, standing = asked
    return UnplannedAnswer(
        name=name,
        answer=terms_as_picked(by_itself, picked).answer,
        drawn=by_itself.answer,
        is_ahead=_is_ahead(by_itself),
        money=_money_there(standing, paycheck, ctx),
    )


def _is_ahead(added: OneTimeTerms) -> bool:
    """Whether an expense saying *added* as it is added goes in a paycheck not begun."""
    return added.answer is OneTimeAnswerEnum.ON_TOP


def _asked(
    filed_on: Account, paycheck: DerivedPeriod, ctx: BalanceContext,
) -> tuple[str, list[Transaction]] | None:
    """Return what the money is called and its rows in *paycheck*, or ``None`` where not asked.

    Args:
        filed_on: The account the expense is filed on.
        paycheck: The paycheck it is spent from.
        ctx: The read pass.

    Returns:
        The name and the rows, none of them in a paycheck with nothing set aside.
    """
    standing = set_aside_for(filed_on, paycheck.period_id, ctx.amounts())
    if standing:
        return standing[-1].name, standing
    live = live_item(ctx.user_id)
    if live is None or not is_spent_from(filed_on, live.newest_account_id):
        return None
    return live.name, standing


def _money_there(
    standing: Sequence[Transaction], paycheck: DerivedPeriod, ctx: BalanceContext, *,
    but: Transaction | None = None,
) -> MoneyThere:
    """Return what *standing* sets aside in *paycheck*, what *but* took given back.

    All of it together, as one sum: where two rows stand in one paycheck, what *but* gives
    back to one of them is what the others would have taken there.

    Args:
        standing: The rows an expense is spent from there, none where nothing is set aside.
        paycheck: Their paycheck.
        ctx: The read pass.
        but: The expense whose words these are; ``None`` before it is added.
    """
    if not standing:
        return MoneyThere(paycheck.start_date, amount=None, room=ZERO, is_open=False)
    basis = ctx.amounts()
    money = money_by_key(standing, basis).values()
    without = PlannedAndSpent(
        planned=sum((each.planned for each in money), ZERO),
        spent=sum((each.spent for each in money), ZERO),
        taken=sum((each.taken for each in money), ZERO) - sum((
            share.amount for row in standing for share in taken_by(row, basis)
            if but is not None and share.expense.id == but.id
        ), ZERO),
    )
    return MoneyThere(
        payday=paycheck.start_date,
        amount=max(without.planned, without.left),
        room=without.left,
        is_open=any(is_projected(row) for row in standing),
        over=without.over,
    )


__all__ = ["MoneyThere", "UnplannedAnswer", "answer_on", "answer_to_add"]
