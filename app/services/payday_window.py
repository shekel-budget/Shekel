"""
Shekel Budget App -- What the window that changes one payday says

The employer pays one paycheck on another day, and its owner puts it on that day in a small
window (step#7747, ruling#7814): it offers the days the paycheck can go to
(:func:`opened_on`), and before Save it lists what the day they pick does (:func:`what_moves`).

**The list is read off the change itself, made and then undone** (a Decision on the card).  The
page asks :func:`plan_shown` of the plan as it stands, makes the change with the act's own
functions, asks again, and rolls it all back; what differs between the two answers is the list.
So it cannot say anything Save does not do, and it leaves out nothing that follows from the
calendar alone: a row nobody gave a day takes the new payday with no row written, and what pays
off a card is worked out for another day.

**What was paid or bought is listed by itself** (step#6537, :class:`MoneyShown`): it counts in the
paycheck of its day, which is another once the payday moves past it, wherever what it paid for
was planned.  So a paid bill is listed by its payment and not as a row of the plan, which the
pages no longer show where it was planned.

**What stays where it is but would look out of place is told too**: a bill its owner put in one
paycheck, due on a day that is in the next one's days once the payday moves
(:class:`ShorterPaycheck`).  Not one whose money still moves in its paycheck's days: due
Saturday, Jan 31 and taken on Monday, Feb 2, it is where Feb 2's paycheck pays it.

Services-boundary discipline (``CLAUDE.md`` Architecture): a read pass or a calendar in, plain
values out; no query of its own beyond the plan's rows, no write, no Flask symbol.
"""

from collections import defaultdict
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import or_
from sqlalchemy.orm import selectinload

from app.extensions import db
from app.models.pay_stub import PayStub
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.balance_at import BalanceContext, unpaid
from app.services.cash_ledger import amounts_by_key_or_none
from app.services.money_moved import (
    Share,
    may_count_in,
    movement_figure_for,
    recorded_for_each,
    recorded_load,
)
from app.services.pay_calendar import DerivedPeriod, PayCalendar, planned_payday
from app.services.pay_period_change import OnePayday, PaydayChange
from app.services.pay_period_lines import LinesPlan
from app.services.payday_bounds import DaysOpen, days_open_to
from app.services.saved_money_day import money_day_of
from app.services.transfer_legs import cell_key, item_of
from app.utils.balance_predicates import balance_contributing_clause

#: One row of the plan, the same before and after: which table it is in, and its id there.
RowKey = tuple[type[Transaction] | type[Transfer], int]


@dataclass(frozen=True)
class PaydayWindow:
    """What the window opens on.

    Attributes:
        period_id: The paycheck's ``budget.pay_periods.id``.
        payday: The day it is saved on.
        usual: The day its rhythm pays it, *payday* itself where nobody moved it.
        days: The days it can be put on.
    """

    period_id: int
    payday: date
    usual: date
    days: DaysOpen


@dataclass(frozen=True)
class RowShown:
    """One row of the plan, as the pages show it.

    Attributes:
        name: What it is called.
        period_id: The paycheck it is planned in.
        payday: That paycheck's payday.
        is_paid: Whether what was paid on it is all the pages show of it, each payment where
            it counts (:class:`MoneyShown`), and nothing where it was planned.
        due: The day it is due, ``None`` for a transfer that has none.
        amount: What is planned for it.  ``None`` for one paid, whose money no payday changes,
            and for one the application cannot work an amount out for, on whatever payday.
    """

    name: str
    period_id: int
    payday: date
    is_paid: bool
    due: date | None
    amount: Decimal | None


@dataclass(frozen=True)
class MoneyShown:
    """One payment or purchase, as the pages show it.

    Attributes:
        name: What its owner called a purchase, or what a payment was for.
        envelope: The name of the envelope a purchase was made from, ``None`` for a payment.
        came_in: Whether it is money for an item of income, which was received and not paid.
        row: The row of the plan it was for.
        paycheck: The one it counts in.
        day: The day it was made.
        amount: What it came to in its row's own direction: negative for money back.
    """

    name: str
    envelope: str | None
    came_in: bool
    row: RowKey
    paycheck: DerivedPeriod
    day: date
    amount: Decimal


