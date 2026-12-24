"""
Shekel Budget App -- What a paid item's page says of undoing it (step#6229).

A paid item's page opens on its payment's own boxes, with one button above them
that takes the payment back (ruling#6495): Undo payment, Undo deposit or
Reopen.  The button asks first, and the question names what goes and what the
item is afterwards.  This module reads those facts, for the transaction's page
and the transfer's; ``templates/_paid_item_macros.html`` puts them in words.

**Where the undo would be refused there is no button**, and
:attr:`RowUndo.refusal` / :attr:`TransferUndo.refusal` is the reason that
stands in its place (``status_seam.undo_refusal``, the doors' own answer).

Reads the item and what the caller's pass already priced, and writes nothing.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services import transfer_legs
from app.services.cash_ledger import unspent_budget
from app.services.settle_day import recorded_settle_day
from app.services.status_seam import (
    UndoAct,
    covering_movement_of,
    undo_act,
    undo_refusal,
)


@dataclass(frozen=True)
class RowPayment:
    """The payment an undo of a transaction takes away.

    Attributes:
        amount: What it was.  The payment's own figure and never the row's
            total: an envelope closed at a typed figure can hold purchases
            beside it, and those stay.
        moved_on: The day the money moved.
        account_name: The account or card it moved through.
    """

    amount: Decimal
    moved_on: date
    account_name: str


@dataclass(frozen=True)
class RowUndo:
    """What a paid transaction's page says of undoing it.

    Attributes:
        act: What the undo is called on this row.
        refusal: Why it would be refused, or ``None`` when it would not.
        payment: The payment it takes away, or ``None`` for a row that holds
            none: an envelope closed from its purchases, or anything closed at
            ``$0.00``.
        purchases: How many purchases the row keeps.
        held_back: What the row holds back again for an envelope once it is
            open: its budget less its purchases, floored at zero
            (``cash_ledger.unspent_budget``, what a Projected envelope
            reserves).
    """

    act: UndoAct
    refusal: str | None
    payment: RowPayment | None
    purchases: int
    held_back: Decimal

    @property
    def reopens(self) -> bool:
        """Whether this takes no payment away: an envelope closed from its purchases."""
        return self.act is UndoAct.REOPEN


@dataclass(frozen=True)
class TransferMove:
    """The payment an undo of a transfer takes away, on both its accounts.

    Attributes:
        left_on: The day it left the account it came from.
        reached_on: The day it reached the other.  Usually the same day.
    """

    left_on: date
    reached_on: date


@dataclass(frozen=True)
class TransferUndo:
    """What a paid transfer's page says of undoing it.

    Attributes:
        act: What the undo is called.
        refusal: Why it would be refused, or ``None`` when it would not.
        moved: The days it moved, or ``None`` for one closed at ``$0.00``,
            which holds no payment on either side.
    """

    act: UndoAct
    refusal: str | None
    moved: TransferMove | None


def row_undo(txn: Transaction, budget: Decimal) -> RowUndo | None:
    """Return what *txn*'s page says of undoing it, or ``None`` when it is not paid.

    Args:
        txn: The row the page is drawn for, with ``entries`` loaded or
            loadable.
        budget: Its whole planned amount, carried money included, as the
            page's own pass priced it (``RenderAmounts.budgets``).

    Returns:
        The :class:`RowUndo`, or ``None``.

    Raises:
        AmountUnresolvable: From ``status_seam.undo_refusal``.
        UnsupportedStateError: From ``status_seam.undo_refusal``.
    """
    if not txn.status.is_settled:
        return None
    movement = covering_movement_of(txn)
    purchases = txn.purchases
    return RowUndo(
        act=undo_act(txn),
        refusal=undo_refusal(txn),
        payment=None if movement is None else RowPayment(
            amount=movement.amount,
            moved_on=movement.settled_on,
            account_name=movement.account.name,
        ),
        purchases=len(purchases),
        held_back=unspent_budget(budget, purchases),
    )


def transfer_undo(xfer: Transfer) -> TransferUndo | None:
    """Return what *xfer*'s page says of undoing it, or ``None`` when it is not paid.

    Args:
        xfer: The transfer the page is drawn for, its sides' records
            pre-loaded (``transfer_legs.preload_side_records``).

    Returns:
        The :class:`TransferUndo`, or ``None``.
    """
    if not xfer.status.is_settled:
        return None
    days = {
        leg.account_id: recorded_settle_day(leg.record).day
        for leg in transfer_legs.side_legs(xfer) if leg.record is not None
    }
    return TransferUndo(
        act=undo_act(xfer),
        refusal=undo_refusal(xfer),
        moved=TransferMove(
            left_on=days[xfer.from_account_id],
            reached_on=days[xfer.to_account_id],
        ) if days else None,
    )
