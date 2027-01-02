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
from datetime import date
from decimal import Decimal
from types import MappingProxyType
from typing import TYPE_CHECKING

from app.services.cash_ledger import money_by_key_or_none

from ._bills import PaidBill, bills_paid_near
from ._creations import bill_token
from ._sign import is_inflow

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from ._leftovers import CreatableLine
    from ._offers import BankLine
    from ._reads import ReviewSet
    from ._scope import ReviewScope


@dataclass(frozen=True)
class ShortBill:
    """One paid bill the bank has taken less for than was planned.

    Attributes:
        transaction_id: The bill.
        name: What it is called.
        planned: What it was planned at.
        taken: What it has been paid, below :attr:`planned`.
        last_taken_on: The day the bank last took some of it from the statement's account.
    """

    transaction_id: int
    name: str
    planned: Decimal
    taken: Decimal
    last_taken_on: date

    @property
    def rest(self) -> Decimal:
        """Return what was left of it: above zero."""
        return self.planned - self.taken

    @property
    def select_value(self) -> str:
        """Return what pressing its button sends, which is what the page's form is read for."""
        return bill_token(self.transaction_id)


@dataclass(frozen=True)
class ShortBills:
    """Which bills each waiting line could be more of, and the one it is exactly the rest of.

    Attributes:
        by_line: The bills each line could be more of, by the line's id.  A line that could be
            more of none is absent.
        rests: The one bill a line is exactly the rest of, by the line's id, where no other
            waiting line is the rest of it too.
    """

    by_line: Mapping[int, tuple[ShortBill, ...]] = MappingProxyType({})
    rests: Mapping[int, ShortBill] = MappingProxyType({})

    def for_line(self, line_id: int) -> tuple[ShortBill, ...]:
        """Return the bills one line could be more of: by name, then the newest first."""
        return self.by_line.get(line_id, ())

    def rest_for(self, line_id: int) -> ShortBill | None:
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
    taken_short = _taken_short(bills_paid_near((min(days), max(days)), scope), scope)
    by_line = {
        line.line_id: tuple(
            short for paid, short in taken_short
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


def _taken_short(
    bills: tuple[PaidBill, ...], scope: ReviewScope,
) -> list[tuple[PaidBill, ShortBill]]:
    """Return those of *bills* the bank took for less than was planned, as a page lists them.

    Args:
        bills: Bills that a bank line paid.
        scope: The pass, whose amounts they are measured by.

    Returns:
        Each with what it comes to, by name and then the newest first.  One whose plan nothing
        can work out is left out: nobody can say it was short.
    """
    money = money_by_key_or_none([one.bill for one in bills], scope.basis)
    short = []
    for one in bills:
        comes_to = money[one.bill.id]
        if comes_to is None or comes_to.spent >= comes_to.planned:
            continue
        short.append((one, ShortBill(
            transaction_id=one.bill.id, name=one.bill.name,
            planned=comes_to.planned, taken=comes_to.spent,
            last_taken_on=max(
                payment.happened.day for payment in one.payments
                if payment.side.account_id == scope.account_id
            ),
        )))
    return sorted(short, key=lambda pair: (
        pair[1].name.casefold(), -pair[1].last_taken_on.toordinal(), pair[1].transaction_id,
    ))


def _rests(
    lines: tuple[BankLine, ...], by_line: Mapping[int, tuple[ShortBill, ...]],
) -> dict[int, ShortBill]:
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
