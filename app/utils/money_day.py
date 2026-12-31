"""
Shekel Budget App -- The DAY an item's money moves

A bill due on a day its bank is closed is taken on another: the business day before, or the
business day after, whichever its payee does (step#1253, **ruling#7743**).  The due day never
moves: a loan's Aug 1 installment is Aug 1's though the bank took it Friday, its price is read on
the due day, and "late" is counted from it.

**The one rule is** :func:`money_day`: which items a closed bank moves, and to what day.  It is
worked out each time and stored nowhere, since it follows from three facts that each change by
themselves: the due day, which way the item goes, and which days banks close
(:func:`~app.utils.business_days.bank_day`).

**Two askers, one for each thing an item is made from.**  A saved row is asked by
:func:`app.services.saved_money_day.money_day_of`, and an occurrence nothing has saved by
:meth:`~app.services.recurrence.ResolvedRecurrence.money_day`, from the :class:`ClosedDays` its
definition says.  A reader takes the answer off the item
(:attr:`~app.services.unpaid_item.ItemDays.money_day`).

A leaf: no Flask, no ORM, no clock.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from app.utils.business_days import bank_day
from app.utils.by_day import ByDay


@dataclass(frozen=True)
class ClosedDays:
    """What a DEFINITION says of a due day its bank is closed, for an occurrence of it.

    Hashable, since the read pass keys what a repeat means by it.

    Attributes:
        before: Whether its money moves the business day before; ``False`` for after.
        on_a_card: Whether the money is on a card, or goes to one, by the day it is due: a bill
            moved to a card from Mar 1 is on checking until then.
    """

    before: bool = False
    on_a_card: ByDay[bool] = ByDay(False)

    def money_day(self, due: date, *, is_envelope: bool, dated_by_a_payday: bool) -> date:
        """Return the day the money of an occurrence due on *due* moves (:func:`money_day`).

        Args:
            due: The day its terms give it.
            is_envelope: See :func:`money_day`, as the next is.
            dated_by_a_payday: Whether its own terms date it by its paycheck.
        """
        return money_day(
            due, before=self.before, on_a_card=self.on_a_card.on(due),
            is_envelope=is_envelope, dated_by_a_payday=dated_by_a_payday,
        )


def money_day(
    due: date, *, before: bool, on_a_card: bool, is_envelope: bool, dated_by_a_payday: bool,
) -> date:
    """Return the day the money of an item due on *due* moves.

    **A bank takes only what has a due day of its own.**  Three kinds of item keep the day they
    are due:

    * One on a card, or paying one.  A card posts on any day, and every screen reads one date
      for a payment into it (ruling#4823).
    * An envelope.  Groceries are spent across the paycheck; no bank takes them on one day.
    * One dated by a payday.  It moves when the payday does, which the pay schedule says.

    $500.00 due Saturday, May 1, 2027 moves on Friday, Apr 30 where it goes *before*, and on
    Monday, May 3 where it does not.

    Args:
        due: The day it is due.
        before: Whether it goes the business day before.
        on_a_card: Whether an account it moves money in is a card.
        is_envelope: Whether it is money set aside for purchases.
        dated_by_a_payday: Whether its schedule dates it by its paychecks
            (:func:`~app.services.recurrence.dated_by_a_payday`), or nobody gave it a day.

    Returns:
        The day.
    """
    if on_a_card or is_envelope or dated_by_a_payday:
        return due
    return bank_day(due, before=before)


__all__ = ["ClosedDays", "money_day"]
