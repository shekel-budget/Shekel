"""Balance-at-T seam -- which of several amounts account for how far a payment has moved.

One loop, two readers: the automatic redemptions that lower a card's payments
(:mod:`._lowered_payments`, task#5809) and the interest that raises them
(:mod:`._raised_payments`, task#6726).  Each prices the card's payments a second time
without its amounts, compares them row by row, and asks here which amounts each
payment's difference is made of.

**Each amount moves the payments once, the oldest first**, and is named until they have
moved by all of it together.  $25.00 redeemed Jan 15 comes off Jan 16's payment of
everything owed, so Jan 30's does not name it, though its price counted it.

**A balance typed for the card settles both.**  A payment priced from it holds whatever
the figure typed held, so only what payments landing after it have moved by counts
against the amounts after it.

A module of its own since task#6726, its code moved from :mod:`._lowered_payments`.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.  Seam-PRIVATE.
"""

from collections.abc import Callable, Iterator, Sequence
from datetime import date
from decimal import Decimal
from typing import Protocol

from app.utils.money import ZERO

from ._card_payment_rule import _PricedPayment


class _HasAmount(Protocol):
    """An amount that moves a card's payments: a redemption or an interest charge."""

    @property
    def amount(self) -> Decimal:
        """How much of what the card owes it is, above zero."""


def named_on_each[Amount: _HasAmount](
    rows: "Sequence[_PricedPayment]",
    moved_by: "Sequence[Decimal]",
    counted_in: "Callable[[_PricedPayment], Sequence[Amount]]",
) -> "Iterator[tuple[_PricedPayment, Decimal, tuple[Amount, ...]]]":
    """Yield each payment moved, how far, and the amounts that account for it.

    Args:
        rows: The card's worked-out payments, priced, in date order.
        moved_by: How far each is moved, in *rows*' order: above zero in the direction
            asked about, below it for one moved the other way, which gives back what it
            is moved by.
        counted_in: The amounts one payment's price counted and no balance typed before
            it holds, in date order.

    Yields:
        ``(payment, how far, the amounts)``, at least one amount in each.  A payment
        that moved with no such amount counted is not yielded: what moved it is a
        payment before it.
    """
    before: "list[tuple[date, Decimal]]" = []
    for row, moved in zip(rows, moved_by, strict=True):
        named = _not_used_up(counted_in(row), sum(
            (by for lands_on, by in before if lands_on > row.restated_on), ZERO,
        ))
        if moved > ZERO and named:
            yield row, moved, named
        before.append((row.credit.held_from, moved))


def _not_used_up[Amount: _HasAmount](
    amounts: "Sequence[Amount]", moved: Decimal,
) -> "tuple[Amount, ...]":
    """Return those of *amounts*, oldest first, the payments have not moved by all of.

    Args:
        amounts: The amounts, in date order.
        moved: How far the payments before have moved by together.

    Returns:
        The amounts, in date order.
    """
    named: "list[Amount]" = []
    together = ZERO
    for each in amounts:
        together += each.amount
        if together > moved:
            named.append(each)
    return tuple(named)


__all__ = ["named_on_each"]
