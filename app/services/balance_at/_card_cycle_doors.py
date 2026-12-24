"""Balance-at-T seam -- the doors to what a card is charged in one billing cycle.

The purchases its balance takes in during a cycle (:func:`card_charges_in`,
step#1035) and the interest charged at its close (:func:`card_interest`, step#1246
and step#1247), both read off the pass's one assembled fold.  **Their own module since
task#6676**, their code moved from :mod:`._card_charges` and :mod:`._card_interest`:
the fold prices a card's closes, so it imports those two, and these import the fold.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.
"""

from datetime import date
from typing import TYPE_CHECKING

from app.models.account import Account
from app.services.account_projection import is_revolving
from app.services.card_statement import CycleWindow, cycle_containing

from ._card_charges import (
    CardCharge,
    estimated_charges,
    planned_charges,
    recorded_charges,
)
from ._card_interest import InterestAnswer
from ._cash_fold import assembled_fold

if TYPE_CHECKING:
    # Type-only: the read pass imports the seam, never the reverse
    # (``_context``'s docstring, task#4520).
    from ._context import BalanceContext


def card_charges_in(
    card: Account, ctx: "BalanceContext", window: CycleWindow,
) -> "list[CardCharge]":
    """Return the charges on *card* that its balance takes in during *window*.

    Design 3.9's purchases of a cycle, recorded, planned and estimated, each dated as
    the statement ending *window* dates it (:mod:`._card_charges`): the money out of
    the card that statement's balance takes in after the one before it, whose other
    steps are money into the card, true-ups and the interest worked out for its close
    (:func:`card_interest`).  A refund or a payment is no charge.

    Args:
        card: The card, owner-checked by the caller.
        ctx: The read pass.
        window: The cycle, its close date its last day.

    Returns:
        The :class:`CardCharge` list by day: on one day the recorded, then the
        planned, then the estimated.  Empty for a cycle with none.

    Raises:
        ForeignAccountError: The card belongs to another owner.
        BaselineMissingError: This pass has no baseline scenario.
        AmountUnresolvable: Past the last saved paycheck, a definition on the
            card states no price for an occurrence in *window*
            (:meth:`~._cash_estimate.EstimatedCashTier.flows_through`).
    """
    fold = assembled_fold(card, ctx)
    charges = [
        *recorded_charges(fold.walk, fold.card_payments.terms),
        *planned_charges(fold.plan, fold.card_payments.terms),
        *estimated_charges(fold.estimate, window.closes, ctx.as_of),
    ]
    return sorted(
        (charge for charge in charges if window.contains(charge.counted_on)),
        key=lambda charge: charge.on,
    )


def card_interest(
    card: Account, ctx: "BalanceContext", closes: date,
) -> InterestAnswer:
    """Return the interest *card* charges when the cycle closing on *closes* closes.

    What the card's fold worked out for that close (:mod:`._card_walk`), and so what
    its balance took in: read against the plan for what is still to come, and past the
    last saved paycheck its estimate (:mod:`._card_estimate`), so an open or a later
    cycle's charge is the one the plan as it stands leads to.

    Args:
        card: The card.
        ctx: The read pass.
        closes: One of the card's close dates, after its books opened.

    Returns:
        The charge in cents, ``0.00`` in grace or where the bank's files show none; the
        bank's own, once it is recorded; or what it could not be worked out for: the
        statement before the books, or the first day a balance accrued with no APR
        stated.

    Raises:
        ValueError: *card* is not a revolving account; or *closes* is not one of the
            closes a charge is worked out for: no close date of its, one by the day
            the books opened, whose charge the opening balance holds, or any for an
            owner with no saved paycheck, who has no plan.
        ForeignAccountError: The card belongs to another owner.
        BaselineMissingError: This pass has no baseline scenario.
        AmountUnresolvable: The card has no terms, so no cycle; or, past the last
            saved paycheck, a definition on the card states no price for an occurrence.
    """
    if not is_revolving(card):
        raise ValueError(
            f"Account {card.id} is not a credit card, so no cycle of its "
            f"closes on {closes}."
        )
    fold = assembled_fold(card, ctx)
    answer = fold.card_estimate.interest_on(closes)
    if answer is None:
        cycle = cycle_containing(fold.card_payments.terms.versions, closes)
        raise ValueError(
            f"Card {card.id} has no cycle to charge interest for closing on "
            f"{closes}: it must be a closing date (the next is {cycle.closes}) "
            f"after its books opened ({fold.walk.opening.opened_on}), and its owner "
            f"must have a saved paycheck (the last ends {fold.calendar.horizon()})."
        )
    return answer


__all__ = ["card_charges_in", "card_interest"]
