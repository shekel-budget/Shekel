"""What each thing an undo touched is once the undo is done, read as every page reads it.

**One answer for the question asked before an undo and for its receipt** (step#7253).  The
question is the act itself, done and then taken back by the route, so each figure here is what
the app says afterwards, and none is worked out a second time: $115.00, paid Oct 4, where the
bank's line had said $120.00 of Oct 6; a card's payment waiting again, at what the card owes with
the payment gone.

Read when the whole act is done and not before: an import's delete also takes back balances its
file placed on a card, which is what the card's next payment is worked out from.

Services-boundary discipline: reads only, no Flask import.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from app.enums import CardItemKindEnum
from app.models.transfer import Transfer
from app.services.balance_at import BalanceContext
from app.services.card_item import item_kinds_of_rows
from app.services.cash_ledger import money_by_key
from app.services.money_moved import payments_of_each, shares_of
from app.services.old_card_payment import what_an_undo_leaves
from app.services.planned_and_spent import PlannedAndSpent
from app.services.transfer_legs import (
    PlanItem,
    TransferLeg,
    cell_key,
    parent_of,
    transfer_side_leg,
)
from app.utils.balance_predicates import is_cancelled

from ._undone import Afterwards, KeptBy, Reading, UndoneItem, UndoPlan


@dataclass(frozen=True)
class ShownBy:
    """The other account's bank line, which still shows a transfer.

    Attributes:
        account_name: The account.
        posted_on: The day its bank posted it.
    """

    account_name: str
    posted_on: date


@dataclass(frozen=True)
class Became:
    """One thing an undo touched, and what it is now.

    Attributes:
        item: The thing, and which of the four became of it.
        reading: What the pages say was recorded of it, ``None`` where nothing is any more
            and for an envelope.
        waiting: What it was planned at and what is still recorded for it, where it is unpaid
            again.
        cancelled: Why it is cancelled and not waiting, for a card's payment from an earlier
            schedule (:mod:`app.services.old_card_payment`).
        shown_by: The bank line that keeps a transfer, where another account's does.
        card_item: Which of a card's own items a purchase that goes back is recorded under
            (interest, a fee, cash back), ``None`` for one he bought.
    """

    item: UndoneItem
    reading: Reading | None = None
    waiting: PlannedAndSpent | None = None
    cancelled: str | None = None
    shown_by: ShownBy | None = None
    card_item: CardItemKindEnum | None = None


def what_became(undone: UndoPlan, ctx: BalanceContext) -> tuple[Became, ...]:
    """Return each thing *undone* names with what it is now, in the plan's order.

    Args:
        undone: What the undo did.
        ctx: A read pass begun after the whole act, for what is left of an unpaid item.

    Raises:
        BaselineMissingError: When something is unpaid again and no scenario can price it.
    """
    standing = shares_of({
        item.matched.side_id for item in undone.items
        if item.matched is not None and item.afterwards in (Afterwards.BACK, Afterwards.STAYS)
    })
    waiting = money_by_key((item.plan for item in undone.unpaid), ctx.amounts()) if (
        undone.unpaid
    ) else {}
    shown_by = _still_shown(undone.stays)
    card_items = item_kinds_of_rows(
        item.plan for item in undone.left(Afterwards.BACK) if item.purchase_id is not None
    )

    def became(item: UndoneItem) -> Became:
        """Return what *item* is now; of one that went, nothing is left to read."""
        if item.afterwards is Afterwards.REMOVED:
            return Became(item)
        if item.afterwards is Afterwards.UNPAID:
            return Became(
                item, waiting=waiting.get(cell_key(item.plan)),
                cancelled=_cancelled(item.plan, ctx),
            )
        return Became(
            item,
            reading=None if item.matched is None else Reading.of(standing[item.matched.side_id]),
            shown_by=shown_by.get(cell_key(item.plan)),
            card_item=None if item.purchase_id is None else card_items.get(item.plan.id),
        )

    return tuple(became(item) for item in undone.items)


def _still_shown(kept: Iterable[UndoneItem]) -> dict[int | tuple[int, int], ShownBy]:
    """Return the other account's line for each transfer among *kept* that one keeps.

    Args:
        kept: What stays.

    Returns:
        ``{the kept side's cell key: the line on the other side}``.
    """
    sides = [
        item.plan for item in kept
        if item.kept_by is KeptBy.ANOTHER_LINE and isinstance(item.plan, TransferLeg)
    ]
    others = [
        transfer_side_leg(side.transfer, is_income=not side.is_income) for side in sides
    ]
    return {
        cell_key(side): ShownBy(_account_name(other), payment.side.bank_day.civil)
        for side, other, (payment,) in zip(
            sides, others, payments_of_each(others), strict=True,
        )
    }


def _account_name(leg: TransferLeg) -> str:
    """Return the name of the account *leg* is on."""
    transfer = leg.transfer
    return (transfer.to_account if leg.is_income else transfer.from_account).name


def _cancelled(plan: PlanItem, ctx: BalanceContext) -> str | None:
    """Return why an undone payment is cancelled and not waiting to be paid, or ``None``.

    Args:
        plan: The bill, deposit or side of a transfer, its payment undone.
        ctx: The read pass.
    """
    paid = parent_of(plan)
    if not isinstance(paid, Transfer) or not is_cancelled(paid):
        return None
    return what_an_undo_leaves(paid, ctx)
