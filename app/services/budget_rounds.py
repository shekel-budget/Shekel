"""
Shekel Budget App -- what was spent on a repeating item, each time it came round

Groceries comes round every paycheck, a birthday once a year.  **A round is one scheduled
occurrence**, whichever paycheck it was moved to, with the ``$0.00`` rows Carry Forward made to
hold what it left (step#7650): ``$300.00`` with ``$80.00`` spent, whose ``$220.00`` waited in two
more paychecks, is one round.

    what a round saved = what was carried on to the next, less what was carried in

**What was saved stands beside what was spent**, and is no part of it: whether it counts is
:mod:`app.services.budget_check`'s to say.  Of ``$50.00`` a paycheck with ``$20.00`` spent and
``$30.00`` carried on, this one saved ``$30.00``; the next, spending ``$80.00`` with the
``$30.00`` in it, saved ``$30.00`` less than nothing.  Money counts as carried on only while the
row it went to still holds it: one cancelled since let it go.

**A purchase added by itself to the item's row is no round** (:func:`is_of_a_round`): a $25.00
fee beside a $60.00 water bill says nothing of what water costs (a Decision on step#6532).
:mod:`app.services.budget_check` counts it with the one-time items of that name.

**A round nothing came of is skipped, and is no ``$0.00``**: each of its rows cancelled, or closed
with nothing bought and nothing carried on.  One still open with nothing bought is waited for.

It reads and adds nothing up across rounds: :mod:`app.services.budget_check` does.

Boundary discipline (``CLAUDE.md`` Architecture): plain data out, no Flask import, no write.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import Enum

from sqlalchemy import or_
from sqlalchemy.orm import InstrumentedAttribute, Query, selectinload

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import (
    carries_by_key,
    money_by_key,
    own_amounts_by_key,
)
from app.services.money_moved import recorded_load
from app.services.pay_calendar import DerivedPeriod
from app.services.planned_and_spent import PlannedAndSpent
from app.utils.balance_predicates import is_balance_contributing, is_projected
from app.utils.money import ZERO


class RoundState(Enum):
    """What became of a round.

    Something was bought or paid, or money was carried on, and it is over; something was bought
    and a row of it is still to be closed; it is open with nothing bought yet; its owner
    cancelled it; or it was closed with nothing bought and nothing carried on.
    """

    CAME = "came"
    UNDERWAY = "underway"
    WAITING = "waiting"
    CANCELLED = "cancelled"
    UNUSED = "unused"

    @property
    def is_skipped(self) -> bool:
        """Whether nothing came of it and nothing will: it is no ``$0.00``."""
        return self in (RoundState.CANCELLED, RoundState.UNUSED)


@dataclass(frozen=True)
class Round:
    """One time an item came round.

    Attributes:
        day: The day it was due, which its price is read on.
        series_number: Which of its item's price series priced it, or ``None`` for one
            whose amount was its own.
        last_paycheck_id: The saved paycheck its last row is in: it is over when that one is.
        spent: What was spent on it, refunds taken off.
        saved: What it saved, below zero where it spent what an earlier one had (module
            docstring).
        given: What its own amount was, money carried in aside.
        state: What became of it.
    """

    day: date
    series_number: int | None
    last_paycheck_id: int
    spent: Decimal
    saved: Decimal
    given: Decimal
    state: RoundState


@dataclass(frozen=True)
class RoundsAsked:
    """Which rounds to read: each item's of some paychecks, and every one of some items.

    Attributes:
        item_ids: The items, all of one owner's.
        paycheck_ids: The saved paychecks to read each of them in.
        whole_ids: Those of them to read in every paycheck so far: one that comes once a year
            has its last two rounds a year apart.
    """

    item_ids: Collection[int]
    paycheck_ids: Collection[int]
    whole_ids: Collection[int]


@dataclass(frozen=True)
class _Placed[Became]:
    """What became of one round, and the paycheck its scheduled row is in."""

    paycheck_id: int
    state: RoundState
    became: Became


@dataclass(frozen=True)
class _Money:
    """What the rows of some rounds were given and spent, and what each row carried into them."""

    spent: Mapping[int, PlannedAndSpent]
    carried_in: Mapping[int, Mapping[int, Decimal]]
    given: Mapping[int, Decimal]


def rounds_by_item(asked: RoundsAsked, ctx: BalanceContext) -> dict[int, tuple[Round, ...]]:
    """Return the rounds of some repeating expenses, oldest first, by the item's id.

    Those of a paycheck that has begun.  **A cancelled round beside one that was not, in the same
    paycheck, is none**: a schedule that moved left it there, and the item came round once.

    Args:
        asked: The items and paychecks.
        ctx: The read pass.

    Returns:
        ``{item_id: rounds}``, with nothing for an item that has none.
    """
    begun = _begun(ctx)
    rows = sorted(
        _in_question(Transaction, Transaction.template_id, asked, begun, ctx).options(
            recorded_load(), selectinload(Transaction.rolled_into),
        ),
        key=lambda row: (begun[row.pay_period_id].start_date, row.due_date, row.id),
    )
    money = _Money(
        money_by_key(rows, ctx.amounts()),
        {
            row_id: {carry.source.id: carry.amount for carry in carries}
            for row_id, carries in carries_by_key(rows, ctx.amounts()).items()
        },
        own_amounts_by_key(rows, ctx.amounts()),
    )
    found: dict[int, list[_Placed[Round]]] = defaultdict(list)
    for round_rows in _gathered(rows, money.carried_in):
        first = round_rows[0]
        one = _round_of(round_rows, money)
        found[first.template_id].append(_Placed(first.pay_period_id, one.state, one))
    return {item_id: tuple(_standing(placed)) for item_id, placed in found.items()}


def transfers_skipped_in_a_row(
    asked: RoundsAsked, ctx: BalanceContext,
) -> dict[int, tuple[RoundState, ...]]:
    """Return the rounds of each of some transfers that end it as cancelled, up to now.

    Args:
        asked: The repeating transfers and the paychecks.
        ctx: The read pass.

    Returns:
        ``{item_id: states}`` (:func:`skipped_in_a_row`), with nothing for one that has no
        round.
    """
    begun = _begun(ctx)
    found: dict[int, list[_Placed[RoundState]]] = defaultdict(list)
    for row in sorted(
        _in_question(Transfer, Transfer.transfer_template_id, asked, begun, ctx),
        key=lambda row: (begun[row.pay_period_id].start_date, row.id),
    ):
        state = RoundState.WAITING if is_projected(row) else RoundState.CAME
        if not is_balance_contributing(row):
            state = RoundState.CANCELLED
        found[row.transfer_template_id].append(_Placed(row.pay_period_id, state, state))
    return {
        item_id: skipped_in_a_row(_standing(placed)) for item_id, placed in found.items()
    }


def skipped_in_a_row(states: Sequence[RoundState]) -> tuple[RoundState, ...]:
    """Return those of *states*, oldest first, that end it as skipped, one waited for aside."""
    run = []
    for state in reversed(states):
        if state.is_skipped:
            run.append(state)
        elif state is not RoundState.WAITING:
            break
    return tuple(reversed(run))


def is_of_a_round(row: Transaction) -> bool:
    """Whether *row*, of an item that repeats, is part of one of its rounds.

    Args:
        row: A row of an item that repeats.

    Returns:
        ``True`` for one its schedule wrote, and for one that holds money an earlier one left;
        ``False`` for a purchase added by itself, and for what was left of one, both of which
        say whether they come out of Unplanned.
    """
    return row.recurs or (bool(row.carried_from) and row.one_time_answer_id is None)


def _begun(ctx: BalanceContext) -> dict[int, DerivedPeriod]:
    """Return the saved paychecks that have begun, by id."""
    return {
        paycheck.period_id: paycheck for paycheck in ctx.calendar().saved()
        if paycheck.start_date <= ctx.as_of
    }


def _in_question[Plan: (Transaction, Transfer)](
    kind: type[Plan], item_id: InstrumentedAttribute[int], asked: RoundsAsked,
    begun: Collection[int], ctx: BalanceContext,
) -> Query[Plan]:
    """Return the query for the rows *asked* is about, of the paychecks that have begun.

    Args:
        kind: The table.
        item_id: Its column naming the item.
        asked: The items and paychecks.
        begun: The saved paychecks that have begun.
        ctx: The read pass.
    """
    return db.session.query(kind).filter(
        kind.scenario_id == ctx.scenario_id,
        kind.is_deleted.is_(False),
        item_id.in_(asked.item_ids),
        kind.pay_period_id.in_(begun),
        or_(kind.pay_period_id.in_(asked.paycheck_ids), item_id.in_(asked.whole_ids)),
    )


def _gathered(
    rows: Iterable[Transaction], carried_in: Mapping[int, Mapping[int, Decimal]],
) -> list[list[Transaction]]:
    """Return *rows* as rounds, each its scheduled row and those made to hold its money.

    A row Carry Forward made answers no occurrence and holds another's money, so it is that
    one's round.  Where that one is from before the rows read, so is the round, and it is left
    out, as is one that is part of none (:func:`is_of_a_round`).

    Args:
        rows: The rows, each after those carried into it.
        carried_in: What was carried into each, by the row it came from.
    """
    rounds: list[list[Transaction]] = []
    round_of: dict[int, list[Transaction]] = {}
    for row in filter(is_of_a_round, rows):
        sources = carried_in[row.id]
        if row.occurs_on is not None or not sources:
            round_of[row.id] = []
            rounds.append(round_of[row.id])
        else:
            known = next((round_of[one] for one in sources if one in round_of), None)
            if known is None:
                continue
            round_of[row.id] = known
        round_of[row.id].append(row)
    return rounds


def _round_of(rows: Sequence[Transaction], money: _Money) -> Round:
    """Return the round *rows* are, the scheduled one first."""
    own = {row.id for row in rows}
    live = [row for row in rows if is_balance_contributing(row)]
    spent = sum((money.spent[row.id].used for row in live), ZERO)
    carried_in = sum((
        amount for row in live for source_id, amount in money.carried_in[row.id].items()
        if source_id not in own
    ), ZERO)
    carried_on = sum((
        money.spent[row.id].left for row in live
        if row.rolled_into is not None and row.rolled_into.id not in own
        and is_balance_contributing(row.rolled_into)
    ), ZERO)
    is_open = any(is_projected(row) for row in live)
    state = RoundState.CAME
    if not live:
        state = RoundState.CANCELLED
    elif is_open:
        state = RoundState.WAITING if spent == ZERO else RoundState.UNDERWAY
    elif spent == ZERO and carried_on == ZERO:
        state = RoundState.UNUSED
    return Round(
        day=rows[0].due_date,
        series_number=rows[0].series_number,
        last_paycheck_id=rows[-1].pay_period_id,
        spent=spent,
        saved=carried_on - carried_in,
        given=sum((money.given[row.id] for row in live), ZERO),
        state=state,
    )


def _standing[Became](placed: Sequence[_Placed[Became]]) -> list[Became]:
    """Return what *placed* holds, less each skipped one beside another in its paycheck."""
    came_in = {one.paycheck_id for one in placed if not one.state.is_skipped}
    return [
        one.became for one in placed
        if not one.state.is_skipped or one.paycheck_id not in came_in
    ]


__all__ = [
    "Round",
    "RoundState",
    "RoundsAsked",
    "is_of_a_round",
    "rounds_by_item",
    "skipped_in_a_row",
    "transfers_skipped_in_a_row",
]
