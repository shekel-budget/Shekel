"""
Shekel Budget App -- What each plan has in each paycheck, as every screen draws it.

A bill, an envelope or a transfer is planned for one paycheck.  While it is unpaid it is in one,
and money recorded for it counts in one (step#6533).  All are the same paycheck today.  Once an
unpaid item waits (step#6538) and a payment counts in the paycheck it was made in (step#6537), one
plan can have something in several: $40.00 of $100.00 groceries bought in one and the rest still
waiting in the next.

**What a plan has in one paycheck is one value here**, a :class:`PlanPart`, and a screen draws
parts: the grid's cells, the phone's cards and Plan tab, a purchase list, a companion's page.  So
no screen asks a plan which paycheck it was planned for to learn where to draw it, and what it
draws is known by the plan AND the paycheck (:class:`PartKey`).

**It asks two rules and holds neither**: which paycheck an unpaid item is in
(:attr:`~app.services.unpaid_item.ItemPaychecks.now_in`, off the read pass's one list) and which
one recorded money counts in (:meth:`~app.services.money_moved.Share.counted_in`).  A reader of
one of those alone asks it there: what is still due asks the first, the ledger's lines the second.

**A price stays the plan's.**  Pricing is the amount model's and is asked once for a page, so a
part is handed its plan's figures (:meth:`PlanPart.against`).  How they divide between two
parts of one plan is step#6538's to say; no plan has two today.

Services-boundary discipline (``CLAUDE.md`` Architecture): no Flask symbol and no write.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import NamedTuple

from app.services.balance_at import BalanceContext, unpaid
from app.services.money_moved import Share, movement_figure_for, recorded_for_each
from app.services.pay_calendar import DerivedPeriod, FiledRow
from app.services.planned_and_spent import PlannedAndSpent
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
        recorded: What was recorded for the plan that counts in it, in the order a list shows.
    """

    item: PlanItem
    paycheck: DerivedPeriod
    unpaid_here: bool
    recorded: tuple[Share, ...]

    @property
    def key(self) -> PartKey:
        """Which part it is."""
        return PartKey(cell_key(self.item), self.paycheck.period_id)

    @property
    def purchases(self) -> list[Share]:
        """The purchases among what was recorded, a payment left out."""
        return [share for share in self.recorded if share.is_purchase]

    @property
    def spent(self) -> Decimal:
        """What was recorded here, in the plan's own direction: ``0`` where nothing was."""
        return sum(
            (movement_figure_for(share.plan, share.amount) for share in self.recorded),
            _NOTHING,
        )

    @property
    def settled(self) -> Decimal | None:
        """What a paid plan recorded here, which a screen shows in place of what it planned.

        ``None`` for a plan that is not paid
        (:func:`~app.services.row_valuation.settled_figure`, which says which those are).
        """
        return None if settled_figure(parent_of(self.item)) is None else self.spent

    def against(self, plan: PlannedAndSpent) -> PlannedAndSpent:
        """Return the plan's figures with what was spent on it HERE: what is left, or over.

        Args:
            plan: The plan's own, from the page's one map
                (:func:`~app.services.cash_ledger.money_by_key`).
        """
        return replace(plan, spent=self.spent)


def plan_parts(items: Iterable[PlanItem], ctx: BalanceContext) -> list[PlanPart]:
    """Return what each of *items* has in each paycheck, plan by plan in the order given.

    A plan has a part in the paycheck it is in while unpaid, and in each its recorded money
    counts in.  **One with neither is drawn where it was planned**: a cancelled one, which keeps
    its cell so its owner can undo the cancel (ruling#6683), and one closed at ``$0.00``, which
    holds no record (ruling **R-BAL82**).

    What was recorded is read once for them all
    (:func:`~app.services.money_moved.recorded_for_each`).

    Args:
        items: Rows and transfer sides of the pass's owner, each once.
        ctx: The read pass, opened after whatever the request wrote.

    Returns:
        At least one part for each item, the one it is unpaid in first.

    Raises:
        RuntimeError: A plan in a paycheck the owner's calendar lacks.
    """
    held_unpaid, calendar = unpaid(ctx), ctx.calendar()
    drawn = list(items)
    parts: list[PlanPart] = []
    for item, recorded in zip(drawn, recorded_for_each(drawn), strict=True):
        waiting = held_unpaid.of(item)
        now_in = None if waiting is None else waiting.paychecks.now_in
        held: dict[DerivedPeriod, list[Share]] = {} if now_in is None else {now_in: []}
        for share in recorded:
            held.setdefault(share.counted_in(calendar), []).append(share)
        if not held:
            held[calendar.require_period(FiledRow.for_row(parent_of(item)))] = []
        parts.extend(
            PlanPart(item, paycheck, paycheck == now_in, tuple(shares))
            for paycheck, shares in held.items()
        )
    return parts


__all__ = ["PartKey", "PlanPart", "plan_parts"]