@dataclass(frozen=True)
class PlanShown:
    """What the pages show that one payday's change could touch, before it or after.

    Attributes:
        rows: Each row of the plan, under the row it is.
        money: Each payment and purchase, under its own id (``money_moved.Side.id``).
    """

    rows: Mapping[RowKey, RowShown]
    money: Mapping[int, MoneyShown]


@dataclass(frozen=True)
class RowChanged:
    """One row of the plan that the new day changes.

    Attributes:
        now: The row afterwards; as it was, for one no longer planned.
        was: The row before, ``None`` for one the schedule added.
    """

    now: RowShown
    was: RowShown | None


@dataclass(frozen=True)
class GoesTo:
    """What goes to one paycheck from another.

    Attributes:
        payday: Its payday afterwards, or ``None`` for rows no longer planned.
        rows: The rows of the plan.
        money: The payments and purchases, by the day each was made.
    """

    payday: date | None
    rows: tuple[RowChanged, ...]
    money: tuple[MoneyShown, ...]


@dataclass(frozen=True)
class StartMoved:
    """One thing that starts with the paycheck and is no row of the plan.

    Attributes:
        name: Whose it is: an item's name, or what the page calls it.
        what: What starts, empty where the name says it.
    """

    name: str
    what: str = ""


@dataclass(frozen=True)
class ShorterPaycheck:
    """The paycheck that covers fewer days once the payday moves.

    Attributes:
        payday: Its payday afterwards.
        rows: Each row of the plan waiting in it that is due on a day it no longer covers, and
            whose money moves on none it does cover.
    """

    payday: date
    rows: tuple[RowShown, ...]


@dataclass(frozen=True)
class WhatMoves:
    """What putting one payday on another day does, as the window lists it.

    Attributes:
        moving: The payday, and the day it is put on.
        before_ends: The payday of the paycheck before it and that one's last day, or ``None``
            where none is saved.
        dated: Each row that stays in its paycheck and is due on another day.
        starts: Each thing that starts with the paycheck and is no row.
        filed: What goes to another paycheck, by the payday of the one it goes to, and last
            the rows no longer planned.
        shorter: What stays in the paycheck that no longer covers its day, or ``None`` where
            nothing does.
        amounts: Each row whose planned amount changes.
    """

    moving: OnePayday
    before_ends: tuple[date, date] | None
    dated: tuple[RowShown, ...]
    starts: tuple[StartMoved, ...]
    filed: tuple[GoesTo, ...]
    shorter: ShorterPaycheck | None
    amounts: tuple[RowChanged, ...]


def opened_on(calendar: PayCalendar, period_id: int) -> PaydayWindow | None:
    """Return what the window opens on for one saved paycheck.

    Args:
        calendar: The owner's calendar.
        period_id: The paycheck asked for, any number.

    Returns:
        The :class:`PaydayWindow`, or ``None`` where *calendar* holds no such paycheck.
    """
    period = calendar.period_by_id(period_id)
    if period is None:
        return None
    return PaydayWindow(
        period_id=period_id, payday=period.start_date,
        usual=planned_payday(calendar, period.start_date),
        days=days_open_to(calendar, period.start_date),
    )


