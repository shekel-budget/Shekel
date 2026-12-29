"""
Shekel Budget App -- What a paid item's page says of undoing it (step#6229).

A paid item's page opens on its payment's own boxes, with one button above them
that takes the payment back (ruling#6495): Undo payment, Undo deposit or
Reopen.  The button asks first, and the question names what goes and what the
item is afterwards.  This module reads those facts, for the transaction's page
and the transfer's; ``templates/_paid_item_macros.html`` puts them in words.

**Where the undo would be refused there is no button**, and the reason stands in
its place: :attr:`RowUndo.refusal` / :attr:`TransferUndo.refusal`
(``status_seam.undo_refusal``, the doors' own answer), or the bank line the
payment shares with other items, which no act takes it out of (**ruling#563**).

**What a bank line says of the payment is locked on the page** (**ruling#7314**):
its amount and the day it moved come from the line it is matched to, so each box
stays where it is, turned off, and the page says which line and leads to the
match (:attr:`RowUndo.matched` / :attr:`TransferUndo.matched`).

Reads the item and what the caller's pass already priced, and writes nothing.
"""

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models.account import Account
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services import match_withdrawal, transfer_legs
from app.services.balance_at import BalanceContext
from app.services.match_withdrawal import MatchWithdrawal
from app.services.money_moved import (
    movement_figure_for,
    payment_of,
    purchases_of,
)
from app.services.old_card_payment import what_an_undo_leaves
from app.services.planned_and_spent import PlannedAndSpent
from app.services.status_seam import (
    UndoAct,
    day_on_record,
    pending_payment_withdrawal,
    undo_act,
    undo_refusal,
)


@dataclass(frozen=True)
class _Undo:
    """What a paid item's page says of undoing it, whichever kind it is.

    Attributes:
        act: What the undo is called on this item.
        refusal: Why the item itself refuses it, or ``None`` when it does not.
        matched: The bank lines the payment is matched to, on every account it is on, or
            ``None`` for an item holding no payment.  One read for what the page locks, for
            the lines the undo's question says it frees and for the field that posts them
            back (ruling **R-CC127**).
    """

    act: UndoAct
    refusal: str | None
    matched: MatchWithdrawal | None

    @property
    def is_shared(self) -> bool:
        """Return whether the payment shares a bank line, so nothing takes it out."""
        return self.matched is not None and bool(self.matched.standing)

    @property
    def is_offered(self) -> bool:
        """Return whether the page has an Undo to press."""
        return self.refusal is None and not self.is_shared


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
class RowUndo(_Undo):
    """What a paid transaction's page says of undoing it.

    Attributes:
        payment: The payment it takes away, or ``None`` for a row that holds
            none: an envelope closed from its purchases, or anything closed at
            ``$0.00``.
        day: The day the payment moved, or the day the row was closed where it
            holds none (``status_seam.day_on_record``).
        purchases: How many purchases the row keeps.
        held_back: What the row holds back again for an envelope once it is
            open: its budget less its purchases, never below zero, which is
            what an open envelope reserves.
    """

    payment: RowPayment | None
    day: date | None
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
class TransferUndo(_Undo):
    """What a paid transfer's page says of undoing it.

    Attributes:
        moved: The days it moved, or ``None`` for one closed at ``$0.00``,
            which holds no payment on either side.
        leaves_it: What the undo leaves the transfer, where that is not waiting to
            be paid again: a card's payment from an earlier schedule is left cancelled
            (:func:`~app.services.old_card_payment.what_an_undo_leaves`).
            ``None`` for every other.
    """

    moved: TransferMove | None
    leaves_it: str | None


def row_undo(txn: Transaction, money: PlannedAndSpent) -> RowUndo | None:
    """Return what *txn*'s page says of undoing it, or ``None`` when it is not paid.

    Args:
        txn: The row the page is drawn for, with ``entries`` loaded or
            loadable.
        money: What it was to cost, carried money included, and what was used of
            it, as the page's own pass priced it (``RenderAmounts.money``).

    Returns:
        The :class:`RowUndo`, or ``None``.

    Raises:
        AmountUnresolvable: From ``status_seam.undo_refusal``.
        UnsupportedStateError: From ``status_seam.undo_refusal``.
    """
    if not txn.status.is_settled:
        return None
    payment = payment_of(txn)
    settled = day_on_record(txn)
    paid = (
        Decimal("0") if payment is None
        else movement_figure_for(txn, payment.amount)
    )
    return RowUndo(
        act=undo_act(txn),
        refusal=undo_refusal(txn),
        matched=pending_payment_withdrawal(txn),
        payment=None if payment is None else RowPayment(
            amount=paid,
            moved_on=payment.side.bank_day.civil,
            account_name=db.session.get(Account, payment.side.account_id).name,
        ),
        day=None if settled is None else settled.day,
        purchases=len(purchases_of(txn)),
        # The undo takes the payment and keeps the purchases.
        held_back=replace(money, spent=money.spent - paid).left,
    )


def transfer_undo(xfer: Transfer, ctx: BalanceContext) -> TransferUndo | None:
    """Return what *xfer*'s page says of undoing it, or ``None`` when it is not paid.

    Args:
        xfer: The transfer the page is drawn for, its sides' records
            pre-loaded (``transfer_legs.preload_side_records``).
        ctx: The page's read pass.

    Returns:
        The :class:`TransferUndo`, or ``None``.
    """
    if not xfer.status.is_settled:
        return None
    # The records of both sides at once: a match names one side's, on its own account.
    payments = [
        payment for leg in transfer_legs.side_legs(xfer)
        if (payment := payment_of(leg)) is not None
    ]
    days = {
        payment.side.account_id: payment.side.bank_day.civil for payment in payments
    }
    return TransferUndo(
        act=undo_act(xfer),
        refusal=undo_refusal(xfer),
        matched=match_withdrawal.pending_for_movements(
            [payment.side.id for payment in payments],
        ) if payments else None,
        moved=TransferMove(
            left_on=days[xfer.from_account_id],
            reached_on=days[xfer.to_account_id],
        ) if days else None,
        leaves_it=what_an_undo_leaves(xfer, ctx),
    )
