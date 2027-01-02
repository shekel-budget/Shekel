"""
Shekel Budget App -- Everything one row of the grid holds in one paycheck: a box.

Wedding Clothes in the Dec 17 paycheck is three purchases.  The grid shows them as one box
with their total and a small 3, and a press on it lists all three (ruling#7985, ruling#8002).
This says what is in each box (:func:`grid_boxes`) and what a box of several comes to
(:func:`sums_by_box`), for the table, the phone's rows, the Plan tab and the list.

**A box with one live plan is drawn as that plan**, as a cell always was, and has no sums on
a page.

**A transfer's side is never in a box with another.**  Each is a transfer of its own with a
press of its own, and the row they share is a name and no item.

Services-boundary discipline (``CLAUDE.md`` Architecture): no Flask symbol and no write.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import NamedTuple

from app.services.grid_view_service import GridRow, drawn_status_of, row_of
from app.services.hand_paid_bills import HandPaid, HandPaidMark
from app.services.pay_calendar import DerivedPeriod
from app.services.plan_parts import PartKey, PlanPart, planned_by_part
from app.services.planned_and_spent import PlannedAndSpent
from app.services.transfer_legs import cell_key
from app.utils.balance_predicates import is_cancelled

_NOTHING = Decimal("0")

#: Which of the bills in one box lights it, the most pressing first.
_MOST_PRESSING = (HandPaid.LATE, HandPaid.TO_PAY, HandPaid.SENT, HandPaid.AHEAD)


class BoxKey(NamedTuple):
    """Which box one is, for a page's map of what each of several comes to.

    Attributes:
        row: The row it is in.
        period_id: The paycheck's id.
    """

    row: GridRow
    period_id: int | None


@dataclass(frozen=True)
class GridBox:
    """What one row holds in one paycheck.

    Attributes:
        row: The row.
        paycheck: The paycheck.
        parts: What each plan in it has there, one or more: the live ones before the
            cancelled, each half in the order it was given.
    """

    row: GridRow
    paycheck: DerivedPeriod
    parts: tuple[PlanPart, ...]

    @property
    def key(self) -> BoxKey:
        """Which box it is."""
        return BoxKey(self.row, self.paycheck.period_id)

    @property
    def lead(self) -> PlanPart:
        """The part drawn where the box has no total, and the one a press on it names."""
        return self.parts[0]

    @property
    def live(self) -> tuple[PlanPart, ...]:
        """The parts that count: a cancelled plan counts for nothing (ruling#6683)."""
        return tuple(part for part in self.parts if not is_cancelled(part.item))

    @property
    def unpaid(self) -> tuple[PlanPart, ...]:
        """The live parts that are not paid, received or closed."""
        return tuple(part for part in self.live if part.settled is None)

    @property
    def is_divided(self) -> bool:
        """Whether a plan in it has something in another paycheck too (step#6537)."""
        return any(part.is_divided for part in self.parts)

    @property
    def has_a_total(self) -> bool:
        """Whether it says what several plans come to, and how many they are."""
        return len(self.live) > 1

    @property
    def lists_what_is_in_it(self) -> bool:
        """Whether a press on it lists what it holds: more than one plan, cancelled or not.

        A cancelled plan beside a live one is reached by the list alone, and only there can
        its cancel be undone.
        """
        return len(self.parts) > 1


@dataclass(frozen=True)
class BoxSums:
    """What the live plans of a box come to.

    Attributes:
        box: The box.
        planned: What the live plans in it were to cost in this paycheck, where one of them
            came to another amount than it was planned at; ``None`` where each came to just
            that.  One planned at ``$0.00`` was not planned at all, a refund or a charge nobody
            expected (ruling#7757), and is no such one.
        paid: What was paid or spent on them so far.
        left: What is still to be paid or spent.
        mark: The most pressing mark among the bills its owner pays by hand, or ``None``.
    """

    box: GridBox
    planned: Decimal | None
    paid: Decimal
    left: Decimal
    mark: HandPaidMark | None

    @property
    def total(self) -> Decimal:
        """What the box takes from its paycheck: ``paid + left``.

        ``$600.00`` of spending money with ``$200.00`` spent, beside a finished ``$40.00``
        purchase: ``$240.00 + $400.00 = $640.00``, which is what the balance under it has
        taken out.  A refund is below zero and lowers it.
        """
        return self.paid + self.left

    @property
    def count(self) -> int:
        """How many live plans it holds."""
        return len(self.box.live)

    @property
    def finished(self) -> int:
        """How many of its live plans are paid, received or closed."""
        return self.count - len(self.box.unpaid)

    @property
    def is_finished(self) -> bool:
        """Whether every live plan in it is paid, received or closed, and there is one."""
        return 0 < self.count == self.finished

    @property
    def is_part_paid(self) -> bool:
        """Whether some of them are paid while another waits to be marked so.

        Spending money still open waits for no such press, so ``$600.00`` set aside beside a
        finished ``$40.00`` purchase is two things and not one of two paid.
        """
        return self.finished > 0 and any(
            not part.item.tracks_purchases for part in self.box.unpaid
        )

    @property
    def on_card(self) -> bool:
        """Whether every live plan is a bill paid on a credit card, and there is one."""
        live = self.box.live
        return bool(live) and all(drawn_status_of(part).on_card for part in live)


def grid_boxes(parts: Iterable[PlanPart]) -> list[GridBox]:
    """Return the boxes *parts* fill, each in the order its first part was given.

    Args:
        parts: What some plans have in each paycheck
            (:func:`~app.services.plan_parts.plan_parts`).  One of a deleted plan is in no
            box.
    """
    held: dict[tuple[GridRow, DerivedPeriod, PartKey | None], list[PlanPart]] = {}
    for part in parts:
        if part.item.is_deleted:
            continue
        row = row_of(part.item)
        alone = part.key if row.item_id is None else None
        held.setdefault((row, part.paycheck, alone), []).append(part)
    return [
        # A stable sort: each half keeps its order.
        GridBox(row, paycheck, tuple(sorted(
            together, key=lambda part: is_cancelled(part.item),
        )))
        for (row, paycheck, _), together in held.items()
    ]


def boxes_by_cell(
    boxes: Iterable[GridBox], period_ids: Collection[int],
) -> dict[BoxKey, list[GridBox]]:
    """Return what each cell of a window draws: an item's one box, or a box a transfer.

    Args:
        boxes: The boxes (:func:`grid_boxes`).
        period_ids: The paychecks the window shows.

    Returns:
        ``{(row, paycheck id): its boxes}``, with nothing for a cell that holds none.
    """
    drawn: dict[BoxKey, list[GridBox]] = {}
    for box in boxes:
        if box.paycheck.period_id in period_ids:
            drawn.setdefault(box.key, []).append(box)
    return drawn


def sums_by_box(
    boxes: Iterable[GridBox],
    money: Mapping[int | tuple[int, int], PlannedAndSpent],
    marks: Mapping[PartKey, HandPaidMark],
) -> dict[BoxKey, BoxSums]:
    """Return what each box that says a total comes to.

    Args:
        boxes: The boxes (:func:`grid_boxes`).
        money: As :func:`sums_of`.
        marks: As :func:`sums_of`.
    """
    return {box.key: sums_of(box, money, marks) for box in boxes if box.has_a_total}


def sums_of(
    box: GridBox,
    money: Mapping[int | tuple[int, int], PlannedAndSpent],
    marks: Mapping[PartKey, HandPaidMark],
) -> BoxSums:
    """Return what the live plans of *box* come to.

    Args:
        box: The box.
        money: What each plan in it was to cost and what was used of it, from the render's
            one map (:func:`~app.services.cash_ledger.money_by_key`).
        marks: The marks of the bills its owner pays by hand
            (:func:`~app.services.hand_paid_bills.marks_by_part`).
    """
    live = box.live
    planned = planned_by_part(live, money)
    came_to_another = any(
        planned[part.key] not in (_NOTHING, part.spent + left_of(part, money))
        for part in live
    )
    return BoxSums(
        box=box,
        planned=sum(planned.values(), _NOTHING) if came_to_another else None,
        paid=sum((part.spent for part in live), _NOTHING),
        left=sum((left_of(part, money) for part in live), _NOTHING),
        mark=min(
            (marks[part.key] for part in live if part.key in marks),
            key=_how_pressing, default=None,
        ),
    )


def left_of(
    part: PlanPart, money: Mapping[int | tuple[int, int], PlannedAndSpent],
) -> Decimal:
    """Return what is still to be paid or spent on *part*'s plan in its paycheck.

    Nothing once it is paid, received or closed, whatever it was planned at, and nothing for
    one that is cancelled.

    Args:
        part: What one plan has in a paycheck.
        money: As :func:`sums_of`.
    """
    if part.settled is not None or is_cancelled(part.item):
        return _NOTHING
    return part.against(money[cell_key(part.item)]).left


def _how_pressing(mark: HandPaidMark) -> tuple[int, date]:
    """Return the order of *mark* among those of one box: by how it stands, then by its day."""
    return _MOST_PRESSING.index(mark.state), mark.day or date.max


__all__ = [
    "BoxKey", "BoxSums", "GridBox", "boxes_by_cell", "grid_boxes", "left_of", "sums_by_box",
    "sums_of",
]
