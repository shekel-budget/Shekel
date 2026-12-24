"""Balance-at-T seam -- the least payment that pays a card's statement in full.

task#4185, **ruling#4195**: each amount a card's statement offers to
pay is the least one-time payment dated its due date that, once planned,
leaves that amount's figure at $0.00, counting what the card's own payment
then drops by (:meth:`~._card_payment.CardPayments.choices_toward`).  That
method asks the figure; this finds the payment, a search resting on two
properties of that figure (:func:`_least_payment_paying_it`), and nothing
else.  A module of its own so
:mod:`._card_payment` stays under the 1,000-line ceiling, and because it reads
nothing of a card.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no query, no write; all
money is :class:`~decimal.Decimal`.
"""

from collections.abc import Callable
from decimal import Decimal

from app.utils.money import CENTS, ZERO, round_money_floor

_ZERO_MONEY = Decimal("0.00")


def _least_payment_paying_it(left_once: "Callable[[Decimal], Decimal]") -> Decimal:
    """Return the least payment that, once planned, leaves nothing to pay.

    ruling#4195 (:mod:`._card_payment`'s module docstring).  *left_once* is what an amount
    still prices at once a payment of its argument is planned on its due date
    (:meth:`~._card_payment.CardPayments._left_once_planned`).

    **The amount planned plus what it leaves never falls as the amount
    grows.**  Each of the card's own rows pays only what is left once the
    money besides it is counted (R-CC22), every row priced earlier is counted
    in both of a later row's sums, and a minimum moves by no more than the
    balance it is taken from, so the rows together never rise as the payment
    does.  So stepping from nothing to the amount planned plus what is left
    never passes the least amount that leaves nothing, and the step that
    leaves nothing is that amount.  Each step is a cent or more, the rule's
    figures being cents.  A scheduled $25.00 minimum and an $800.00
    statement: $775.00 is left; planned, the $25.00 row drops to $0.00, so
    $25.00 is left; $775.00 + $25.00 = $800.00 leaves nothing.

    **What is left can rise, and once nothing is left, more leaves nothing.**
    A minimum on its floor does not rise when a row it counts drops, so two
    rows can drop a dollar each for each dollar planned: the minimum scheduled
    on each due date, the earlier row overdue and unmarked, and the statement
    due the pass's own day leave $980.00 with nothing planned and $985.00 with
    $10.00 (``test_card_statement_choices``).  It rises only while a row whose
    window holds the due date is still priced, and nothing is left only once
    every such row reads $0.00; the overdue rows still priced then each count
    the one before them, so they drop one at a time and nothing comes back.
    Measured 2026-11-14 by task#4185's review on the pricing of that day, with
    cards built for the purpose: 8,676 draws of that shape and its kin (9,812
    offers) found no amount leaving nothing followed by a larger one leaving
    something, and in the 86 offers whose figure rose, no cent below the
    answer left nothing.  Measured again 2026-12-24 once a statement's ceiling
    became what is left of it (step#6524), on 1,200 random cards with one to
    three true-ups each (3,051 offers): every offer left nothing, a cent less
    left something, and none of seven larger amounts did.

    **While the card's own rows absorb the payment one for one, what is left
    stays put**, and stepping by it would take a step per such amount: a
    payoff row of $799.00 and $1.00 left is 800 steps.  So while what is left
    does not move, the step doubles: by the second property, an amount that
    leaves something is below the least, and one that leaves nothing is at or
    above it.  When a doubled step leaves nothing, the least amount is found
    between it and the last amount tried that left something, by halves to
    the cent (:func:`_halved_to_the_cent`).

    **It ends.**  Every row of the card's own pays nothing or more, so the
    figure is never more than it would be with none of them paying, less the
    payment, which, dated after the card's last true-up (the caller's to ask),
    is counted in full by both of the rule's sums for that day.  Planned past
    that figure, nothing is left.

    Args:
        left_once: What is left to pay once a payment of the argument is
            planned: never negative, the argument plus it never falling, and
            nothing left at one argument meaning nothing at every larger one.

    Returns:
        That payment, ``0.00`` when nothing is left with none planned.
    """
    left = left_once(_ZERO_MONEY)
    if left <= ZERO:
        return _ZERO_MONEY
    below, step = _ZERO_MONEY, left
    while True:
        tried = below + step
        left_after = left_once(tried)
        if left_after <= ZERO:
            break
        step = step * 2 if left_after == left else left_after
        below, left = tried, left_after
    if step == left:
        return tried
    return _halved_to_the_cent(left_once, below, tried)


def _halved_to_the_cent(
    left_once: "Callable[[Decimal], Decimal]", below: Decimal, above: Decimal,
) -> Decimal:
    """Return the least cent above *below*, and by *above*, that leaves nothing.

    Args:
        left_once: As :func:`_least_payment_paying_it` reads it.
        below: An amount that leaves something to pay.
        above: An amount that leaves nothing.

    Returns:
        That amount: *above*, or less.
    """
    while above - below > CENTS:
        middle = round_money_floor((below + above) / 2)
        if left_once(middle) <= ZERO:
            above = middle
        else:
            below = middle
    return above
