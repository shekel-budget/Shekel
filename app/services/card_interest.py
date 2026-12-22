"""
Shekel Budget App -- The Interest a Card Charges for a Cycle (pure)

What a card company adds when a billing cycle closes on a balance that lost its
grace period (step#1246, developer ruling#6125: the card's agreement decides).
The agreement's method, "Average Daily Balance (including new transactions)":

* each day's balance is the day's own plus "the periodic interest charge on the
  previous day's balance", so interest earns interest inside the cycle;
* the charge is the average of those balances, times the APR over 365, times
  the days in the cycle, which is each day's balance times the APR over 365,
  added up.

So the cycle's days are WALKED, each day's interest
(:func:`app.utils.money.daily_interest`) joining the next day's balance, and
the total is rounded once, at the close.  A closed form over the stretches of
one balance is the same algebra and can part from it by a cent at an exact half
cent.

**This module decides no grace and reads no balance.**  Which part of a card's
balance accrues on a day is its caller's, stated as a figure for each day; a
day nothing accrues on is ``0.00``.

No Flask, no query: every function takes plain values and returns plain data.
All money is :class:`~decimal.Decimal`.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from app.services.card_apr import CardApr, apr_in_effect
from app.services.card_statement import CycleWindow
from app.utils.money import ZERO, daily_interest, round_money

_ONE_DAY = timedelta(days=1)


@dataclass(frozen=True)
class AprNotStated:
    """A cycle's interest cannot be worked out: a balance accrued on a day with no APR.

    An answer rather than an error, because a card with terms and no APR is an
    ordinary state.  Never ``0.00``, which would say the card company charges
    nothing, and never the first APR held backwards
    (:func:`app.services.card_apr.apr_in_effect`).

    Attributes:
        on: The first day a balance accrued with no APR stated for it.
    """

    on: date


def cycle_interest(
    cycle: CycleWindow,
    accruing: Mapping[date, Decimal],
    aprs: "list[CardApr]",
) -> "Decimal | AprNotStated":
    """Return the interest *cycle* charges at its close, rounded once to cents.

    Worked: ``$300.00`` accruing on all 31 days of ``[Jan 5, Feb 5)`` at 29%
    is ``300 x ((1 + 0.29 / 365) ^ 31 - 1) = $7.48``.

    The APR is looked up only for a day something accrues on, so a cycle in
    grace needs none stated.  A stated APR of zero is a rate, and charges
    nothing.

    Args:
        cycle: The cycle.  Which days are in it is its own answer
            (:meth:`~app.services.card_statement.CycleWindow.contains`), so the
            days charged for are the days its statement covers.
        accruing: What accrues on each day of *cycle*, OWED (positive when
            owed), before any of this cycle's own interest: one figure for every
            day, ``0.00`` for none.  A card in credit is negative, and its
            credit is used up before anything accrues.
        aprs: The card's APR series
            (:func:`app.services.card_apr.load_card_aprs`), in any order.

    Returns:
        The charge, ``0.00`` when nothing accrued; or the
        :class:`AprNotStated` naming the first day that accrued with no APR.

    Raises:
        KeyError: *accruing* holds no figure for a day of *cycle*: a missing
            day is a caller's defect, never a day that owed nothing.
    """
    charged = ZERO
    day = cycle.opens
    while cycle.contains(day):
        balance = accruing[day] + charged
        if balance > ZERO:
            in_effect = apr_in_effect(aprs, day)
            if in_effect is None:
                return AprNotStated(on=day)
            charged += daily_interest(balance, in_effect.apr)
        day += _ONE_DAY
    return round_money(charged)
