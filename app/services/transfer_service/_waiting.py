"""
Shekel Budget App -- Transfer Service: THE PAYMENTS A CARD'S PAGE IS WAITING TO HEAR ABOUT

While a card's balances are lower than its records come to, the card's page asks whether a
payment planned was already sent (:func:`~._typed_balance.still_asked`, step#7183).  Until he
answers, the account that payment leaves reads too high by what was sent, and an import can
bring the question up with no window of its own.  :func:`may_be_sent_from` is what the grid
says of it under that account's balance (**ruling#7208**, 3B).

Flask-isolated, and it writes nothing.
"""

from dataclasses import dataclass
from decimal import Decimal

from app.models.account import Account
from app.services.account_projection import is_revolving
from app.services.balance_at import BalanceContext
from app.services.transfer_legs import planned_transfer_legs
from app.services.transfer_service._typed_balance import still_asked
from app.utils.money import ZERO


@dataclass(frozen=True)
class MayBeSent:
    """What one card's page asks about that would have left an account.

    Attributes:
        card_id: The card, whose page asks.
        card_name: Its name.
        amount: How much may have been sent: what the card's balances are lower by, and no
            more than its payments from the account can be of it.
    """

    card_id: int
    card_name: str
    amount: Decimal


def may_be_sent_from(account: Account, ctx: BalanceContext) -> "tuple[MayBeSent, ...]":
    """Return what may already have left *account* for each card whose page is asking.

    $600.00 unexplained on a card whose next payment from checking was set to pay $850.00 is
    $600.00 that may be sent.  With $650.00 unexplained and a payment of $600.00, it is
    $600.00 too: that is what a Yes there is filled in with, and the page goes on to say the
    $50.00 has no payment recorded.

    Args:
        account: The account.
        ctx: The read pass.

    Returns:
        One for each card, by name.  Empty where no card asks, and where the payments a card
        asks about leave another account.
    """
    leaving = [
        leg.transfer
        for leg in planned_transfer_legs(account.id, ctx.scenario_id, options=())
        if not leg.is_income
    ]
    ids = {transfer.id for transfer in leaving}
    cards = {
        transfer.to_account_id: transfer.to_account
        for transfer in leaving if is_revolving(transfer.to_account)
    }
    waiting = []
    for card in sorted(cards.values(), key=lambda card: (card.name, card.id)):
        asked = still_asked(card, ctx)
        if asked is None:
            continue
        planned = sum(
            (
                payment.amount if payment.yes.sent is None else payment.yes.sent
                for payment in asked.in_turn if payment.transfer_id in ids
            ),
            ZERO,
        )
        if planned > ZERO:
            waiting.append(MayBeSent(card.id, card.name, min(asked.lower_by, planned)))
    return tuple(waiting)
