"""
Shekel Budget App -- a card's payment left from before it was paid each payday

A card's payment switched from each statement's due date to each payday
(:func:`app.services.card_payoff.switch_payment`) leaves rows its old repeat wrote.
**Every one with no amount typed on it asks for whatever the card owes**, so beside the
payday's own it is a second payment for the same money (step#4601, finding#4927): $800
on the card, one row dated Jan 16 and one Jan 27, and $50 bought between them leaves
checking a paycheck early (task#4807).  **ruling#4909**: one payoff row a paycheck.

So a switch leaves none unpaid, and no page plans one again, by three acts that each ask
:func:`is_an_old_payment`:

* the switch removes each unpaid one, or cancels it where it holds a note
  (:mod:`app.services.card_payoff`);
* undoing a paid one takes its money off both accounts and leaves it CANCELLED, its
  question saying so first (:func:`what_an_undo_leaves`).  The undo is not refused,
  because it is the only way to take back a payment that never happened;
* a cancelled one is refused when set back to unpaid (:func:`set_back_refusal`).

One with an amount typed on it is money of its own, and none of this is said of it.  Nor
of one its owner had deleted, which is no plan; archiving the card and bringing it back
restores the owner's own deletions, one moved by hand among them (finding#1567).

Reads the payment's rows and writes nothing.  Flask-isolated.
"""

from app.models.transfer import Transfer
from app.services.cash_ledger import AmountRule, transfer_amount_rule
from app.services.payoff_row import (
    asks_for_what_is_owed,
    is_paid_each_payday,
    is_payoff_row,
    payoff_rows_beside,
)
from app.utils.balance_predicates import is_cancelled


def is_an_old_payment(transfer: Transfer) -> bool:
    """Return whether *transfer* would be a second payment for what its card owes.

    Args:
        transfer: The transfer, in any state, its definition loaded or loadable.

    Returns:
        ``True`` for a row of a card's payment now sent each payday that its present
        repeat did not write (:func:`~app.services.payoff_row.is_payoff_row`), with no
        amount typed on it.
    """
    return (
        is_paid_each_payday(transfer.template)
        and transfer_amount_rule(transfer) is AmountRule.CARD_PAYMENT
        and not is_payoff_row(transfer)
    )


def set_back_refusal(transfer: Transfer) -> str | None:
    """Return why cancelled *transfer* may not be planned again, or ``None``.

    Args:
        transfer: The transfer, before any write.

    Returns:
        The sentence, for a cancelled old payment.  ``None`` for any other transfer, a
        paid old one among them, whose undo is what takes a payment that never
        happened off the books (:func:`what_an_undo_leaves`).
    """
    if not is_cancelled(transfer) or not is_an_old_payment(transfer):
        return None
    return (
        f"{_FROM_BEFORE}, so it can't be set back to unpaid. {_who_asks_now(transfer)}"
    )


def what_an_undo_leaves(transfer: Transfer) -> str | None:
    """Return what undoing paid *transfer* leaves it, or ``None`` for unpaid.

    Args:
        transfer: The paid transfer.

    Returns:
        The sentences its undo's question ends on, for an old payment, which the undo
        leaves cancelled; ``None`` for any other, which waits to be paid again.
    """
    if not is_an_old_payment(transfer):
        return None
    return f"{_FROM_BEFORE}, so it will be cancelled. {_who_asks_now(transfer)}"


#: How each sentence opens: why this one is not the card's to ask with any more.
_FROM_BEFORE = "This payment is from before the card was paid each payday"


def _who_asks_now(transfer: Transfer) -> str:
    """Return the sentence naming the payment that asks for what *transfer*'s card owes.

    Args:
        transfer: The old payment.

    Returns:
        The first unpaid payoff row nobody typed an amount on; "The card's next
        payment" where every saved one is paid, typed or gone.
    """
    asking = next(
        (row for row in payoff_rows_beside(transfer) if asks_for_what_is_owed(row)), None,
    )
    named = (
        "card's next" if asking is None
        else f"{asking.due_date:%b} {asking.due_date.day}"
    )
    return f"The {named} payment asks for what the card owes now."


__all__ = ["is_an_old_payment", "set_back_refusal", "what_an_undo_leaves"]
