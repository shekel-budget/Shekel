"""Balance-at-T seam -- what is known to have gone of a card's unmarked payments by a past day.

Step#6524's Decision on it, as recorded again after its review, and finding#6531.
Whether a statement was paid by a due date that has passed (ruling#5785), and what a
cycle's interest accrues on each day, are asked of a day gone by.  A payment
recorded says which day it arrived; a worked-out row nobody has marked says nothing,
and its price NOW reads every true-up since (:mod:`._card_payment`).  So the balance
typed after the bank took a payment, which confirms it, brought its price to $0.00
and erased it: the statement read as missed.  And one typed that shows nothing went
left the price whole, and the statement read as paid.

**The rows dated by a day T count, at the end of T**:

1. for nothing, where a balance was typed for T: that figure says what had gone;
2. where one was typed later, for what they asked as T knew them, reading no
   true-up and no money dated after T; and together, the oldest first, for no
   more than the first day after T with a balance typed shows the card went down
   by, that day's balances netted;
3. where none was typed since, for what they ask now.

$900 owed, a row for all of it dated Jan 16 and unmarked, due Jan 27.  $0 typed Jan
28: all $900 had gone.  $300 typed: $600 had.  $900 typed: nothing had.

**Money recorded since is read once, in the books the later balance is measured
against.**  A payment made late in the row's place leaves that balance nothing more
to show, so the row counts for nothing; one made for newer purchases leaves it the
row's own.  Taken off the row's price as well, the second erased a payment that was
made: $800 owed and unmarked, $900 bought and paid since, $0 typed.  With no balance
typed nothing tells the two apart, and what the row asks now leaves that money
out: the side a late fee is on (ruling#4159).  *It reads the second one wrong,
as the plan prices that row* (step#6610).

**Only the first later balance is read**, because it says what had gone by its own
day, and each one after it measures what moved since that one: a purchase nobody
recorded, in a balance typed in March, says nothing of January's payment.

**It is evidence and never money**: what a later balance shows went comes off
nothing here (ruling#5785 counts no balance dated after the due date), but bounds
what an unmarked row can claim.  A warning that turns out false costs recording one
payment; a late fee nobody was warned of costs money (ruling#4159).

**A row the owner typed their own figure over is not one of these**: he is asked
whether each balance he types already holds it (ruling#6516), so until it is marked
paid it is still to come and counts in full, as every credit that is no worked-out
row does.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no query, no write; all
money is :class:`~decimal.Decimal`.
"""

from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import date
from decimal import Decimal

from app.utils.money import ZERO

from ._assertions import CashAnchorCorrection
from ._card_credits import _Credit
from ._statements_due import moved_by_true_ups


def rows_known_by(
    day: date,
    rows: "list[_Credit]",
    corrections: "Sequence[CashAnchorCorrection]",
    priced_then: "Callable[[], list[_Credit]]",
) -> "list[_Credit]":
    """Return a card's worked-out rows, those dated by *day* as the end of it knew them.

    Args:
        day: The day (the module docstring's T).  With no balance typed for it
            or since, as for a day still to come, *rows* are the answer.
        rows: Every worked-out row at its price now.
        corrections: The card's true-ups' corrections, the fold's own.
        priced_then: The rows dated by *day*, oldest first, priced reading no
            true-up and no money after it.  Asked only where a balance was
            typed for it or since.

    Returns:
        One credit per row.  One dated after *day* is at its price now: it is
        no money in by then, and the first of them is the payment that comes
        next.
    """
    typed_on = min(
        (
            correction.observed_on.civil for correction in corrections
            if correction.observed_on.civil >= day
        ),
        default=None,
    )
    if typed_on is None:
        return rows
    # Typed for *day* itself, nothing went between the two: rule 1 is rule 2's cap at $0.00.
    went = max(ZERO, -moved_by_true_ups(corrections, day, typed_on))
    return [
        *_capped_together(priced_then(), went),
        *(credit for credit in rows if credit.dated_on > day),
    ]


def _capped_together(payments: "list[_Credit]", at_most: Decimal) -> "list[_Credit]":
    """Return *payments* counting for no more than *at_most* between them, the first in full first.

    What a balance typed later shows went is one figure for every payment
    nobody marked, so the oldest take it.

    Args:
        payments: The payments, oldest first.
        at_most: The most they count for together, never negative.

    Returns:
        The payments in their order, each at what it counts for.
    """
    capped = []
    for credit in payments:
        counted = min(credit.amount, at_most)
        at_most -= counted
        capped.append(replace(credit, amount=counted))
    return capped


__all__ = ["rows_known_by"]
