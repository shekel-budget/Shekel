"""The paid bills the bank took for less than was planned, for the lines of one pass (step#8039).

Electric is planned at ``$120.00`` and the bank takes ``$70.00``, which pays it.  A later charge
may be more of the same bill:

* a charge of exactly the ``$50.00`` that was left is suggested as the rest of it
  (:func:`suggested_rests`), and an import that is sure adds it by itself (:mod:`._certain`,
  ruling#8048);
* any other charge has a button for the bill (:attr:`~._leftovers.CreatableLine.more_of`), which
  ruling#8048 keeps to the bills taken for less than was planned, within two weeks of the charge.

**Each line carries its own bills** (:func:`with_their_bills`), put there by the one reading the
page, the import and the doors share.  So what the page offers, what an import adds and what holds
a store's rule back (:func:`~._verdict.ruled`) are one answer.

**The suggestion is made only where one bill and one waiting line fit each other** (a Decision on
step#8039).  Two lines of ``$50.00`` would each say *the rest of Electric*, and a Yes to both
would make it ``$170.00``.

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, plain data in, frozen
values out, no Flask import.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from typing import TYPE_CHECKING

from ._bills import TakenBill, bills_paid_near, taken_bills
from ._sign import is_inflow

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from ._leftovers import CreatableLine, Leftovers
    from ._reads import ReviewSet
    from ._scope import ReviewScope


def with_their_bills(scope: ReviewScope, *parts: Leftovers) -> tuple[Leftovers, ...]:
    """Return what the lines of one pass could be, each with the paid bills it could be more of.

    Args:
        scope: The pass.
        *parts: What its lines could be recorded as.  One with a suggested match has its bills
            too, for once its owner says No to the match.

    Returns:
        The same.  Only a line of money going out that may be added has any bill, and nothing is
        read where no such line waits.
    """
    days = [
        item.line.posted_on for part in parts for item in part.creatable
        if _may_be_more_of_a_bill(item)
    ]
    if not days:
        return parts
    taken_short = [
        (paid, taken)
        for paid, taken in taken_bills(bills_paid_near((min(days), max(days)), scope), scope)
        if taken.rest > 0
    ]
    return tuple(
        replace(part, creatable=tuple(
            replace(item, more_of=tuple(
                taken for paid, taken in taken_short
                if paid.refusal(scope.account_id, item.line.posted_on) is None
            )) if _may_be_more_of_a_bill(item) else item
            for item in part.creatable
        ))
        for part in parts
    )


def _may_be_more_of_a_bill(item: CreatableLine) -> bool:
    """Return whether a line is money going out that may be added."""
    return item.withheld is None and not is_inflow(item.line.amount)


def suggested_rests(review: ReviewSet) -> dict[int, TakenBill]:
    """Return the paid bill each line is suggested as the rest of.

    Args:
        review: The pass's review.

    Returns:
        ``{line id: the bill}``, for a line with no suggested match that is exactly the rest of
        one bill, where no other such line is the rest of it too.  Held back as a store's rule
        is: where an item of the owner's could already be this money, and where the search for
        one was not finished.
    """
    fit_it = Counter(
        bill.transaction_id for item in review.creatable for bill in item.finishes
    )
    return {
        item.line.line_id: item.finishes[0] for item in review.creatable
        if len(item.finishes) == 1 and fit_it[item.finishes[0].transaction_id] == 1
        and item.already_held is None and review.search_gap_for(item.line) is None
    }
