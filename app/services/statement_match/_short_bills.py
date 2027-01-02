"""The paid bills the bank took for less than was planned, for the lines of one page (step#8039).

Electric is planned at ``$120.00`` and the bank takes ``$70.00``, which pays it.  A later charge
may be more of the same bill, and only its owner can say so:

* a charge of exactly the ``$50.00`` that was left is suggested as the rest of it
  (:meth:`ShortBills.rest_for`);
* any other charge has a button for the bill (:meth:`ShortBills.for_line`), which his ruling#8048
  keeps to the bills taken for less than was planned, within two weeks of the charge.

**The suggestion is made only where one bill and one waiting line fit each other** (a Decision on
step#8039).  Two lines of ``$50.00`` would each say *the rest of Electric*, and a Yes to both
would make it ``$170.00``.

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, plain data in, frozen
values out, no Flask import.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING

from ._bills import TakenBill, bills_paid_near, taken_bills
from ._sign import is_inflow

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from ._leftovers import CreatableLine
    from ._offers import BankLine
    from ._reads import ReviewSet
    from ._scope import ReviewScope


@dataclass(frozen=True)
class ShortBills:
    """Which bills each waiting line could be more of, and the one it is exactly the rest of.

    Attributes:
        by_line: The bills each line could be more of, by the line's id.  A line that could be
            more of none is absent.
        rests: The one bill a line is exactly the rest of, by the line's id, where no other
            waiting line is the rest of it too.
    """

    by_line: Mapping[int, tuple[TakenBill, ...]] = MappingProxyType({})
    rests: Mapping[int, TakenBill] = MappingProxyType({})

    def for_line(self, line_id: int) -> tuple[TakenBill, ...]:
        """Return the bills one line could be more of: by name, then the newest first."""
        return self.by_line.get(line_id, ())

    def rest_for(self, line_id: int) -> TakenBill | None:
        """Return the bill one line is exactly the rest of, or ``None``."""
        return self.rests.get(line_id)


def short_bills(scope: ReviewScope, review: ReviewSet) -> ShortBills:
    """Return the bills taken short that the waiting lines of one page could be more of.

    Only a line of money going out that may be added is asked about.  One with a suggested match
    has its bills too, for once its owner says No to the match, and is the rest of none: the
    page suggests one thing for a line.

    Args:
        scope: The pass.
        review: Its review.

    Returns:
        The :class:`ShortBills`; empty, with nothing read, where no such line waits.
    """
    alone = _charges(review.creatable)
    charges = alone + _charges(review.if_turned_down.creatable)
    if not charges:
        return ShortBills()
    days = [line.posted_on for line in charges]
    taken_short = [
        (paid, taken)
        for paid, taken in taken_bills(bills_paid_near((min(days), max(days)), scope), scope)
        if taken.rest > 0
    ]
    by_line = {
        line.line_id: tuple(
            taken for paid, taken in taken_short
            if paid.refusal(scope.account_id, line.posted_on) is None
        )
        for line in charges
    }
    return ShortBills(
        by_line={line_id: bills for line_id, bills in by_line.items() if bills},
        rests=_rests(alone, by_line),
    )


def _charges(items: tuple[CreatableLine, ...]) -> tuple[BankLine, ...]:
    """Return the lines of *items* that are money going out and may be added."""
    return tuple(
        item.line for item in items
        if item.withheld is None and not is_inflow(item.line.amount)
    )


def _rests(
    lines: tuple[BankLine, ...], by_line: Mapping[int, tuple[TakenBill, ...]],
) -> dict[int, TakenBill]:
    """Return the one bill each line is exactly the rest of, where the two fit only each other.

    Args:
        lines: The waiting lines nothing else is suggested for.
        by_line: The bills each could be more of.

    Returns:
        ``{line id: the bill}``.
    """
    fits = {
        line.line_id: [
            bill for bill in by_line[line.line_id] if bill.rest == abs(line.amount)
        ]
        for line in lines
    }
    claimed = Counter(bill.transaction_id for bills in fits.values() for bill in bills)
    return {
        line_id: bills[0] for line_id, bills in fits.items()
        if len(bills) == 1 and claimed[bills[0].transaction_id] == 1
    }
