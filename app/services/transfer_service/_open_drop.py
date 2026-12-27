"""
Shekel Budget App -- Transfer Service: WHAT A CARD'S BALANCES STILL HAVE TO ASK ABOUT

A card's balances typed lower than its records say a payment may have been sent that nobody
marked Paid (:func:`app.services.balance_at.unexplained_drop`, step#7183).  This says how much
of that he has not been asked about yet, for every place that asks about a payment the card
works out: the balance's own save (:mod:`._typed_balance`) reads it, once its ticks are in.

**A No answers for the drop.**  Said of a payment the card works out, it names the balance
(:attr:`~app.models.transfer.Transfer.after_balance_id`), and nothing up to that balance is
asked about again: a refund brought it down.  It still counts once that payment is paid, or
cancelled, or deleted, since it is about the balance and not about the payment.

**A No about a payment with an amount of its own answers for nothing**: it is asked about at
every balance (**ruling#7165**), and so may be said before the ticks that show the drop.

Flask-isolated, and it writes nothing.
"""

from app.extensions import db
from app.models.account import Account
from app.models.transfer import Transfer
from app.services.balance_at import (
    BalanceContext,
    UnexplainedDrop,
    unexplained_drop,
)
from app.services.cash_ledger import cash_anchor_facts
from app.services.transfer_service._could_hold import has_an_amount_of_its_own


def open_drop(card: Account, ctx: BalanceContext) -> UnexplainedDrop | None:
    """Return what *card*'s balances leave unexplained that he has not answered for.

    Args:
        card: The card.
        ctx: The read pass.

    Returns:
        The :class:`~app.services.balance_at.UnexplainedDrop`, or ``None`` with none.
    """
    order = {
        fact.anchor_id: position
        for position, fact in enumerate(cash_anchor_facts(card.id))
    }
    said_no = db.session.query(Transfer).filter(
        Transfer.user_id == card.user_id,
        Transfer.to_account_id == card.id,
        Transfer.scenario_id == ctx.scenario_id,
        Transfer.after_balance_id.isnot(None),
    )
    answered = max(
        (
            transfer.after_balance_id for transfer in said_no
            if not has_an_amount_of_its_own(transfer)
        ),
        key=order.__getitem__, default=None,
    )
    return unexplained_drop(card, ctx, answered)
