"""Balance-at-T seam -- the card payments its automatic redemptions lower, by how much and why.

task#5809, ruling#5805.  A redemption the card makes by itself is no row
(ruling#5802): what the card owes holds it, so the payment after it asks for less
with nothing on the grid to say so.  This names each such payment: how much less
it asks, and the redemptions that lower it.

**By how much is the card's own payments priced twice.**  Once as they are, and
once over the same books holding no automatic redemption, the card's balance still
the one typed at each true-up (:func:`~._cash_fold._payments_unredeemed`), by the
one rule, compared row by row.  So the figure is exact in every amount: $25.00
off a payment of everything owed, and $0.50 off a 2% minimum of a statement $25.00
lower.  A payment the redemptions leave as it was is not named, and nor is one
they raise.  They raise one where a payment each payday counts a redemption later
in its paycheck and a row dated past an earlier paycheck
(:func:`~._card_payment_rule._payment_of`) is dated between the two: that row
counts none, and pays what the first left.

**Which redemptions lower it is what its price counted, less what the payments
before it have come down by** (:mod:`._payments_moved`, the loop interest's marker
reads too).  The rule says the last day such a credit could carry and lower the price
it asked (:attr:`~._card_payment_rule._Answer.credits_through`), so no day is worked out
here.  Each redemption comes off the payments once, the oldest first, and is named
until they have come down by all of it.  $25.00 redeemed Jan 15 comes off Jan 16's
payment of everything owed, so Jan 30's does not name it, though its price
counted it; and where Jan 16's asked nothing, the card being in credit, Jan 30's is
the one that comes down, and names it.  $25.00 on Jan 10 and on Jan 12, with
$20.00 owed: Jan 16 asks $20.00 less and names both, and Jan 30, with $100.00
owed, $30.00 less, the $5.00 left of the first and the second.  A minimum comes
down by cents at a time, so its payments name one redemption for many months.

**A true-up settles both** (task#6167).  The balance typed off the card's site is
net of every redemption the card had made by its day, whoever recorded it, so a
payment priced from that balance is lowered by none of them: only a redemption
after the last true-up its price read
(:attr:`~._card_payment_rule._PricedPayment.restated_on`) is named, and only what
payments landing after it have come down by is counted against those.  $25.00
redeemed Feb 4 and $1,225.00 typed Feb 10: a payment of everything owed asks
$1,225.00 whether or not the card redeems by itself, and says nothing.  A payment
of the statement that closed Feb 5 asks that statement's $1,225.00 and not
$1,250.00: its price read the balance of Feb 5, before the true-up, so it names the
redemption, whatever was typed since.  What a true-up says went with nothing
recorded comes off it in both pricings alike (:func:`~._cash_fold._payments_unredeemed`):
$925.00 typed asks $925.00, and still $25.00 less for the redemption.

A payment that comes down with no such redemption counted is not named: what
lowers it is a payment before it that was raised, and no redemption of its own.

The dependency runs one way: :mod:`._cash_fold` holds the answer once per pass
(:attr:`~._cash_fold.AssembledCashFold.lowered_payments`) and imports this.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.  Seam-PRIVATE: the seam's face re-exports the value, and
the door that reads it is :mod:`._card_rewards_door`.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.services.unpaid_item import ItemKey

from ._card_payment import CardPayments
from ._card_rewards import AutomaticRedemption
from ._payments_moved import named_on_each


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
    payments: CardPayments, unredeemed: CardPayments,
) -> "dict[ItemKey, LoweredPayment]":
    """Return the card's planned payments its automatic redemptions lower, by which item each is.

    ``less = price with no automatic redemption - price``, row by row (the module
    docstring).

    Args:
        payments: The card's worked-out payments, at least one automatic
            redemption in its books (the fold asks for no other card).
        unredeemed: The same payments over the books holding none
            (:func:`~._cash_fold._payments_unredeemed`).

    Returns:
        One :class:`LoweredPayment` per payment lowered; ``{}`` for none.
    """
    return {
        row.credit.item_key: LoweredPayment(
            dated_on=row.credit.dated_on, less=less, redemptions=redemptions,
        )
        for row, less, redemptions in named_on_each(
            payments.priced_rows,
            [
                without.credit.amount - row.credit.amount
                for row, without in zip(
                    payments.priced_rows, unredeemed.priced_rows, strict=True,
                )
            ],
            lambda row: [
                each for each in payments.redemptions
                if row.restated_on < each.on <= row.credits_through
            ],
        )
    }


__all__ = ["LoweredPayment", "payments_lowered_by"]