def plan_shown(ctx: BalanceContext, moving: OnePayday) -> PlanShown:
    """Return what the change of *moving* could touch, as the pages show it.

    **The rows** of the paycheck before it, of its own and of every later one: a bill due between
    the two days goes from one of the first two to the other, and under a limit of so many a
    month a payday moved into another month changes which later paychecks an item is in.  Deleted
    and cancelled rows are left out, since no page counts them.

    **The money** that counts in the first two, whichever paycheck what it paid for was planned
    in: no other paycheck's days change.

    Args:
        ctx: A read pass of the owner's, made before the change or after it.
        moving: The payday, on either of its days in *ctx*'s calendar.
    """
    here = ctx.calendar().period_by_id(moving.period_id)
    asked = {
        period.period_id: period.start_date for period in ctx.calendar().saved()
        if period.period_index >= here.period_index - 1
    }
    waiting = _planned_amounts(ctx, asked)
    both = {
        period.period_id for period in ctx.calendar().saved()
        if here.period_index - 1 <= period.period_index <= here.period_index
    }
    rows: dict[RowKey, RowShown] = {}
    money: dict[int, MoneyShown] = {}
    for model in (Transaction, Transfer):
        held = _rows_of(model, ctx, asked, both)
        for row, recorded in zip(held, recorded_for_each(map(item_of, held)), strict=True):
            key = (model, row.id)
            if row.pay_period_id in asked:
                rows[key] = RowShown(
                    name=row.name, period_id=row.pay_period_id,
                    payday=asked[row.pay_period_id],
                    is_paid=key not in waiting and recorded != [], due=row.due_date,
                    amount=waiting.get(key),
                )
            for share in recorded:
                counted = share.counted_in(ctx.calendar())
                if counted.period_id in both:
                    money[share.side.id] = _money_shown(share, key, counted)
    return PlanShown(rows, money)


def _money_shown(share: Share, row: RowKey, paycheck: DerivedPeriod) -> MoneyShown:
    """Return one payment or purchase as the window lists it.

    Args:
        share: What was recorded.
        row: The row of the plan it was for.
        paycheck: The one it counts in.
    """
    return MoneyShown(
        name=share.name if share.is_purchase else share.plan.name,
        envelope=share.plan.name if share.is_purchase else None,
        came_in=share.plan.is_income, row=row, paycheck=paycheck,
        day=share.happened.day, amount=movement_figure_for(share.plan, share.amount),
    )


def _planned_amounts(
    ctx: BalanceContext, asked: Collection[int],
) -> dict[RowKey, Decimal | None]:
    """Return what is planned for each unpaid row of the *asked* paychecks."""
    plans = {
        (type(item.record), item.record.id): item.sides()[0].plan
        for item in unpaid(ctx).items if item.paychecks.now_in.period_id in asked
    }
    amounts = amounts_by_key_or_none(plans.values(), ctx.amounts())
    return {key: amounts[cell_key(plan)] for key, plan in plans.items()}


def _rows_of(
    model: type[Transaction] | type[Transfer], ctx: BalanceContext,
    planned: Collection[int], paid: Collection[int],
) -> list[Transaction | Transfer]:
    """Return *model*'s rows that a page counts, by day and name.

    Args:
        model: The table.
        ctx: The read pass.
        planned: The paychecks whose planned rows are asked for.
        paid: The paychecks whose money is asked for, whatever it was for.
    """
    loaded = [selectinload(model.template)]
    if model is Transaction:
        loaded.append(recorded_load())
    return (
        db.session.query(model).options(*loaded)
        .filter(
            model.user_id == ctx.user_id, model.scenario_id == ctx.scenario_id,
            or_(
                model.pay_period_id.in_(planned),
                may_count_in(model, paid, ctx.calendar()),
            ),
            balance_contributing_clause(model),
        )
        .order_by(model.due_date, model.name, model.id).all()
    )


def what_moves(
    change: PaydayChange, before: PlanShown, ctx: BalanceContext,
) -> WhatMoves:
    """Return what *change* did, for the window to list.

    Args:
        change: The change, already made.
        before: :func:`plan_shown`'s answer before it was.
        ctx: A read pass made after it.

    Returns:
        The :class:`WhatMoves`, holding no row, so it can be drawn once the change is undone.
    """
    moving = change.moving
    after = plan_shown(ctx, moving)
    money = _money_moved(before, after)
    # A bill whose payment changes paycheck is said once, by that.
    said = {one.row for one in money if one.envelope is None}
    this = ctx.calendar().period_by_id(moving.period_id)
    before_it = ctx.calendar().period_containing(this.start_date - timedelta(days=1))
    return WhatMoves(
        moving=moving,
        before_ends=None if before_it is None else (
            before_it.start_date, before_it.end_date,
        ),
        dated=tuple(
            now for key, now in after.rows.items()
            if key in before.rows and key not in said
            and before.rows[key].period_id == now.period_id and before.rows[key].due != now.due
        ),
        starts=_starts(change.lines),
        filed=_filed(before, after, money),
        shorter=_left_in(this if moving.now > moving.was else before_it, moving, after),
        amounts=tuple(
            RowChanged(now, before.rows[key]) for key, now in after.rows.items()
            if key in before.rows and before.rows[key].amount != now.amount
        ),
    )


