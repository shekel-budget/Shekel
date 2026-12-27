"""
Shekel Budget App -- Transfer Service: WHAT A CARD'S BALANCES STILL HAVE TO ASK ABOUT

A card's balances typed lower than its records say a payment may have been sent that nobody
marked Paid (:func:`app.services.balance_at.unexplained_drop`, step#7183).  This says how much
of that he has not been asked about yet, for every place that asks about a payment the card
works out: the balance's own save and the card's page (:mod:`._typed_balance`), which ask
about each in turn, and every way of marking one Paid (:mod:`._balance_question`), which asks
about the payment he means (:func:`drop_asked_of`).

**Two answers close it.**  A Yes puts a payment in the balance, which then explains it.  A No
says only that this payment is not in it (:attr:`~app.models.transfer.Transfer.after_balance_id`),
so another payment planned is asked about; with none left, something else brought the card
down, and that is kept with the balance
(:class:`~app.models.unexplained_drop_answer.UnexplainedDropAnswer`).  Nothing up to that
balance is asked about again, whatever becomes of the payments he was asked about.

**It is read back once each answer is stored** (:func:`close_if_answered`), so the row says
what the page would find, in whatever order and from whatever page the answers came: $600.00
unexplained, a $50.00 payment said to be in the balance and the $600.00 one not, leaves
$550.00 that no payment explains, whichever he said first.

**A No about a payment with an amount of its own closes nothing**: it is asked about at
every balance (**ruling#7165**), and so may be said before the ticks that show the drop.

Flask-isolated; it writes that one row and never commits.
"""

from dataclasses import dataclass
from decimal import Decimal

from app.extensions import db
from app.models.account import Account
from app.models.transfer import Transfer
from app.models.unexplained_drop_answer import UnexplainedDropAnswer
from app.services.balance_at import (
    BalanceContext,
    UnexplainedDrop,
    unexplained_drop,
)
from app.services.cash_ledger import CashAnchorFact, cash_anchor_facts
from app.services.transfer_legs import planned_transfer_legs
from app.services.transfer_service._already_counted import (
    PaymentCounted,
    already_counted,
)
from app.services.transfer_service._could_hold import (
    has_an_amount_of_its_own,
    unanswered_payments,
)
from app.utils.money import ZERO


@dataclass(frozen=True)
class DropAsked:
    """What a card's balances are lower by, as asked of one payment the card works out.

    Attributes:
        lower_by: How much lower they are than the records explain.
        carried: As :attr:`~app.services.balance_at.UnexplainedDrop.carried`.
        set_to_pay: What the payment asked before those balances, a guide to how much of it
            was this one.  ``$0.00`` where the records leave it nothing to pay.
        counted: The payments already marked Paid that those balances hold
            (:mod:`._already_counted`): the rest of one can be what they are lower by.
    """

    lower_by: Decimal
    carried: bool
    set_to_pay: Decimal
    counted: "tuple[PaymentCounted, ...]"

    @property
    def sent(self) -> Decimal:
        """Return how much a Yes is filled in with: the smaller figure that is not ``$0.00``."""
        if self.set_to_pay <= ZERO:
            return self.lower_by
        return min(self.lower_by, self.set_to_pay)


def open_drop(
    card: Account, ctx: BalanceContext, *, asking_again: int | None = None,
) -> UnexplainedDrop | None:
    """Return what *card*'s balances leave unexplained that he has not answered for.

    Args:
        card: The card.
        ctx: The read pass.
        asking_again: A balance whose own answer is left out, for the page of a payment he
            answered No about, which shows what he was asked; ``None`` for no balance.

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
        (anchor_id for anchor_id, in answered if anchor_id != asking_again),
        key=order.__getitem__, default=None,
    ))


def drop_asked_of(
    transfer: Transfer, last: CashAnchorFact, ctx: BalanceContext,
) -> DropAsked | None:
    """Return what the card's balances are lower by, where *transfer* could be why.

    Each payment that could be is asked about itself, whichever he marks Paid: $500.00
    planned for Jan 16 and $800.00 for Jan 30, both sent and $0.00 typed, is $1,300.00
    unexplained, of which Paid on Jan 30's asks about $800.00.  That one recorded, it pays
    the oldest purchases first, so Jan 16's was set to pay nothing; it still asks, about the
    $500.00 left.

    Args:
        transfer: An unpaid payment into the card, planned where *last* could hold it.
        last: The card's last typed balance.
        ctx: The read pass.

    Returns:
        The :class:`DropAsked`.  ``None`` where the payment has an amount of its own, and
        where nothing is unexplained or he has answered for it.
    """
    if has_an_amount_of_its_own(transfer):
        return None
    card = transfer.to_account
    said_no = transfer.after_balance_id == last.anchor_id
    drop = open_drop(card, ctx, asking_again=last.anchor_id if said_no else None)
    if drop is None:
        return None
    return DropAsked(
        lower_by=drop.by, carried=drop.carried,
        set_to_pay=drop.asked_before.get(transfer.id, ZERO),
        counted=already_counted(card, ctx.scenario_id, drop.balances),
    )


def close_if_answered(card: Account, *, said_no: bool) -> None:
    """Record that no payment planned explains the rest, once he has said so of each.

    Read once an answer about *card*'s last balance is stored, in a pass of its own.  He has
    said so where he answered No about a payment the card works out and none is left to ask
    about; until then the rest is still asked about.

    Args:
        card: The card.
        said_no: Whether the answer just stored is such a No.  One given before counts
            while its payment is unpaid.
    """
    ctx = BalanceContext.build(card.user_id)
    drop = open_drop(card, ctx)
    if drop is None:
        return
    last = cash_anchor_facts(card.id)[-1]
    if any(
        has_an_amount_of_its_own(leg.transfer)
        or drop.asked_before.get(leg.transfer.id, ZERO) > ZERO
        for leg in unanswered_payments(card, [last], ctx)
    ):
        return
    if said_no or any(
        leg.is_income and leg.transfer.after_balance_id == last.anchor_id
        and not has_an_amount_of_its_own(leg.transfer)
        for leg in planned_transfer_legs(card.id, ctx.scenario_id, options=())
    ):
        db.session.add(UnexplainedDropAnswer(
            account_id=card.id, anchor_id=last.anchor_id,
        ))


def a_payment_was_in(balance_id: int) -> None:
    """Take back that no payment explains a balance, since he says one was in it.

    What that payment does not explain is asked about again (:func:`close_if_answered`).

    Args:
        balance_id: The balance.
    """
    db.session.query(UnexplainedDropAnswer).filter_by(anchor_id=balance_id).delete()
