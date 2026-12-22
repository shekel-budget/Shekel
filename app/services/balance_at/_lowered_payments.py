"""Balance-at-T seam -- the card payments its automatic redemptions lower, by how much and why.

task#5809, ruling#5805.  A redemption the card makes by itself is no row
(ruling#5802): what the card owes holds it, so the payment after it asks for less
with nothing on the grid to say so.  This names each such payment: how much less
it asks, and the redemptions that lower it.

**By how much is the card's own payments priced twice.**  Once as they are, and
once as if the card redeemed nothing by itself
(:attr:`~._card_payment.CardPayments.redeemed` empty), by the one rule, compared
row by row.  So the figure is exact in every amount: $25.00 off a payment of
everything owed, and $0.50 off a 2% minimum of a statement $25.00 lower.  A payment
the redemptions leave as it was is not named, and nor is one they raise.  They
raise one where a payment each payday counts a redemption later in its paycheck and
a row kept past an earlier paycheck
(:func:`~._card_payment_rule._payment_of`) is dated between the two: that row
counts none, and pays what the first left.

**Which redemptions lower it is what its price counted, less what the payments
before it have come down by.**  The rule says the last day such a credit could
carry and lower the price it asked
(:attr:`~._card_payment_rule._Answer.credits_through`), so no day is worked out
here.  Each redemption comes off the payments once, the oldest first, and is named
until they have come down by all of it.  $25.00 redeemed Jan 15 comes off Jan 16's
payment of everything owed, so Jan 30's does not name it, though its price
counted it; and where Jan 16's asked nothing, the card being in credit, Jan 30's is
the one that comes down, and names it.  $25.00 on Jan 10 and on Jan 12, with
$20.00 owed: Jan 16 asks $20.00 less and names both, and Jan 30, with $100.00
owed, $30.00 less, the $5.00 left of the first and the second.  A minimum comes
down by cents at a time, so its payments name one redemption for many months.

A payment that comes down with no such redemption counted is not named: what
lowers it is a payment before it that was raised, and no redemption of its own.

The dependency runs one way: :mod:`._cash_fold` holds the answer once per pass
(:attr:`~._cash_fold.AssembledCashFold.lowered_payments`) and imports this.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.  Seam-PRIVATE: the seam's face re-exports the value, and
the door that reads it is :mod:`._card_rewards_door`.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from app.utils.money import ZERO

from ._card_payment import CardPayments
from ._card_rewards import AutomaticRedemption


@dataclass(frozen=True)
class LoweredPayment:
    """A card payment that asks for less because the card redeems cash back by itself.

    Attributes:
        dated_on: The payment's day.
        less: How much less it asks than it would with no automatic
            redemption, above zero.
        redemptions: The automatic redemptions that lower it, at least one,
            in date order.
    """

    dated_on: date
    less: Decimal
    redemptions: "tuple[AutomaticRedemption, ...]"


def payments_lowered_by(
    redemptions: "Sequence[AutomaticRedemption]", payments: CardPayments,
) -> "dict[int, LoweredPayment]":
    """Return the card's planned payments *redemptions* lower, by transfer id.

    ``less = price with no automatic redemption - price``, row by row (the module
    docstring).  A card holding none in its plan, and a card redeemed by hand, are
    priced no second time.

    Args:
        redemptions: The card's automatic redemptions in the plan, in date
            order: the ones *payments* reads as its credits.
        payments: The card's worked-out payments.

    Returns:
        One :class:`LoweredPayment` per payment lowered; ``{}`` for none.
    """
    if not redemptions:
        return {}
    lowered: "dict[int, LoweredPayment]" = {}
    come_down = ZERO
    for row, unredeemed in zip(
        payments.priced_rows, replace(payments, redeemed=()).priced_rows,
        strict=True,
    ):
        less = unredeemed.credit.amount - row.credit.amount
        named = _still_to_come_off(redemptions, row.credits_through, come_down)
        if less > ZERO and named:
            lowered[row.credit.transfer_id] = LoweredPayment(
                dated_on=row.credit.dated_on, less=less, redemptions=named,
            )
        come_down += less
    return lowered


def _still_to_come_off(
    redemptions: "Sequence[AutomaticRedemption]", through: date, come_down: Decimal,
) -> "tuple[AutomaticRedemption, ...]":
    """Return the redemptions through *through* the payments have not come down by all of.

    Args:
        redemptions: The card's automatic redemptions, in date order.
        through: The last day one can be made and lower the payment asked about.
        come_down: What the payments before it have come down by together.  A
            payment the redemptions raise gives back what it is raised by.

    Returns:
        The redemptions, in date order, the oldest coming off first.
    """
    named: "list[AutomaticRedemption]" = []
    redeemed = ZERO
    for each in redemptions:
        if each.on > through:
            break
        redeemed += each.amount
        if redeemed > come_down:
            named.append(each)
    return tuple(named)


__all__ = ["LoweredPayment", "payments_lowered_by"]
