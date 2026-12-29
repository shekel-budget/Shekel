"""
Shekel Budget App -- a card's payment left from a schedule it had before

A card's payment switched between each statement's due date and each payday
(:func:`app.services.card_payoff.switch_payment`) leaves rows its old repeat wrote.
**Every one with no amount typed on it asks for whatever the card owes**, so beside the
new repeat's own it is a second payment for the same money (step#4601, finding#4927).
Switched to paydays, $800 on the card, one row dated Jan 16 and one Jan 27, and $50 bought
between them leaves checking a paycheck early (task#4807; **ruling#4909**: one payoff row
a paycheck).  Switched to due dates, a payday's left behind pays ahead of the due date the
same way.

So a switch leaves none unpaid, and no page plans one again, by three acts that each ask
:func:`is_an_old_payment`:

* the switch removes each unpaid one, or cancels it where it holds a note
  (:mod:`app.services.card_payoff`);
* undoing a paid one takes its money off both accounts and leaves it CANCELLED, its
  question saying so first (:func:`what_an_undo_leaves`).  The undo is not refused,
  because it is the only way to take back a payment that never happened;
* a cancelled one is refused when set back to unpaid (:func:`set_back_refusal`).

**A switch back ends that**: a cancelled one the new repeat has the date of is its own row
again, and the switch plans it.

One with an amount typed on it is money of its own, and none of this is said of it.  Nor
of one its owner had deleted, which is no plan; archiving the card and bringing it back
restores the owner's own deletions, one moved by hand among them (finding#1567).

Reads the payment's rows and writes nothing.  Flask-isolated.
"""

from app.models.transfer import Transfer
from app.services.balance_at import BalanceContext
from app.services.card_payment_rows import payments_beside
from app.services.cash_ledger import (
    AmountRule,
    is_card_payment_definition,
    transfer_amount_rule,
)
from app.services.payoff_row import asks_for_what_is_owed
from app.services.recurrence import is_its_own_place
from app.utils.balance_predicates import is_cancelled


def is_an_old_payment(transfer: Transfer) -> bool:
    """Return whether *transfer* would be a second payment for what its card owes.

    Args:
        transfer: The transfer, in any state, its definition loaded or loadable.

    Returns:
        ``True`` for a row of a card's repeating payment that its present repeat neither
        wrote nor took in
        (:func:`~app.services.recurrence.is_its_own_place`), with no amount typed on it.
    """
    template = transfer.template
    return (
        is_card_payment_definition(template)
        and template.recurs
        and transfer_amount_rule(transfer) is AmountRule.CARD_PAYMENT
        and not is_its_own_place(template.recurrence_rule, transfer.place_in_line)
    )


def set_back_refusal(transfer: Transfer) -> str | None:
    """Return why cancelled *transfer* may not be planned again, or ``None``.

    Args:
        transfer: The transfer, before any write.

    Returns:
        The sentence, for a cancelled old payment.  ``None`` for any other transfer, a
        paid old one among them, whose undo is what takes a payment that never
        happened off the books (:func:`what_an_undo_leaves`).

    The sentence is read off a pass of its own: a save asks this as well as a page, and a
    save's records are read as they stand when it asks (a Decision on step#5219).
    """
    if not is_cancelled(transfer) or not is_an_old_payment(transfer):
        return None
    return (
        f"{_FROM_EARLIER}, so it can't be set back to unpaid. "
        f"{_what_takes_its_place(transfer, BalanceContext.build(transfer.user_id))}"
    )


def what_an_undo_leaves(transfer: Transfer, ctx: BalanceContext) -> str | None:
    """Return what undoing paid *transfer* leaves it, or ``None`` for unpaid.

    Args:
        transfer: The paid transfer.
        ctx: The page's read pass.

    Returns:
        The sentences its undo's question ends on, for an old payment, which the undo
        leaves cancelled; ``None`` for any other, which waits to be paid again.
    """
    if not is_an_old_payment(transfer):
        return None
    return f"{_FROM_EARLIER}, so it will be cancelled. {_what_takes_its_place(transfer, ctx)}"


#: How each sentence opens: why this one is not the card's to ask with any more.
_FROM_EARLIER = "This payment is from an earlier payment schedule"


def _what_takes_its_place(transfer: Transfer, ctx: BalanceContext) -> str:
    """Return the sentence naming the payment that asks for what *transfer*'s card owes.

    Args:
        transfer: The old payment.
        ctx: A read pass of its owner's.

    Returns:
        The first unpaid one of the present schedule nobody typed an amount on; "The
        card's next payment" where every saved one is paid, typed or gone.
    """
    asking = next(
        (row for row in payments_beside(transfer, ctx) if asks_for_what_is_owed(row)), None,
    )
    named = (
        "card's next" if asking is None
        else f"{asking.due_date:%b} {asking.due_date.day}"
    )
    return f"The {named} payment takes its place."


__all__ = ["is_an_old_payment", "set_back_refusal", "what_an_undo_leaves"]
