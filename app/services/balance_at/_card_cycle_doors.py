"""Balance-at-T seam -- the doors to what a card is charged, cycle by cycle.

The purchases its balance takes in during a cycle (:func:`card_charges_in`,
step#1035), the interest charged at one close (:func:`card_interest`, step#1246
and step#1247) and at every close in its books (:func:`interest_by_close`, task#6726),
and the payments that interest raises (:func:`payments_raised_on`), all read off the
pass's one assembled fold.  **Their own module since
task#6676**, their code moved from :mod:`._card_charges` and :mod:`._card_interest`:
the fold prices a card's closes, so it imports those two, and these import the fold.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.
"""

from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

from app.models.account import Account
from app.services.account_projection import is_revolving
from app.services.card_statement import CycleWindow, cycle_containing
from app.services.unpaid_item import ItemKey

from ._card_charges import (
    CardCharge,
    estimated_charges,
    planned_charges,
    recorded_charges,
)
from ._card_interest import InterestAnswer
from ._cash_fold import assembled_fold
from ._raised_payments import RaisedPayment

if TYPE_CHECKING:
    # Type-only: the read pass imports the seam, never the reverse
    # (``_context``'s docstring, task#4520).
    from ._context import BalanceContext


@dataclass(frozen=True)
class InterestAtClose:
    """What one of a card's closes charges, and whether a balance typed holds it.

    Attributes:
        on: The close.
        answer: What it charges, whose figure that is, or why it cannot be worked out
            (:data:`~._card_interest.InterestAnswer`).
        in_a_typed_balance: Whether a balance has been typed for the card on or after
            :attr:`on`, which is taken to hold whatever was charged: what the card owes
            is then right though :attr:`answer` is not known.
    """

    on: date
    answer: InterestAnswer
    in_a_typed_balance: bool


@dataclass(frozen=True)
class CardInterest:
    """The interest at every close in a card's books, on a read pass's day.

    Attributes:
        as_of: The pass's day: a close by it has charged, one after it is to come.
        through: The last day the closes are worked out to, the end of the last saved
            paycheck or :attr:`as_of`, the later: ``as_of`` where no saved paycheck
            reaches past it, so none is worked out to come.
        closes: Each close after the card's books opened, by :attr:`through`, in date
            order.
    """

    as_of: date
    through: date
    closes: "tuple[InterestAtClose, ...]"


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
        The :class:`CardCharge` list by the day the card's page lists each on
        (:attr:`CardCharge.listed_on`): on one day the recorded, then the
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
        key=lambda charge: charge.listed_on,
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


def interest_by_close(card: Account, ctx: "BalanceContext") -> CardInterest:
    """Return what every close in *card*'s books charges, as its balance takes it in.

    What the card's page lists (ruling#6717): the closes gone by and those to come
    through the last saved paycheck, each :func:`card_interest`'s answer.

    Args:
        card: The card, with its terms stated.  Must belong to ``ctx.user_id``.
        ctx: The read pass.

    Returns:
        The :class:`CardInterest`; no close for a card with no terms.

    Raises:
        ForeignAccountError: The card belongs to another owner.
        BaselineMissingError: This pass has no baseline scenario.
        AmountUnresolvable: On a pass dated past the last saved paycheck, a definition
            on the card states no price for an occurrence.
    """
    fold = assembled_fold(card, ctx)
    first_typed_from = fold.card_payments.pricing.owed.first_typed_from
    return CardInterest(
        as_of=ctx.as_of,
        through=fold.rewards.books_end,
        closes=tuple(
            InterestAtClose(
                on=closes, answer=answer,
                in_a_typed_balance=first_typed_from(closes) is not None,
            )
            for closes, answer in fold.card_estimate.interest_in_the_books().items()
        ),
    )


def payments_raised_on(
    card: Account, ctx: "BalanceContext",
) -> "dict[ItemKey, RaisedPayment]":
    """Return the planned payments *card*'s interest raises, by which item each is.

    What the grid marks a payment's cell from (ruling#6717): how much more it asks than
    it would with no interest, and which closes' charges raise it
    (:mod:`._raised_payments`).  The payments still planned and worked out, to the last
    saved paycheck, as :func:`~._card_rewards_door.payments_lowered_on` answers.

    Args:
        card: The account to read.  Must belong to ``ctx.user_id``.
        ctx: The read pass, whose prices for those payments these explain.

    Returns:
        The :class:`~._raised_payments.RaisedPayment` of each; ``{}`` for none and for
        an account that is no card.

    Raises:
        ForeignAccountError: The card belongs to another owner.
        BaselineMissingError: This pass has no baseline scenario.
        AmountUnresolvable: A planned item states no price.
    """
    return assembled_fold(card, ctx).card_payments.raised


__all__ = [
    "CardInterest",
    "InterestAtClose",
    "card_charges_in",
    "card_interest",
    "interest_by_close",
    "payments_raised_on",
]
