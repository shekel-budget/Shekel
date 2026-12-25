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
3. where none was typed since, for what they ask now: from its own date, but from
   the day the plan lands it for one a balance typed on or after its date shows had
   not gone (finding#6661).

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

**A payment a balance shows had not gone has lost its own date**, the only day that
said it was made.  What it asks now is what that balance left of it, so with none
typed since, the one day left for it is the plan's, the day after today, when the
card's balance takes it in: $800 owed, Jan 27's row unmarked, $800 typed Feb 10 and
read Feb 20 is owed through Feb 20.  Taken as made on Feb 11, it stopped accruing
interest (step#1247's Decision).  One typed since says that it went, and rule 2
counts it from the first.

**What a later balance shows went is asked about one statement**, the one T is asked
of, so it is measured against books holding no interest charged since that statement
closed (:meth:`~._card_owed._CardOwed.moved`, step#1247's Decision): $800 owed and
unmarked, $19.94 charged Feb 5 and $800 typed Feb 10 shows nothing went, where
measured with the charge it would show $19.94.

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
row does.  *It counts from its own date, so one never sent reads its statement as
paid and that statement is charged no interest, whatever balance is typed since*
(step#6680).

Boundary discipline (``CLAUDE.md``): no Flask symbol, no query, no write; all
money is :class:`~decimal.Decimal`.
"""

from collections.abc import Callable
from dataclasses import replace
from datetime import date
from decimal import Decimal

from app.utils.money import ZERO

from ._card_credits import _Credit
from ._card_owed import _CardOwed


def rows_known_by(
    day: date,
    closes: date,
    rows: "list[_Credit]",
    card: _CardOwed,
    priced_then: "Callable[[], list[_Credit]]",
) -> "list[_Credit]":
    """Return a card's worked-out rows, those dated by *day* as the end of it knew them.

    Args:
        day: The day (the module docstring's T).
        closes: The close of the statement *day* is asked about, by *day*.
        rows: The worked-out rows at their price now, every one dated by *day*
            among them.
        card: What the card owes, and what each balance typed moved it by.
        priced_then: The rows dated by *day*, oldest first, priced reading no
            true-up and no money after it.  Asked only where a balance was
            typed for it or since.

    Returns:
        One credit per row of *rows*.  One dated after *day* is at its price now: it is
        no money in by then, and the first of them is the payment that comes
        next.  With no balance typed for *day* or since, each is at its price
        now, dated as rule 3 says (:func:`_from_the_day_known`).
    """
    typed_on = card.first_typed_from(day)
    if typed_on is None:
        return [_from_the_day_known(credit, card) for credit in rows]
    # Typed for *day* itself, nothing went between the two: rule 1 is rule 2's cap at $0.00.
    went = max(ZERO, -card.moved(closes, after=day, through=typed_on))
    return [
        *_capped_together(priced_then(), went),
        *(credit for credit in rows if credit.dated_on > day),
    ]


def _from_the_day_known(credit: _Credit, card: _CardOwed) -> _Credit:
    """Return *credit*, a row at its price now, dated the day it can be taken as made.

    Its own date, unless a balance was typed for that day or after it: that
    balance held all that had gone, so what the row still asks had not, and it
    counts from the day the plan lands it.

    Args:
        credit: The row at its price now, no balance typed for the day asked
            about or since.
        card: What the card owes, and the days a balance was typed for it.

    Returns:
        The credit, its date moved to :attr:`~._card_credits._Credit.held_from`
        where a balance shows it had not gone.
    """
    typed_on = card.first_typed_from(credit.dated_on)
    if typed_on is not None and typed_on < credit.held_from:
        return replace(credit, dated_on=credit.held_from)
    return credit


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
