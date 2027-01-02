"""
Shekel Budget App -- What a paid item's page says of undoing it (step#6229).

A paid item's window says what happened, with one button at its foot that takes the
payment back (ruling#6495): Undo, or Reopen.  The button asks first, and the question
names what goes and what the item is afterwards.  This module reads those facts, for the
transaction's window and the transfer's; ``templates/_paid_item_macros.html`` puts them in
words.

**Where the undo would be refused the button says why, and asks nothing**
(``services.item_acts``): :attr:`RowUndo.refusal` / :attr:`TransferUndo.refusal`
(``status_seam.undo_refusal``, the doors' own answer), or the bank line the
payment is matched to.

**A payment matched to a bank line is the bank's until the match is undone**
(**ruling#563**): its amount, the day the bank took it, its account and its being
there at all.  The day he paid it is his own to put right all the same (step#6537).
So each of the bank's boxes stays where it is, turned off, and the line over them, Undo and
Delete each say which bank line it is and lead to the match, where it is undone
(**ruling#7314**, **ruling#7558**; :attr:`RowUndo.matches` / :attr:`TransferUndo.matches`).

**A bill the bank took in two charges holds a payment for each** (step#8039), and the window
lists them, each with its day, its amount and the way to its own match
(:attr:`RowUndo.payments`).

Reads the item and what the caller's pass already priced, and writes nothing.
"""

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models.account import Account
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services import transfer_legs
from app.services.balance_at import BalanceContext
from app.services.money_moved import (
    NamedMatch,
    matches_of,
    movement_figure_for,
    payment_of,
    payments_of,
    purchases_of,
)
from app.services.old_card_payment import what_an_undo_leaves
from app.services.planned_and_spent import PlannedAndSpent
from app.services.status_seam import (
    UndoAct,
    day_on_record,
    undo_act,
    undo_refusal,
)


@dataclass(frozen=True)
class _Undo:
    """What a paid item's page says of undoing it, whichever kind it is.

    Attributes:
        act: What the undo is called on this item.
        refusal: Why the item itself refuses it, or ``None`` when it does not.
        matches: The matches its payments are in: none for a payment no bank line is matched
            to, and for an item holding none.  A transfer's one payment can be in two, the
            account it left first.  A bill's payments are each in their own, in the order they
            can be undone.
    """

    act: UndoAct
    refusal: str | None
    matches: tuple[NamedMatch, ...]

    @property
    def is_offered(self) -> bool:
        """Return whether the page has an Undo to press."""
        return self.refusal is None and not self.matches

    def on_account(self, account_id: int) -> NamedMatch | None:
        """Return the match on *account_id*'s statement, or ``None`` when there is none.

        Args:
            account_id: One of the item's accounts.
        """
        return next(
            (match for match in self.matches if match.account_id == account_id), None,
        )


@dataclass(frozen=True)
class RowPayment:
    """One payment of a transaction, which an undo takes away.

    Attributes:
        payment_id: What the box for the day he paid it names it by, a bill holding several.
        amount: What it was.  The payment's own figure and never the row's
            total: a bill can hold purchases as well, and those stay.
        moved_on: The day the money moved.
        paid_on: The day he paid it, or it came in, which says the paycheck it counts in
            (step#6537).  A bank line can have taken the money later; with no line matched
            the two are one day.
        account_name: The account or card it moved through.
        match: The match it is in, or ``None`` where no bank line is matched to it.
    """

    payment_id: int
    amount: Decimal
    moved_on: date
    paid_on: date
    account_name: str
    match: NamedMatch | None


@dataclass(frozen=True)
class RowUndo(_Undo):
    """What a paid transaction's page says of undoing it.

    Attributes:
        payments: What paid it, by the day each was paid: one, or one for each charge the bank
            made of it (step#8039).  None for a row no payment finished: an envelope closed
            from its purchases, or anything closed with nothing left to pay.
        day: The day the last payment moved, or the day the row was closed where it
            holds none (``status_seam.day_on_record``).
        purchases: How many purchases the row keeps.
        held_back: What the row holds back again for an envelope once it is
            open: its budget less its purchases, never below zero, which is
            what an open envelope reserves.
    """

    payments: tuple[RowPayment, ...]
    day: date | None
    purchases: int
    held_back: Decimal

    @property
    def payment(self) -> RowPayment | None:
        """The one payment it takes away, or ``None`` where there is none or are several."""
        return self.payments[0] if len(self.payments) == 1 else None

    @property
    def reopens(self) -> bool:
        """Whether this takes no payment away: an envelope closed from its purchases, say."""
        return self.act.reopens


@dataclass(frozen=True)
class TransferMove:
    """The payment an undo of a transfer takes away, on both its accounts.

    Attributes:
        paid_on: The day he paid it, which says the paycheck both sides count in
            (step#6537), and never after it left.
        left_on: The day it left the account it came from.
        reached_on: The day it reached the other.  Usually the same day.
    """

    paid_on: date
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
        txn: The row the page is drawn for, with what moved for it loaded or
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
    recorded = [] if txn.closed_on is not None else payments_of(txn)
    matches = matches_of([each.side.id for each in recorded])
    payments = tuple(
        RowPayment(
            payment_id=each.side.id,
            amount=movement_figure_for(txn, each.amount),
            moved_on=each.side.bank_day.civil,
            paid_on=each.happened.day,
            account_name=db.session.get(Account, each.side.account_id).name,
            match=matches.get(each.side.id),
        )
        for each in recorded
    )
    settled = day_on_record(txn)
    paid = sum((each.amount for each in payments), Decimal("0"))
    return RowUndo(
        act=undo_act(txn),
        refusal=undo_refusal(txn),
        # The last recorded first: a charge added to a paid bill is undone before the match
        # of the payment it was added beside (``statement_match._undo_plan``).
        matches=tuple(
            matches[side_id] for side_id in sorted(matches, reverse=True)
        ),
        payments=payments,
        day=None if settled is None else settled.day,
        purchases=len(purchases_of(txn)),
        # The undo takes what was paid and keeps the purchases.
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
    payments = [
        payment for leg in transfer_legs.side_legs(xfer)
        if (payment := payment_of(leg)) is not None
    ]
    days = {
        payment.side.account_id: payment.side.bank_day.civil for payment in payments
    }
    # Both sides' at once: a match names one side's record, on its own account.
    matches = matches_of([payment.side.id for payment in payments])
    return TransferUndo(
        act=undo_act(xfer),
        refusal=undo_refusal(xfer),
        matches=tuple(
            matches[payment.side.id] for payment in payments
            if payment.side.id in matches
        ),
        moved=TransferMove(
            paid_on=payments[0].happened.day,
            left_on=days[xfer.from_account_id],
            reached_on=days[xfer.to_account_id],
        ) if days else None,
        leaves_it=what_an_undo_leaves(xfer, ctx),
    )
