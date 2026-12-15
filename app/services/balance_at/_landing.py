"""Balance-at-T seam -- the day a PLAN lands: no earlier than the day after the read.

Rulings **R-G** (cash) and **D1** (loan): a plan cannot have already happened.
A planned row, a movement still in flight, an estimated occurrence and a
loan's planned or estimated payment each have a day of their own, and each
becomes visible to a balance on that day or on the day after the reader's
as-of, whichever is later.  An overdue bill therefore moves forward rather
than being absorbed by the next balance assertion's reset, and an estimate
owed by a day already gone lands tomorrow rather than in the past.

**One function, called by every tier that places a plan** (task plan#4154,
finding C-L2 of the review plan#3917).  The rule was written at six sites
with three ``_ONE_DAY`` constants: the cash fold's planned rows and in-flight
movements (:func:`~._cash_plan._cash_plan`), the cash estimate
(:meth:`~._cash_estimate.EstimatedCashTier.day_nets_through`), the loan's
planned payments and its contract-only estimate (:mod:`._plan`) and its
definitions' estimate (:mod:`._plan_definitions`).  ``_cash_fold`` said the
loan's rule and the cash rule were "meant to read as one"; this is that one.
A seventh, a card's worked-out payment asked of a due date
(:meth:`~._card_payment.CardPayments.statements_to_fall_due`, plan step
credit_card:CC-6), was written apart on its branch and calls this since the
merge that met it.  What each site passes is its own day: a row's
attribution day, a payment's due date, a purchase's day.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes, no sibling
import.  Seam-PRIVATE.
"""

from datetime import date, timedelta

# The step from the reader's as-of to the first day a plan can still happen.
_ONE_DAY = timedelta(days=1)


def landing_day(day: date, as_of: date) -> date:
    """Return the day a plan item whose own day is *day* lands for a read dated *as_of*.

    ``max(day, as_of + 1 day)`` (rulings R-G and D1).

    Args:
        day: The item's own day: a planned row's or an estimate's
            attribution day, a loan payment's due date, or the day a movement
            in flight happened.
        as_of: The read pass's as-of, the reader's now.

    Returns:
        *day* when it is after *as_of*, else the day after *as_of*.
    """
    return max(day, as_of + _ONE_DAY)


__all__ = ["landing_day"]
