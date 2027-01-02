"""
Shekel Budget App -- What each plan has in each paycheck, as every screen draws it.

A bill, an envelope or a transfer is planned for one paycheck.  While it is unpaid it is in one,
and each payment or purchase recorded for it counts in one (step#6533), which need not be the
same (step#6537).  So a plan can have something in several: $40.00 of $100.00 groceries bought
in one and the rest still waiting in the next.

**What a plan has in one paycheck is one value here**, a :class:`PlanPart`, and a screen draws
parts: the grid's cells, the phone's cards and Plan tab, a companion's page.  So no screen asks a
plan which paycheck it was planned for to learn where to draw it, and what it draws is known by
the plan AND the paycheck (:class:`PartKey`).  What a plan's own page shows, its purchases among
it, is the whole plan's, whichever part it was opened from.

**It asks two rules and holds neither**: which paycheck an unpaid item is in
(:attr:`~app.services.unpaid_item.ItemPaychecks.now_in`, off the read pass's one list) and which
one recorded money counts in (:meth:`~app.services.money_moved.Share.counted_in`).  A reader of
one of those alone asks it there: what is still due asks the first, the ledger's lines the second.

**A price stays the plan's.**  Pricing is the amount model's and is asked once for a page, so a
part is handed its plan's figures and answers with its own share of them
(:meth:`PlanPart.against`, :func:`~app.services.planned_and_spent.divided`).

**One of a plan's parts is its own**, where what is left of it stands: the paycheck it is unpaid
in.  One that is cancelled is where it was planned.  One that is paid is where it was planned too,
if any of its money counts there or it holds none, and else where the last of its money does.

Services-boundary discipline (``CLAUDE.md`` Architecture): no Flask symbol and no write.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import NamedTuple

from app.services.balance_at import BalanceContext, unpaid
from app.services.money_moved import Share, movement_figure_for, recorded_for_each
from app.services.pay_calendar import DerivedPeriod, FiledRow, PayCalendar
from app.services.planned_and_spent import PlannedAndSpent, divided
from app.services.row_valuation import settled_figure
from app.services.transfer_legs import PlanItem, cell_key, parent_of

_NOTHING = Decimal("0")


class PartKey(NamedTuple):
    """Which part one is, for a page's maps of what it draws.

    Attributes:
        plan: The plan's :func:`~app.services.transfer_legs.cell_key`, which its price is under.
        period_id: The paycheck's id; ``None`` past the saved paychecks, which no screen draws.
    """

    plan: int | tuple[int, int]
    period_id: int | None


@dataclass(frozen=True)
class PlanPart:
    """What one plan has in one paycheck.

    Attributes:
        item: The plan: a row, or one side of a transfer.
        paycheck: The paycheck.
        unpaid_here: Whether the plan is still to be paid and this is the paycheck it is in.
        in_each: What was recorded for the plan in each paycheck it has a part in, the first
            paycheck's first, each in the order a list shows.
        at: Which of *in_each* is this part's.
        own_at: Which is the plan's own.
    """

    item: PlanItem
    paycheck: DerivedPeriod
    unpaid_here: bool
    in_each: tuple[tuple[Share, ...], ...]
    at: int
    own_at: int

    @property
    def key(self) -> PartKey:
        """Which part it is."""
        return PartKey(cell_key(self.item), self.paycheck.period_id)

    @property
    def is_own(self) -> bool:
        """Whether it is the plan's own, which what is left of the plan stands in."""
        return self.at == self.own_at

    @property
    def is_divided(self) -> bool:
        """Whether the plan has something in another paycheck too."""
        return len(self.in_each) > 1

    @property
    def recorded(self) -> tuple[Share, ...]:
        """What was recorded for the plan that counts in this paycheck."""
        return self.in_each[self.at]

    @property
    def purchases(self) -> list[Share]:
        """The purchases among what was recorded, a payment left out."""
        return [share for share in self.recorded if share.is_purchase]

    @property
    def spent(self) -> Decimal:
        """What was recorded here, in the plan's own direction: ``0`` where nothing was."""
        return spent_of(self.recorded)

    @property
    def settled(self) -> Decimal | None:
        """What was paid here, which a screen shows in place of what was planned.

        ``None`` where the plan still waits: the own part of one that is not paid
        (:func:`~app.services.row_valuation.settled_figure`, which says which those are), a
        cancelled one's among them.  **Its other parts are paid whatever it is**: $40.00
        bought in one paycheck was spent there, with the groceries still open in the next.
        """
        if self.is_own and settled_figure(parent_of(self.item)) is None:
            return None
        return self.spent

    def against(self, plan: PlannedAndSpent) -> PlannedAndSpent:
        """Return this part's share of the plan's figures: what is left HERE, or over.

        Args:
            plan: The plan's own, from the page's one map
                (:func:`~app.services.cash_ledger.money_by_key`).
        """
        return divided(
            plan, [spent_of(recorded) for recorded in self.in_each], self.own_at,
        )[self.at]


def by_paycheck(
    recorded: Iterable[Share], calendar: PayCalendar,
) -> dict[DerivedPeriod, list[Share]]:
    """Return *recorded* by the paycheck each counts in, in the order given.

    Args:
        recorded: What was recorded for one plan.
        calendar: Its owner's pay calendar.
    """
    held: dict[DerivedPeriod, list[Share]] = {}
    for share in recorded:
        held.setdefault(share.counted_in(calendar), []).append(share)
    return held


