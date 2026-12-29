"""Balance-at-T seam -- the card payments its interest raises, by how much and why.

task#6726, ruling#6717 and ruling#6786.  Interest is owed from the close it is charged
at, so the payment after it asks for more; a payment says by how much and for which
closes.  The twin of :mod:`._lowered_payments`, which says it of the cash back a card
redeems by itself.

**By how much is the card's own payments priced twice**: as they are, and over the same
books with the interest left off what is owed
(:attr:`~._card_owed._CardOwed.without`), by the one rule, compared row by row.  So the
figure is exact in every amount: $19.94 on a payment of a statement that holds it, 2% of
it on a minimum, and nothing on a minimum held at its floor, which is not named.

**All the interest in the books counts, whoever's figure it is** (step#1247's Decision):
the bank's own takes the place of the one worked out, and the payment asks for it all
the same.

**Which charges raise it is what its price counted, less what the payments before it
have gone up by** (:mod:`._payments_moved`): $19.94 charged Feb 5 goes on Feb 27's
payment of that statement, so Mar 27's names Mar 5's alone, though both were owed at
its close.  A price counts what is owed on the day its balance is read
(:attr:`~._card_payment_rule._PricedPayment.balance_on`) and that no balance typed by
then holds: a payment worked out from a figure typed since asks it with the interest or
without.

**What a balance typed moved the card by is the real books' in both pricings**, as it is
for a redemption: money nobody recorded went whether or not interest was charged.
$819.94 owed and $700.00 typed: $119.94 of the statement went, so its payment asks
$700.00, and $680.06 without the $19.94.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.  Seam-PRIVATE: the seam's face re-exports the value, and the
door that reads it is :mod:`._card_cycle_doors`.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from itertools import groupby

from app.services.unpaid_item import ItemKey
from app.utils.money import ZERO

from ._card_owed import InterestOwed
from ._card_payment_rule import _PricedPayment
from ._card_pricing import _CardPricing
from ._payments_moved import named_on_each


@dataclass(frozen=True)
class CloseCharge:
    """The interest one close charged, as a payment that covers it names it.

    Attributes:
        on: The close.
        amount: What it charged: a bank may charge purchases and cash advances apart,
            and this is the two together.
    """

    on: date
    amount: Decimal


@dataclass(frozen=True)
class RaisedPayment:
    """A card payment that asks for more because the card charged interest.

    Attributes:
        dated_on: The payment's day.
        more: How much more it asks than it would with no interest, above zero.
        charges: The charges that raise it, at least one, in date order.
    """

    dated_on: date
    more: Decimal
    charges: "tuple[CloseCharge, ...]"


def payments_raised_by_interest(
    pricing: _CardPricing, priced_rows: "Sequence[_PricedPayment]",
) -> "dict[ItemKey, RaisedPayment]":
    """Return the card's planned payments its interest raises, by which item each is.

    ``more = price - price with no interest``, row by row (the module docstring).

    Args:
        pricing: The rule over the card's books, with the interest of every close in
            them.
        priced_rows: The plan's worked-out payments, priced by it.

    Returns:
        One :class:`RaisedPayment` per payment raised; ``{}`` for none, with no second
        pricing where the books hold no interest.
    """
    interest = pricing.owed.interest
    if not interest:
        return {}
    uncharged = replace(pricing, owed=replace(pricing.owed, without=interest))
    without = uncharged.in_date_order(pricing.payments, [])
    return {
        row.credit.item_key: RaisedPayment(
            dated_on=row.credit.dated_on, more=more, charges=_by_close(charges),
        )
        for row, more, charges in named_on_each(
            priced_rows,
            [
                row.credit.amount - other.credit.amount
                for row, other in zip(priced_rows, without, strict=True)
            ],
            lambda row: [
                charge for charge in interest if charge.on_top_at(row.balance_on)
            ],
        )
    }


def _by_close(charges: "Sequence[InterestOwed]") -> "tuple[CloseCharge, ...]":
    """Return *charges*, in order of their closes, with those of one close together."""
    return tuple(
        CloseCharge(on=closes, amount=sum((each.amount for each in together), ZERO))
        for closes, together in groupby(charges, key=lambda charge: charge.closes)
    )


__all__ = ["CloseCharge", "RaisedPayment", "payments_raised_by_interest"]