def _starts(lines: LinesPlan) -> tuple[StartMoved, ...]:
    """Return each thing that starts with the paycheck and is no row.

    Args:
        lines: What the change did beside the paydays.
    """
    return (
        *(StartMoved(item.name, "new amount") for item, _days in lines.starts.prices),
        *(StartMoved(item.name, "new account") for item, *_held in lines.starts.accounts),
        *(
            StartMoved(item.name, "new choice for money left over")
            for item, _setting in lines.answers
        ),
        *(
            StartMoved("Your pay stub" if isinstance(paper, PayStub) else "Your change of pay")
            for paper, _payday in lines.starts.papers
        ),
    )


def _money_moved(before: PlanShown, after: PlanShown) -> list[MoneyShown]:
    """Return each payment and purchase that counts in another paycheck than it did, by day."""
    return sorted(
        (
            now for key, now in after.money.items()
            if key in before.money
            and before.money[key].paycheck.period_id != now.paycheck.period_id
        ),
        key=lambda one: (one.day, one.name),
    )


def _filed(
    before: PlanShown, after: PlanShown, money: Collection[MoneyShown],
) -> tuple[GoesTo, ...]:
    """Return what is in another paycheck than it was (:attr:`WhatMoves.filed`).

    A row the schedule added counts as gone to the paycheck it is in: under a limit of so many a
    month, a payday moved into another month can bring one more into the saved paychecks, or
    take one out of them.

    Args:
        before: What the pages showed.
        after: What they show.
        money: :func:`_money_moved`'s answer.
    """
    rows: dict[date, list[RowChanged]] = defaultdict(list)
    for key, now in after.rows.items():
        was = before.rows.get(key)
        if not now.is_paid and (was is None or was.period_id != now.period_id):
            rows[now.payday].append(RowChanged(now, was))
    moved = [
        GoesTo(payday, tuple(rows[payday]), tuple(
            one for one in money if one.paycheck.start_date == payday
        ))
        for payday in sorted({*rows, *(one.paycheck.start_date for one in money)})
    ]
    gone = tuple(
        RowChanged(was, was) for key, was in before.rows.items() if key not in after.rows
    )
    return (*moved, *([GoesTo(None, gone, ())] if gone else []))


def _left_in(
    paycheck: DerivedPeriod | None, moving: OnePayday, after: PlanShown,
) -> ShorterPaycheck | None:
    """Return what waits in *paycheck* on a day it no longer covers, or ``None``.

    Paid Dec 30 and not Dec 31, the paycheck before ends Dec 29, and a bill due Dec 30 that its
    owner put in it stays in it.  Paid later it is this one that no longer covers the days
    before it.

    Args:
        paycheck: The one that covers fewer days, or ``None`` where none is saved.
        moving: The payday.
        after: :func:`plan_shown`'s answer after the change.
    """
    if paycheck is None:
        return None
    first, end = sorted((moving.was, moving.now))
    rows = tuple(
        row for key, row in after.rows.items()
        if row.period_id == paycheck.period_id and not row.is_paid and row.due is not None
        and first <= row.due < end and not (
            paycheck.start_date <= money_day_of(db.session.get(*key)) <= paycheck.end_date
        )
    )
    return ShorterPaycheck(paycheck.start_date, rows) if rows else None


__all__ = [
    "GoesTo",
    "MoneyShown",
    "PaydayWindow",
    "PlanShown",
    "RowChanged",
    "RowKey",
    "RowShown",
    "ShorterPaycheck",
    "StartMoved",
    "WhatMoves",
    "opened_on",
    "plan_shown",
    "what_moves",
]