def spent_of(recorded: Iterable[Share]) -> Decimal:
    """Return what *recorded*, all of one plan, comes to in the plan's own direction."""
    return sum(
        (movement_figure_for(share.plan, share.amount) for share in recorded), _NOTHING,
    )


def plan_parts(items: Iterable[PlanItem], ctx: BalanceContext) -> list[PlanPart]:
    """Return what each of *items* has in each paycheck, plan by plan in the order given.

    A plan has a part in its own paycheck, whatever it holds there, and in each other its
    recorded money counts in.  So a cancelled one keeps its cell where it was planned, where
    its owner undoes the cancel (ruling#6683), and one closed at ``$0.00``, which holds no
    record (ruling **R-BAL82**), is drawn there too.

    What was recorded is read once for them all
    (:func:`~app.services.money_moved.recorded_for_each`).

    Args:
        items: Rows and transfer sides of the pass's owner, each once.
        ctx: The read pass, opened after whatever the request wrote.

    Returns:
        At least one part for each item: its own first, then the others by paycheck.

    Raises:
        RuntimeError: A plan in a paycheck the owner's calendar lacks.
    """
    held_unpaid, calendar = unpaid(ctx), ctx.calendar()
    drawn = list(items)
    parts: list[PlanPart] = []
    for item, recorded in zip(drawn, recorded_for_each(drawn), strict=True):
        held = by_paycheck(recorded, calendar)
        waiting = held_unpaid.of(item)
        own = (
            _own_when_not_waiting(item, held, calendar) if waiting is None
            else waiting.paychecks.now_in
        )
        held.setdefault(own, [])
        paychecks = sorted(held, key=lambda paycheck: paycheck.start_date)
        in_each = tuple(tuple(held[paycheck]) for paycheck in paychecks)
        own_at = paychecks.index(own)
        parts.extend(
            PlanPart(
                item, paychecks[at], at == own_at and waiting is not None,
                in_each, at, own_at,
            )
            for at in (own_at, *(at for at in range(len(paychecks)) if at != own_at))
        )
    return parts


def _own_when_not_waiting(
    item: PlanItem, held: Collection[DerivedPeriod], calendar: PayCalendar,
) -> DerivedPeriod:
    """Return the own paycheck of a plan that is paid or cancelled.

    The one it was planned for, but for a paid plan whose money all counts elsewhere: a bill
    planned in one paycheck and paid in full in the one before is in that one alone
    (ruling#8017), and nothing of it is left where it was planned.

    Args:
        item: The plan.
        held: The paychecks its recorded money counts in.
        calendar: Its owner's.
    """
    planned = calendar.require_period(FiledRow.for_row(parent_of(item)))
    if not held or planned in held or settled_figure(parent_of(item)) is None:
        return planned
    return max(held, key=lambda paycheck: paycheck.start_date)


@dataclass(frozen=True)
class Standing:
    """Where one item stands, as the cell or the card somebody pressed sees it (step#6537).

    Paid on another paycheck's day, or its payment undone, an item is no longer where its
    button was: the page then loads again and the message after the press says where it went.

    Attributes:
        parts: What the item has in each paycheck, its own first (:func:`plan_parts`).
        cell_in: The paycheck of the cell or card, or ``None`` for a request from neither.
        was_divided: Whether that cell was one of several the page drew of the item
            (:attr:`PlanPart.is_divided`, as the page was drawn).
    """

    parts: tuple[PlanPart, ...]
    cell_in: int | None
    was_divided: bool

    @property
    def here(self) -> PlanPart | None:
        """What the item has in that cell, or ``None`` where it has nothing there."""
        return next(
            (part for part in self.parts if part.paycheck.period_id == self.cell_in), None,
        )

    @property
    def one_cell_says_it(self) -> bool:
        """Whether that cell, drawn again, leaves nothing of the item out of date on the page.

        The whole item was in it and still is.  An envelope closed from the cell of its one
        purchase, made in the paycheck before, is all in that cell now: what was left of it
        is still drawn in the other.
        """
        return self.cell_in is None or (
            not self.was_divided and self.here is not None and len(self.parts) == 1
        )

    @property
    def gone_to(self) -> DerivedPeriod | None:
        """The paycheck the item is in, where that cell has nothing of it left."""
        if self.cell_in is None or self.here is not None:
            return None
        return self.parts[0].paycheck


def planned_by_part(
    parts: Iterable[PlanPart], money: Mapping[int | tuple[int, int], PlannedAndSpent],
) -> dict[PartKey, Decimal]:
    """Return what each of *parts* planned, which its cell or its card shows.

    Args:
        parts: What a screen draws.
        money: What each of their plans was to cost and what was used of it, from the
            caller's one :func:`~app.services.cash_ledger.money_by_key` call.
    """
    return {part.key: part.against(money[cell_key(part.item)]).planned for part in parts}


__all__ = [
    "PartKey",
    "PlanPart",
    "Standing",
    "by_paycheck",
    "plan_parts",
    "planned_by_part",
    "spent_of",
]
