"""Balance-at-T seam -- one step of a cash account's running total, and what it is of.

A balance is an account's running total read at a day, and until step#7101 each step of
that total was a day and an amount: what it was of was dropped as the total was assembled.
What an item did to a balance was then worked out by listing the same money a second time,
which a kind of money added to one listing and not the other would have parted.  **Each step
says what it is of here**, so the total and what it is made of are one list
(:func:`~._cash_steps.running_steps`).

Seam-PRIVATE but for :class:`ItemizedSteps` and :class:`BalanceStep`, which the seam hands
out (:func:`~._cash_flow.itemized_steps`).  Boundary discipline (``CLAUDE.md``): no Flask
symbol, no query, no write; all money is :class:`~decimal.Decimal`.
"""

from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from typing import NamedTuple

from app.enums import ItemlessMoneyEnum
from app.services.money_moved import Share
from app.services.transfer_legs import parent_of
from app.services.tried_purchase import TriedPurchase
from app.services.unpaid_item import ItemKey, UnpaidSide, key_of

#: What a step inside the seam is of: an item's side still to be paid, money recorded for an
#: item or on its way, a purchase its owner is trying, an item by its key alone (a card's
#: worked-out payment, which its rule prices by key), or money no item holds.
StepOf = UnpaidSide | Share | TriedPurchase | ItemKey | ItemlessMoneyEnum


class BalanceStep(NamedTuple):
    """One thing that moves an account's running total.

    Attributes:
        day: The day the total takes it in.
        net: What it moves the account by, signed into the account.
        of: What it is of.  Inside the seam, whatever the assembly was holding
            (:data:`StepOf`); in :class:`ItemizedSteps`, which item, or which money no item
            holds.
    """

    day: date
    net: Decimal
    of: StepOf


class ItemizedSteps(NamedTuple):
    """Everything an account's balance is made of, through the last saved paycheck.

    Attributes:
        steps: Every step, ascending by day.  The first is what the account held before its
            records begin (:attr:`~app.enums.ItemlessMoneyEnum.OPENING`), on the day its
            books opened.  Each :attr:`BalanceStep.of` is an
            :class:`~app.services.unpaid_item.ItemKey` or an
            :class:`~app.enums.ItemlessMoneyEnum`.  They add up, by any day from the
            opening to :attr:`through`, to the balance the seam gives for it.
        through: The last day they reach: the end of the last saved paycheck, or the read
            pass's day where that is later.  After it an account is estimated
            (:meth:`~._cash_fold.AssembledCashFold.through`), and these say nothing.
    """

    steps: "tuple[BalanceStep, ...]"
    through: date


def dated_nets(steps: "Iterable[BalanceStep]") -> "list[tuple[date, Decimal]]":
    """Return *steps* as the ``(day, amount)`` pairs a running total is sampled from."""
    return [(step.day, step.net) for step in steps]


def which_item(of: StepOf) -> "ItemKey | ItemlessMoneyEnum":
    """Return which item a step is of, or which money no item holds.

    Money recorded or on its way is its plan's: a purchase its envelope's, a transfer's side
    its transfer's, so both sides of one transfer are one item.

    Args:
        of: What the assembly was holding.  Never a purchase its owner is trying, which is
            filed under nothing (:mod:`app.services.tried_purchase`), so asking this of a
            pass that holds one fails.

    Returns:
        The key, or the kind.
    """
    if isinstance(of, (ItemKey, ItemlessMoneyEnum)):
        return of
    if isinstance(of, UnpaidSide):
        return of.item.key
    return key_of(parent_of(of.plan))


__all__ = [
    "BalanceStep",
    "ItemizedSteps",
    "StepOf",
    "dated_nets",
    "which_item",
]
