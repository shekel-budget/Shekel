"""
Shekel Budget App -- Cash ledger: what one-time expenses TOOK from the money set aside for them.

An owner sets money aside in every paycheck for spending nobody has planned, and his one-time
expenses come out of it (ruling#7566, step#6129).  ``$350.00`` set aside and an ``$80.00``
order leaves ``$270.00``, so buying what the money was for moves no later balance.  This
module says what each expense took from each row of it (:func:`_taken_from`).  Together they
are the one figure of a plan's three that is about other rows
(:class:`app.services.planned_and_spent.PlannedAndSpent`), so a page's list of them adds up
to the figure above it.

**Each expense takes what it comes to in all**: what was paid and what is still set aside for
it, so a ``$200.00`` repair takes ``$200.00`` unpaid and ``$185.00`` once that is what it
cost.  One cancelled takes nothing.  **A refund on a row of its own gives back all of it**, as
one recorded under what it pays back does, so ``$34.40`` back and nothing bought leaves
``$384.40`` of ``$350.00``: an envelope's amount is what its owner means to spend with
refunds taken off, and a refund makes room in it without a cap (ruling#283,
**bank_import:R-IK**), as the average this amount is typed from takes them off.

**It takes from the paycheck it comes out of**
(:func:`app.services.one_time_answer.paycheck_of`), which for one still unpaid when its
paycheck ended is that one, wherever it waits now.

**A purchase its owner is only trying takes from it as a saved one would, and last**
(:mod:`app.services.tried_purchase`, step#7085): each saved expense takes what it takes with
nothing being tried, so what the tried one leaves uncovered is its own.

What an expense comes to, and what a row was to cost, are the amount resolver's, which reads
this module, so both are handed in.  It is apart from :mod:`._carry`, the money that moves on
from one paycheck to the next, whose figure this lowers.

Boundary discipline (``CLAUDE.md`` Architecture): plain data and ORM rows in, ``Decimal`` out;
no Flask import, no write and no clock.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import NamedTuple

from app.enums import OneTimeAnswerEnum
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.one_time_answer import paycheck_of, terms_of
from app.services.one_time_expenses import (
    is_spent_from,
    one_time_expenses_in,
    rows_set_aside,
)
from app.services.transfer_legs import PlanParent
from app.services.tried_purchase import TriedPurchase

from ._input_graph import SETTLEMENT
from ._inputs import _load_inputs

_NOTHING = Decimal("0")

#: What pricing one row answers, handed in by the resolver.
_Figure = Callable[[Transaction], Decimal]


class Taken(NamedTuple):
    """What one one-time expense took from one row set aside for them.

    Attributes:
        expense: The expense, or the purchase its owner is trying.
        amount: What it took, below zero for a refund: all it comes to, but where two rows
            in one paycheck share it (:func:`_shared_out`).
    """

    expense: Transaction | TriedPurchase
    amount: Decimal


@dataclass
class TakenOut:
    """What one read pass has read of the money its owner sets aside, filled as it is asked.

    Held by the pass's :class:`~._amount_basis.AmountBasis`, as the paychecks and the loans
    it prices from are.  :func:`_set_aside_in` fills the first two and :func:`_taken_from`
    the third.  An expense written after they are filled is not in them, so what is asked
    after the write needs a pass opened after it.

    Attributes:
        standing: Every row the owner sets aside, first made first, by its paycheck;
            ``None`` until one is priced, or somebody asks what an expense comes out of.
        expenses: The one-time expenses that come out of them, by the paycheck they come
            out of, and :attr:`tried` after them in its own.
        taken: What each expense took from each row of a paycheck, by the row's id, for the
            paychecks asked about so far.
        tried: The purchase the pass's owner is trying, or ``None``.
    """

    standing: dict[int, list[Transaction]] | None = None
    expenses: dict[int, list[Transaction | TriedPurchase]] = field(default_factory=dict)
    taken: dict[int, dict[int, list[Taken]]] = field(default_factory=dict)
    tried: TriedPurchase | None = None


def _taken_from(
    parent: PlanParent, held: TakenOut, *, comes_to: _Figure, room_in: _Figure,
) -> list[Taken]:
    """Return what each one-time expense took from *parent*, first made first.

    **It reads nothing until a row set aside for them is priced**, so an owner who sets
    nothing aside pays no query; then it reads all of them once, with every expense that
    comes out of them.

    Args:
        parent: A plan row or a transfer.  Any but a row set aside for them answers none,
            and so does such a row cancelled or deleted: it holds no money.
        held: What the pass has read already.
        comes_to: What a saved expense comes to in all.
        room_in: What a row set aside was to cost less what was spent on it itself, asked
            only where a paycheck holds two.

    Returns:
        One :class:`Taken` for each that took something or gave some back.  Together they
        can be more than the row holds, ``$400.00`` of them against ``$350.00`` being
        ``$50.00`` over, and below zero where more came back than was bought.
    """
    if not parent.takes_one_time_expenses:
        return []
    paycheck_id = parent.pay_period_id
    standing = _set_aside_in(
        paycheck_id, held, user_id=parent.user_id, scenario_id=parent.scenario_id,
    )
    if paycheck_id not in held.taken:
        held.taken[paycheck_id] = _shared_out(
            standing, held.expenses.get(paycheck_id, []),
            comes_to=comes_to, room_in=room_in,
        )
    return held.taken[paycheck_id].get(parent.id, [])


def _set_aside_in(
    paycheck_id: int, held: TakenOut, *, user_id: int, scenario_id: int,
) -> list[Transaction]:
    """Return the rows an owner sets aside in one paycheck, first made first.

    The first asked for on a pass reads every one of his, with what comes out of them.

    Args:
        paycheck_id: The saved paycheck.
        held: What the pass has read already.
        user_id: The owner every row priced on the pass belongs to.
        scenario_id: The scenario the pass prices.
    """
    if held.standing is None:
        held.standing, held.expenses = _read(user_id, scenario_id, held.tried)
    return held.standing.get(paycheck_id, [])


def _spent_from(filed_on: Account, standing: list[Transaction]) -> list[Transaction]:
    """Return those of *standing* that a one-time expense filed on an account comes out of."""
    return [row for row in standing if is_spent_from(filed_on, row.account_id)]


def _comes_out(row: Transaction, held: TakenOut) -> bool:
    """Return whether *row* is one of the expenses that take from a row set aside for them.

    Those :func:`_taken_from` asks, so one that came to nothing is among them: it was to
    come out of that money, and took none.

    Args:
        row: Any plan row.
        held: What the pass has read already.
    """
    paycheck_id = paycheck_of(row)
    standing = _set_aside_in(
        paycheck_id, held, user_id=row.user_id, scenario_id=row.scenario_id,
    )
    return row in held.expenses.get(paycheck_id, []) and bool(
        _spent_from(row.account, standing),
    )


def _read(
    user_id: int, scenario_id: int, tried: TriedPurchase | None,
) -> tuple[dict[int, list[Transaction]], dict[int, list[Transaction | TriedPurchase]]]:
    """Return every row an owner sets aside, and each expense that comes out of one.

    Args:
        user_id: The owner every row priced on the pass belongs to.
        scenario_id: The scenario the pass prices.
        tried: The purchase he is trying, or ``None``.

    Returns:
        :attr:`TakenOut.standing` and :attr:`TakenOut.expenses`, what prices each expense
        loaded.
    """
    standing: defaultdict[int, list[Transaction]] = defaultdict(list)
    for row in rows_set_aside(user_id, scenario_id):
        standing[row.pay_period_id].append(row)
    expenses: defaultdict[int, list[Transaction | TriedPurchase]] = defaultdict(list)
    for row in one_time_expenses_in(standing.keys(), scenario_id):
        if terms_of(row).answer is OneTimeAnswerEnum.COMES_OUT:
            expenses[paycheck_of(row)].append(row)
    _load_inputs([row for rows in expenses.values() for row in rows], SETTLEMENT)
    if tried is not None and tried.comes_out_of is not None:
        # After the load: it is no row, so nothing prices it but its own amount.
        expenses[tried.comes_out_of].append(tried)
    return standing, expenses


def _shared_out(
    standing: list[Transaction], expenses: list[Transaction | TriedPurchase], *,
    comes_to: _Figure, room_in: _Figure,
) -> dict[int, list[Taken]]:
    """Return what each of *expenses* took from one paycheck's *standing* rows, by row id.

    **One row in almost every paycheck, which takes them all.**  There are two where its
    owner archived the item with a purchase already in the row, which stays, and set up
    another.  Then each expense comes out of the first row that has room for it, what is
    left of it out of the next, and what no row has room for out of the last, so it is
    taken off once.  A refund goes back into the last, the only one that can be over: put in
    another, it would be held there while the last one's overspending stood.

    Args:
        standing: The rows set aside in the paycheck, first made first.
        expenses: The one-time expenses that come out of it, one being tried last.
        comes_to: As :func:`_taken_from`.
        room_in: As :func:`_taken_from`.
    """
    taken: dict[int, list[Taken]] = {row.id: [] for row in standing}
    for expense in expenses:
        remaining = expense.amount if isinstance(expense, TriedPurchase) else comes_to(expense)
        spent_from = _spent_from(expense.account, standing)
        for row in spent_from:
            part = remaining
            if row is not spent_from[-1]:
                held = sum((share.amount for share in taken[row.id]), _NOTHING)
                part = max(min(remaining, room_in(row) - held), _NOTHING)
            if part != _NOTHING:
                taken[row.id].append(Taken(expense, part))
                remaining -= part
    return taken
