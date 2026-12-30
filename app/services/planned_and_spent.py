"""
Shekel Budget App -- What a plan was to cost against what was spent on it.

Groceries is planned at ``$100.00``.  With ``$90.00`` spent it has ``$10.00`` left; with
``$130.00`` spent it has nothing left and is ``$30.00`` over.  **This module holds that one
subtraction** (step#6232): what an open envelope still holds back from its account, what a
closed one carries into the next paycheck, what a page says is left or over, and how far a
finished plan missed its figure are all read off one :class:`PlannedAndSpent`.  Each reader
did the subtraction itself until then, some stopping at zero and some not.

**The money an owner sets aside for one-time expenses has a third figure** (step#6129): they
come out of it, though nothing is spent on it itself.  ``$350.00`` set aside and an
``$80.00`` order leaves ``$270.00``.

**The amount model makes every one of these** (``cash_ledger.money_by_key``), so a reader
cannot work out what is left and leave a figure out.  This module knows no pay period, no
status and no account.

Services-boundary discipline: plain data in, plain data out; no Flask import, no query, no
write.  All money is :class:`~decimal.Decimal`.
"""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import TypeVar

_NOTHING = Decimal("0")

_Key = TypeVar("_Key", bound=Hashable)


@dataclass(frozen=True)
class PlannedAndSpent:
    """One plan's figure beside what was spent on it and what came out of it.

    :attr:`left` and :attr:`over` are never below zero and never both above it.  A reader
    that shows one signed figure takes :attr:`variance`, whose name is not "left" so that no
    forecast can hold back a negative amount by taking the wrong one.

    Attributes:
        planned: What the plan was to cost, money carried into it included.
        spent: What was spent on it (:func:`app.services.money_moved.spent_on`), below zero
            where only a refund was recorded.  It is what closing the plan records.
        taken: What one-time expenses took out of it
            (:func:`app.services.cash_ledger._set_aside._taken_from`), below zero where more
            was refunded than bought; zero for any plan but the money set aside for them.
            Each is a plan of its own, which records its own spending.
    """

    planned: Decimal
    spent: Decimal
    taken: Decimal

    @property
    def used(self) -> Decimal:
        """What the plan has gone on: ``spent + taken``."""
        return self.spent + self.taken

    @property
    def variance(self) -> Decimal:
        """How far what was used is past the plan, below zero under it: ``used - planned``."""
        return self.used - self.planned

    @property
    def left(self) -> Decimal:
        """What is still to spend: ``max(planned - spent - taken, 0)``.

        **It is not capped at the plan** (developer ruling **bank_import:R-IK**): a refund
        is a negative purchase, so ``$100.00`` planned holding one ``-$50.00`` refund has
        ``$150.00`` left.  Carried forward it leaves ``$150.00`` and settles at ``-$50.00``,
        which together are the ``$100.00`` planned.
        """
        return max(-self.variance, _NOTHING)

    @property
    def over(self) -> Decimal:
        """How far past the plan the spending went: ``max(spent + taken - planned, 0)``."""
        return max(self.variance, _NOTHING)


def planned_amounts(money: Mapping[_Key, PlannedAndSpent]) -> dict[_Key, Decimal]:
    """Return what each plan of *money* was to cost, for a page that shows that figure alone."""
    return {key: plan.planned for key, plan in money.items()}
