"""
Shekel Budget App -- Transaction Service: what UNDOING a payment means.

**One act takes a paid row back** (step#6229): Undo payment on a bill, Undo
deposit on money that came in, Reopen on an envelope closed from its purchases
(``status_seam.undo_act`` says which).  :func:`undo_payment` sets the row back
to Projected through the one status door, and the status seam takes its payment
away, so the row is waiting to be paid again on its own account at its plan's
figure.  One a bank line is matched to is not undone: undo the match first
(**ruling#563**).  A row's purchases are no payment of its
own, so a reopened envelope keeps them.

**A row on a credit card is undone by the same act** (ruling#2887: "Paid means
paid"), which was "Undo CC", a verb of :mod:`._credit`, until task#6502.
Where the card's payoff already sent the money, the card keeps it, and the
paid row's page says by how much before the press
(:func:`payment_leaves_in_credit`, task#3095).

Architecture: no Flask imports; reads the row and, on the caller's read pass,
the card's balance without the payment; mutates through the status door only;
does not commit.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app import ref_cache
from app.enums import StatusEnum
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import money_writer
from app.services.balance_at import (
    BalanceContext,
    cash_balance_without_movement,
)
from app.services.money_moved import Share
from app.services.status_seam import (
    card_it_is_on,
    card_put_on,
    reject_an_undo_of_nothing,
)
from app.services.transaction_service._door import (
    StatedRecord,
    apply_requested_status,
)
from app.utils.money import ZERO


def undo_payment(txn: Transaction, payment_id: int | None = None) -> None:
    """Take a payment of *txn* back: it goes, and the row waits for that money again.

    Goes through ``apply_requested_status``, the door every status change of a
    row takes, so the seam's refusals hold it: a card's Cash back row stays
    paid, a repeating row on or before its account's opening may not be planned
    as unpaid, and an envelope whose leftover was carried into one already paid
    waits for that one (``status_seam.undo_refusal`` names the three, which the
    row's page says before the press).  The figure goes with the payment, so
    the next Paid books what the plan then still owes or the figure typed then.  The seam logs
    a payment leaving a card it was put on (``credit_unmarked``).

    **A bill paid in several is open once any of them is taken back** (step#6239), and keeps the
    others: of $120.00 paid $70.00 and $50.00, undoing the $70.00 leaves $70.00 to come.  One
    paid in part is open already and stays so.

    Args:
        txn: The row pressed, already proven the caller's by the door.
        payment_id: Which payment (``money_moved.Side.id``); ``None`` for the only one a paid
            row holds, or to reopen one that no payment finished, which keeps what it holds.

    Raises:
        ValidationError: When *txn* is not paid and no payment is named
            (``status_seam.reject_an_undo_of_nothing``), when the one named is gone or none is
            and *txn* was paid in several, or on the seam's
            refusals above.
        MatchedToABankLine: When a bank line is matched to its payment.
    """
    if payment_id is None:
        reject_an_undo_of_nothing(txn)
    apply_requested_status(
        txn, ref_cache.status_id(StatusEnum.PROJECTED),
        stated=StatedRecord(payment_id=payment_id),
    )


def take_back_further(bill: Transaction, payment_id: int) -> None:
    """Take off *bill* a charge that was added once it was Paid, and leave it as it was then.

    The inverse of :func:`~._settle.pay_further` (step#8039).  Software was Paid by a charge of
    $110.00 and a second of $90.00 was added: undone, it is Paid at $110.00 again, and no $90.00
    is waiting to be paid.  :func:`undo_payment` is the act for a payment that was part of paying
    the bill, and opens it.

    **Nothing is said of a card it was on**: the bill is on it still, by the charge that paid it.

    Args:
        bill: The bill, already proven the caller's.  One opened since stays open.
        payment_id: The charge's payment (``money_moved.Side.id``), which no bank line is
            matched to any more.

    Raises:
        MatchedToABankLine: When one is.
        ValueError: When the bill would be left Paid by nothing: a programming error.
    """
    money_writer.remove([payment_id], stays_paid=bill)


@dataclass(frozen=True)
class LeftInCredit:
    """The card a bill's payment would leave in credit by going, and by how much.

    Attributes:
        card: The card the payment is on.
        figure: What the card would hold, above ``$0.00``.
        by_an_undo: Whether the undo leaves it so, as moving the payment to
            another account always does.  Not for a bill that lives on the
            card: undone, it is planned there again, and a bill on a card
            counts from its own date paid or not (task#2928).
    """

    card: Account
    figure: Decimal
    by_an_undo: bool


def payment_leaves_in_credit(
    txn: Transaction, payment: Share, ctx: BalanceContext,
) -> LeftInCredit | None:
    """Return the card *payment* of *txn* would leave in credit by going, or ``None``.

    **Said for the two acts that take a payment off a card** (task#3095,
    ruling#3955): the undo, and a "Paid from" pick that moves it to another
    account (ruling#6496).  What the card holds after either is its balance
    with that payment left out (``balance_at.cash_balance_without_movement``),
    read at the pass's day as every card balance is.  Where the payoff row
    already sent the money, the card keeps it: $800 of groceries put on the
    Visa Jan 3 and Jan 16's $800 payoff marked Paid leave the Visa $800.00 in
    credit.  A payoff row not yet marked has sent nothing: it lands tomorrow at
    the earliest (ruling R-G), so read today the card without the purchase owes
    $0.00 and there is nothing to say, and on the days it does land it
    re-prices to what is then owed, $0.00.  A true-up after the payment holds
    the card where it was stated.

    **A bill that lives on the card is asked for the move alone**
    (:attr:`LeftInCredit.by_an_undo`): paid from checking instead, it leaves
    the card's money where it is, but undone it is the card's to pay again.
    Worked: an $800 bill of the Visa's own, paid there, and an $800 payoff
    marked Paid.  Moved to checking the Visa holds 0 + 800 = $800.00; undone it
    holds -800 + 800 = $0.00.  Until task#6502 such a bill was not asked at all.

    The line states the figure and nothing more, decided under R-BAL207: a
    refund can leave a card in credit too, so it does not say the money was
    sent for this purchase.

    Args:
        txn: The row.
        payment: The one of its payments that would go (``money_moved.payments_of``).
        ctx: The route's read pass for the row's owner.

    Returns:
        The :class:`LeftInCredit`, or ``None`` when *payment* is no bill's paid on a
        card, or the card is left at or below ``$0.00``.

    Raises:
        ForeignAccountError: When *ctx* is another owner's pass.
    """
    card = None if txn.is_income else card_it_is_on(payment)
    if card is None:
        return None
    figure = cash_balance_without_movement(card, ctx, ctx.as_of, payment.side.id)
    if figure <= ZERO:
        return None
    return LeftInCredit(
        card=card, figure=figure, by_an_undo=card_put_on(txn, payment) is not None,
    )
