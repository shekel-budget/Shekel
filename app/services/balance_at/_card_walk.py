"""Balance-at-T seam -- a card's payments and closes, priced in one walk by date.

step#1247's Decisions.  A worked-out payment asks for what the card owes, the interest
of every close before it in it; the interest of a close rests on the payments made by
it.  So neither can be priced first: :func:`walk_card` takes the two in date order, the
payments first on a day they share, and each reads what is priced before it.

$800.00 bought Jan 3 at 29%, closing the 5th and due the 27th, $500.00 paid Jan 20 and
the statement balance paid from Feb 27: Feb 5 charges $7.48, Feb 27 asks $307.48, Mar 5
charges $5.20 and Mar 27 asks it.

**One pass is enough.**  A price reads only days before its own, where every close is
already priced, or a balance typed since, which holds whatever was charged by its day.
And asked about a statement, a balance typed since is measured with no later close's
interest in the books (:meth:`~._card_owed._CardOwed.moved`), so a payment dated Jan 27
that reads a balance typed Feb 10 rests on nothing the walk has not reached.

**A close that cannot be worked out adds nothing**: its answer says why
(:data:`~._card_interest.InterestAnswer`), and it is never read as ``0.00``.

The walk runs from the first close after the card's books opened, since the opening
balance holds whatever was charged by its day, to the end of the last saved paycheck.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.  Seam-PRIVATE.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from app.services.card_statement import CycleWindow, statement_sequence
from app.utils.money import ZERO

from ._card_credits import _Credit
from ._card_interest import CardInterest, InterestAnswer
from ._card_owed import InterestCharge
from ._card_payment_rule import _PricedPayment
from ._card_pricing import _CardPricing

_ONE_DAY = timedelta(days=1)


@dataclass(frozen=True)
class WalkedCard:
    """A card's worked-out payments and closes, priced.

    Attributes:
        pricing: The card's books, with every close's interest.
        rows: The plan's worked-out payments, priced, in date order.
        interest: What each close charges, by its closing day.
    """

    pricing: _CardPricing
    rows: "tuple[_PricedPayment, ...]"
    interest: "dict[date, InterestAnswer]"


def walk_card(pricing: _CardPricing, as_of: date) -> WalkedCard:
    """Price a card's worked-out payments and closes in date order (the module docstring).

    Args:
        pricing: The account's books, no interest in them.
        as_of: The read pass's day.

    Returns:
        The :class:`WalkedCard`.  An account that is no card, and a card with no terms,
        has no close, and its rows alone are priced.

    Raises:
        AmountUnresolvable: A payment whose amount reads a statement, on a card with no
            terms.
    """
    cycles = _cycles_of(pricing)
    charging = CardInterest(pricing, as_of) if cycles else None
    rows: "list[_PricedPayment]" = []
    interest: "dict[date, InterestAnswer]" = {}
    for cycle in cycles:
        dated_by = pricing.rows_dated_by(cycle.closes)
        rows.extend(pricing.rows_priced(dated_by[len(rows):], _credits(rows)))
        answer = charging.at(cycle, pricing, _credits(rows))
        interest[cycle.closes] = answer
        if isinstance(answer, Decimal) and answer > ZERO:
            pricing = pricing.charged(
                InterestCharge.closing(pricing.owed.walk, cycle.closes, answer),
            )
    rows.extend(
        pricing.rows_priced(pricing.ordered_rows[len(rows):], _credits(rows)),
    )
    return WalkedCard(pricing=pricing, rows=tuple(rows), interest=interest)


def _credits(rows: "list[_PricedPayment]") -> "list[_Credit]":
    """Return the money into the card each of *rows* makes."""
    return [row.credit for row in rows]


def _cycles_of(pricing: _CardPricing) -> "list[CycleWindow]":
    """Return the cycles whose close is priced (the module docstring), earliest first.

    Args:
        pricing: The account's books.

    Returns:
        The cycles; empty for an account that is no card, for a card with no terms, and
        for an owner with no saved paycheck.
    """
    if pricing.plan.card is None:
        return []
    versions = pricing.terms.loaded
    horizon = pricing.calendar.horizon()
    if not versions or horizon is None:
        return []
    return statement_sequence(
        versions, pricing.owed.walk.opening.opened_on + _ONE_DAY, horizon,
    )


__all__ = ["WalkedCard", "walk_card"]
