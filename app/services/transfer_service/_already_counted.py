"""
Shekel Budget App -- Transfer Service: THE PAYMENTS A CARD'S BALANCES ALREADY COUNT

What a card's balances leave unexplained (:mod:`._open_drop`) can be the rest of a payment
already marked Paid for less than was sent (step#7183).  $600.00 is sent on Jan 27 and
$250.00 typed for Jan 28; with $400.00 of what was bought ticked, $350.00 is filled in and
answered Yes, and the $250.00 ticked later leaves $250.00 unexplained.  The question is then
about the NEXT payment the card works out, and a Yes would mark two payments Paid for money
that left as one.  So the question first names what is counted already.

Flask-isolated, and it writes nothing.
"""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.models.account import Account
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import coverage_for
from app.services.money_moved import payments_of_each, reached_by_transfer
from app.services.pay_calendar import DerivedPeriod
from app.services.transfer_legs import transfer_side_leg


@dataclass(frozen=True)
class PaymentCounted:
    """A payment into a card, marked Paid, that one of its balances is the first to hold.

    Attributes:
        amount: What it is recorded at.
        sent_on: The day it was sent, as far as the card's records say
            (:attr:`~app.services.money_moved.Side.in_balances_from`).
        paid_from_id: The account it left.
        paycheck: The paycheck it counts in on that account, whose cell on the grid shows it.
    """

    amount: Decimal
    sent_on: date
    paid_from_id: int
    paycheck: DerivedPeriod


def already_counted(
    card: Account, ctx: BalanceContext, balances: Collection[int],
) -> "tuple[PaymentCounted, ...]":
    """Return the payments into *card* that one of *balances* is the first to hold.

    However each came to be marked Paid: by his Yes, by a tick, or by its date alone, since
    one marked Paid for too little before the balance was typed is the same case.

    Args:
        card: The card.
        ctx: The read pass, of the card's owner.
        balances: The ids of the balances a drop stands on
            (:attr:`~app.services.balance_at.UnexplainedDrop.balances`).

    Returns:
        The payments, oldest first.
    """
    coverage = coverage_for(card.id)
    counted = [
        share for share in reached_by_transfer([card.id], ctx.scenario_id)
        if coverage.anchor_holding(share.side) in balances
    ]
    counted.sort(key=lambda share: (share.side.in_balances_from, share.side.id))
    left = payments_of_each(
        transfer_side_leg(share.plan.transfer, is_income=False) for share in counted
    )
    return tuple(
        PaymentCounted(
            amount=share.amount,
            sent_on=share.side.in_balances_from,
            paid_from_id=paid.side.account_id,
            paycheck=paid.counted_in(ctx.calendar()),
        )
        for share, (paid,) in zip(counted, left, strict=True)
    )
