"""
Shekel Budget App -- Transaction Service: the envelope a companion may reopen.

A companion closes an envelope with one press, and pressed it by accident while
adding a purchase; until step#7082 only the owner could take that back
(ruling#7345).  This module says which closed rows are theirs to reopen, and
reopens one.

**The rule is one sentence: a row closed the way their own press closes one.**
Who closed a row is not stored, and need not be, because what a close leaves on
the row says which act it was.  Their close links the row to no other.  It closes an
envelope on its purchases, and books one with none at the figure the app prices, on the
row's own account.  A row that says anything else was closed by an act they do not
have, and their closing it again would not put it back.  Worked, for the
leftover the owner carried: $100.00 planned, $40.00 spent, $60.00 carried into a
next envelope planned at $100.00.  Reopened and marked paid again by a companion,
that next one stays at $100.00 where it was $160.00, since only Carry Forward
carries.

**The same rule says which amounts a companion's own purchase may take the place of**
(step#6239): an envelope closed at one amount gives it up to the first purchase added, and
a companion adds one only where they could have taken the amount off themselves
(``entry_service.amount_stays_refusal``).

**One rule, read twice**: the card draws its Undo, or says why there is none,
from :func:`companion_reopen_refusals`, and the door asks
:func:`companion_reopen_refusal` of the row again before it writes.

Architecture: no Flask imports; reads the row, its payment and the matches naming
it; mutates through :func:`._undo.undo_payment` only; does not commit.
"""

from collections.abc import Iterable, Mapping

from app.exceptions import ValidationError
from app.models.transaction import Transaction
from app.services.money_moved import explained, movement_figure_for, payments_of
from app.services.planned_and_spent import PlannedAndSpent
from app.services.status_seam import (
    reject_an_undo_of_nothing,
    undo_refusal,
)
from app.services.transaction_service._undo import undo_payment
from app.utils.balance_predicates import settled_status_ids


def companion_reopen_refusal(txn: Transaction, money: PlannedAndSpent) -> str | None:
    """Return why a companion may not reopen closed *txn*, or ``None`` where they may.

    Asked in this order, what the row itself says first and the queries last:

    * a bill, which is no envelope: its payment is the owner's to undo;
    * a row linked to the next paycheck's, which Carry Forward alone writes
      (``carry_forward_service._execute``);
    * a row holding neither a payment nor a purchase, which is what Carry Forward
      leaves of an envelope nobody spent from, and what an amount of $0.00 typed by
      the owner does.  A companion's press would book its whole plan.  One they
      closed from its purchases and then emptied is the same row, no fact on it
      tells the three apart, and a purchase added to it makes it theirs again;
    * a payment a companion's press could not have made
      (:func:`_payment_refusal`);
    * what the owner's own undo is refused for (``status_seam.undo_refusal``).
      Its sentences name the owner's accounts and tell them what to do, so here
      the sentence says only whose it is.

    **An envelope closed from its purchases stays theirs whoever closed it**:
    closed again it comes out the same, since its purchases are its record.

    Args:
        txn: A row that is settled, what moved for it and its ``template`` loaded or
            loadable.
        money: What it was to cost and what was spent on it
            (``cash_ledger.money_by_key``).

    Returns:
        The sentence the card shows and the door refuses with, naming the row, or
        ``None``.

    Raises:
        AmountUnresolvable: From ``status_seam.undo_refusal``.
        UnsupportedStateError: From ``status_seam.undo_refusal``.
    """
    theirs = "so only the account owner can reopen it."
    if not (txn.tracks_purchases or txn.purchases):
        return f"{txn.name} is a bill, so only the account owner can undo its payment."
    if txn.rolled_into_id is not None:
        return (
            f"{txn.name} was closed when its paycheck was carried forward, {theirs}"
        )
    if not txn.shares:
        return f"Nothing is spent in {txn.name}, {theirs}"
    reason = _payment_refusal(txn, money)
    if reason is not None:
        return f"{txn.name} {reason}, {theirs}"
    if undo_refusal(txn) is not None:
        return f"Only the account owner can reopen {txn.name}."
    return None


def _payment_refusal(txn: Transaction, money: PlannedAndSpent) -> str | None:
    """Return what *txn*'s payment says that a companion's press cannot, or ``None``.

    **More than one is the owner's**: their press books one, for the whole of what is left, and
    says nothing of which to take back.

    Their press names no account and no amount, and shows them no bank balance and
    no statement line.  Undone, each of these facts would go with the payment and
    their next press would not put it back:

    * **another account**, savings the owner paid it from say.  Never a card:
      Credit takes no envelope (:func:`._credit.mark_as_credit`);
    * **a figure somebody stated**, where the press books the plan's, so one that is not the
      plan's (step#7254's Decision);
    * **a tick in a balance the owner typed**, which the undo drops without a word;
    * **a bank line**, whose match only the owner can undo.  The undo of the
      payment refuses it itself (``money_writer._matched``), in words for them.

    Args:
        txn: The settled row.
        money: As :func:`companion_reopen_refusal` takes it.

    Returns:
        The clause that follows the row's name, or ``None`` for a row holding no
        payment or one a companion's press could have made.
    """
    payments = payments_of(txn)
    if len(payments) != 1:
        return "was paid in more than one payment" if payments else None
    (payment,) = payments
    if payment.side.account_id != txn.account_id:
        return "was paid from another account"
    # The payment's own figure: purchases an item holds as well stay when it is undone.
    if movement_figure_for(txn, payment.amount) != money.planned:
        return "was closed at an amount somebody entered"
    if payment.side.balance_id is not None:
        return "is counted in a bank balance the account owner typed"
    if explained([payment.side.id]):
        return "is matched to the bank statement"
    return None


def companion_reopen_refusals(
    rows: Iterable[Transaction], money: Mapping[int, PlannedAndSpent],
) -> dict[int, str | None]:
    """Return :func:`companion_reopen_refusal` of each closed row in *rows*, by its id.

    What a companion's cards draw from.  A row that is not closed has nothing to
    take back and no entry.

    Args:
        rows: The rows a companion's page shows.
        money: What each was to cost and what was spent on it, as the page priced them
            (``cash_ledger.money_by_key``).

    Returns:
        ``{row id: the refusal, or None where they may reopen it}``.

    Raises:
        AmountUnresolvable: From :func:`companion_reopen_refusal`.
        UnsupportedStateError: From :func:`companion_reopen_refusal`.
    """
    closed = settled_status_ids()
    return {
        row.id: companion_reopen_refusal(row, money[row.id])
        for row in rows if row.status_id in closed
    }


def reopen_for_a_companion(txn: Transaction, money: PlannedAndSpent) -> None:
    """Reopen *txn* for a companion: the one undo, where it is theirs to press.

    Args:
        txn: The row, already proven visible to the companion by the door.
        money: As :func:`companion_reopen_refusal` takes it.

    Raises:
        ValidationError: When *txn* is not closed, or is not theirs to reopen
            (:func:`companion_reopen_refusal`).
        AmountUnresolvable: From :func:`companion_reopen_refusal`.
        UnsupportedStateError: From :func:`companion_reopen_refusal`.
    """
    reject_an_undo_of_nothing(txn)
    refusal = companion_reopen_refusal(txn, money)
    if refusal is not None:
        raise ValidationError(refusal)
    undo_payment(txn)
