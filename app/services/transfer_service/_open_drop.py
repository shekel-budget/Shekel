"""
Shekel Budget App -- Transfer Service: WHAT A CARD'S BALANCES STILL HAVE TO ASK ABOUT

A card's balances typed lower than its records say a payment may have been sent that nobody
marked Paid (:func:`app.services.balance_at.unexplained_drop`, step#7183).  This says how much
of that he has not been asked about yet, for every place that asks about a payment the card
works out: the balance's own save (:mod:`._typed_balance`) reads it, once its ticks are in.

**Two answers close it.**  A Yes puts a payment in the balance, which then explains it.  A No
says only that this payment is not in it (:attr:`~app.models.transfer.Transfer.after_balance_id`),
so another the card works out is asked about; with none left, something else brought the card
down, and that is kept with the balance
(:class:`~app.models.unexplained_drop_answer.UnexplainedDropAnswer`).  Nothing up to that
balance is asked about again, whatever becomes of the payments he was asked about.

**A No about a payment with an amount of its own closes nothing**: it is asked about at
every balance (**ruling#7165**), and so may be said before the ticks that show the drop.

Flask-isolated; it writes that one row and never commits.
"""

from app.extensions import db
from app.models.account import Account
from app.models.unexplained_drop_answer import UnexplainedDropAnswer
from app.services.balance_at import (
    BalanceContext,
    UnexplainedDrop,
    unexplained_drop,
)
from app.services.cash_ledger import CashAnchorFact, cash_anchor_facts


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
    answered = db.session.query(UnexplainedDropAnswer.anchor_id).filter(
        UnexplainedDropAnswer.account_id == card.id,
    )
    return unexplained_drop(card, ctx, max(
        (anchor_id for anchor_id, in answered), key=order.__getitem__, default=None,
    ))


def no_payment_explains(card: Account, balance: CashAnchorFact) -> None:
    """Record that no planned payment explains what *card* is lower by up to *balance*.

    Args:
        card: The card.
        balance: Its last balance, about which he has just said No with no other payment
            left to ask about.  Said twice, it is kept once.
    """
    if _answer_about(balance.anchor_id) is None:
        db.session.add(UnexplainedDropAnswer(
            account_id=card.id, anchor_id=balance.anchor_id,
        ))


def a_payment_was_in(balance_id: int) -> None:
    """Take back that no payment explains a balance, since he says one was in it.

    What that payment does not explain is asked about again.

    Args:
        balance_id: The balance.
    """
    answer = _answer_about(balance_id)
    if answer is not None:
        db.session.delete(answer)


def _answer_about(balance_id: int) -> UnexplainedDropAnswer | None:
    """Return the answer kept with a balance, or ``None``."""
    return db.session.query(UnexplainedDropAnswer).filter_by(
        anchor_id=balance_id,
    ).one_or_none()
