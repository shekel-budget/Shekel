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
(:data:`~._card_interest.InterestAnswer`), and it is never read as ``0.00``.  Nor does one
whose charge the card's records hold, a movement its running total has already
(:class:`~._card_interest.InterestRecorded`).

The walk runs from the first close after the card's books opened, since the opening
balance holds whatever was charged by its day, to the end of the last saved paycheck
(:func:`walk_card`).  **Past it the same loop goes on** (:func:`walk_on`), as far as a
reader asks, over the card with the estimate's payments and purchases on it
(:mod:`._card_estimate`), so a plan one paycheck longer reads the figures this one
estimates.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.  Seam-PRIVATE.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from app.services.card_statement import CycleWindow, statement_sequence
from app.utils.money import ZERO

from ._card_credits import _Credit
from ._card_interest import InterestAnswer, charge_at
from ._card_owed import InterestCharge
from ._card_payment_rule import _Payment, _PricedPayment
from ._card_pricing import _CardPricing

_ONE_DAY = timedelta(days=1)


@dataclass(frozen=True)
class WalkedCard:
    """A card's worked-out payments and closes, priced.

    Attributes:
        pricing: The card's books, with every close's interest.
        rows: Its worked-out payments, priced, in date order: the plan's, then the
            estimate's.
        interest: What each close charges, by its closing day.
    """

    pricing: _CardPricing
    rows: "tuple[_PricedPayment, ...]"
    interest: "dict[date, InterestAnswer]"


def walk_card(pricing: _CardPricing, as_of: date) -> WalkedCard:
    """Price the plan's worked-out payments and the closes among them (the module docstring).

    Args:
        pricing: The account's books and plan, no interest in them.
        as_of: The read pass's day.

    Returns:
        The :class:`WalkedCard`, through the last saved paycheck's end.  An owner with
        no saved paycheck has no close priced.

    Raises:
        AmountUnresolvable: See :func:`walk_on`.
    """
    start = WalkedCard(pricing=pricing, rows=(), interest={})
    return walk_on(start, pricing.calendar.horizon(), as_of)


def walk_on(walked: WalkedCard, through: "date | None", as_of: date) -> WalkedCard:
    """Go on from *walked*: its payments not priced yet, and its closes by *through*.

    Args:
        walked: The card as far as it is priced.
        through: The last day a close is priced on, by which its books hold every
            payment and purchase dated by it; ``None`` to price no close.
        as_of: The read pass's day.

    Returns:
        The :class:`WalkedCard`.  An account that is no card, and a card with no terms,
        has no close, and its payments alone are priced.

    Raises:
        AmountUnresolvable: A payment whose amount reads a statement, on a card with no
            terms.
    """
    pricing, rows = walked.pricing, walked.rows
    interest = dict(walked.interest)
    for cycle in _cycles_after(walked, through):
        rows = _priced_to(pricing, rows, pricing.payments_dated_by(cycle.closes))
        answer = charge_at(cycle, pricing, _credits(rows), as_of)
        interest[cycle.closes] = answer
        if isinstance(answer, Decimal) and answer > ZERO:
            pricing = pricing.charged(
                InterestCharge.closing(pricing.owed.walk, cycle.closes, answer),
            )
    return WalkedCard(
        pricing=pricing,
        rows=_priced_to(pricing, rows, pricing.payments),
        interest=interest,
    )


def _priced_to(
    pricing: _CardPricing,
    rows: "tuple[_PricedPayment, ...]",
    payments: "Sequence[_Payment]",
) -> "tuple[_PricedPayment, ...]":
    """Return *payments* priced, *rows* the ones of them that already are.

    Args:
        pricing: The card as it stands.
        rows: The first of *payments*, priced.
        payments: The card's payments from its first on, in the order they are priced.

    Returns:
        *rows*, then the rest of *payments* priced beside them.
    """
    return (*rows, *pricing.in_date_order(payments[len(rows):], _credits(rows)))


def _credits(rows: "Sequence[_PricedPayment]") -> "list[_Credit]":
    """Return the money into the card each of *rows* makes."""
    return [row.credit for row in rows]


def _cycles_after(
    walked: WalkedCard, through: "date | None",
) -> "list[CycleWindow]":
    """Return the cycles still to price that close by *through*, earliest first.

    Args:
        walked: The card as far as it is priced.
        through: The last day one can close on; ``None`` for none.

    Returns:
        The cycles closing after the last one priced, or, with none priced yet, after
        the day the books opened; empty for an account that is no card and for a card
        with no terms.
    """
    pricing = walked.pricing
    if through is None or pricing.plan.card_opened_on is None or not pricing.terms.loaded:
        return []
    priced_to = max(walked.interest, default=pricing.owed.walk.opening.opened_on)
    return statement_sequence(pricing.terms.versions, priced_to + _ONE_DAY, through)


__all__ = ["WalkedCard", "walk_card", "walk_on"]
