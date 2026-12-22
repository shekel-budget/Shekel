"""
Shekel Budget App -- Yearly growth

What a yearly rate does to an amount, and which days it does it on.  An owner
says a cost rises by a rate every year; a projection of that cost then steps up
once a year, on the 1st of the month the rise is stated for, and each step
compounds on the one before.

Two questions, one home each (``CLAUDE.md`` rule 14):

* **What the amount becomes** (:func:`grown`).  A paycheck line's inflation
  (:mod:`app.services.paycheck_calculator._lines`) and the loan card's "next
  year" escrow note (:func:`app.services.escrow_calculator
  .project_monthly_escrow`) each spelled it by hand until step#2384.
* **Which days are rises** (:func:`rise_days`).  It answers the DAYS rather
  than how many there are, because a rate can itself change from one rise to
  the next: a caller prices each rise at the rate in effect on its own day, and
  one that wants the count takes the length.

Growth by the day or the month is a different rule and is not here: an
investment's return over a span of days is
:func:`app.services.growth_engine.span_return_rate`'s.  Nor is a salary raise,
which makes a new cent-exact pay each time
(:func:`app.services.salary_raises.raise_pay`, ruling **R-SAL60**), where a
grown amount is rounded once, by its caller.

A leaf: the standard library only.
"""

from datetime import date
from decimal import Decimal


def grown(amount: Decimal, rate: Decimal, rises: int) -> Decimal:
    """Return *amount* after *rises* yearly rises of *rate*, unrounded.

    ``amount * (1 + rate) ** rises``: each rise compounds on the one before.
    The answer keeps full precision so the caller rounds ONCE, at the figure it
    shows or stores (E-26); rounding between rises can move it by a cent.

    Args:
        amount: The amount before any rise.
        rate: The yearly rate as a fraction, ``Decimal("0.03")`` for 3%.
        rises: How many whole rises to apply; ``0`` returns *amount*'s value
            unchanged.

    Returns:
        The grown amount at full ``Decimal`` precision.
    """
    return amount * (1 + rate) ** rises


def rise_days(month: int, after: date, through: date) -> tuple[date, ...]:
    """Return the days a rise stated for *month* lands on in a span, oldest first.

    A rise lands on the 1st of its month, every year.  The span leaves out
    *after* and takes in *through*: an amount stated ON a rise day is already
    what the cost is from that day, so that day's rise is not applied to it
    again, while a cost priced on a rise day has risen.

    Args:
        month: The month of the year the rise lands in, 1 to 12.
        after: The day the amount being grown is stated from; a rise on or
            before it is left out.
        through: The day being priced; a rise on it counts.

    Returns:
        Every 1st of *month* later than *after* and no later than *through*;
        empty when there is none, as when *through* is on or before *after*.
    """
    firsts = (date(year, month, 1) for year in range(after.year, through.year + 1))
    return tuple(day for day in firsts if after < day <= through)
