"""
Shekel Budget App -- What a plan was to cost against what was spent on it.

Groceries is planned at ``$100.00``.  With ``$90.00`` spent it has ``$10.00`` left; with
``$130.00`` spent it has nothing left and is ``$30.00`` over.  **This module holds that one
subtraction** (step#6232): what an open envelope still holds back from its account, what a
closed one carries into the next paycheck, what a page says is left or over, and how far a
finished plan missed its figure are all read off one :class:`PlannedAndSpent`.  Each reader
did the subtraction itself until then, some stopping at zero and some not.

**It knows no pay period, no status and no account.**  What was planned is the caller's to
say, because pricing a plan is the amount model's (:mod:`app.services.cash_ledger`), which
reads this.  What was spent is :func:`app.services.money_moved.spent_on`'s.  So it stands
just above that reader and below everything that prices.

Services-boundary discipline: plain data in, plain data out; no Flask import, no query, no
write.  All money is :class:`~decimal.Decimal`.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.services.money_moved import spent_on
from app.services.transfer_legs import PlanParent

_NOTHING = Decimal("0")


@dataclass(frozen=True)
class PlannedAndSpent:
    """One plan's figure beside what was spent on it.

    :attr:`left` and :attr:`over` are never below zero and never both above it.  A reader
    that shows one signed figure takes :attr:`variance`, whose name is not "left" so that no
    forecast can hold back a negative amount by taking the wrong one.

    Attributes:
        planned: What the plan was to cost, money carried into it included.
        spent: What was spent on it (:func:`app.services.money_moved.spent_on`), below zero
            where only a refund was recorded.
    """

    planned: Decimal
    spent: Decimal

    @property
    def variance(self) -> Decimal:
        """How far the spending is past the plan: ``spent - planned``, below zero under it."""
        return self.spent - self.planned

    @property
    def left(self) -> Decimal:
        """What is still to spend: ``max(planned - spent, 0)``.

        **It is not capped at the plan** (developer ruling **bank_import:R-IK**): a refund
        is a negative purchase, so ``$100.00`` planned holding one ``-$50.00`` refund has
        ``$150.00`` left.  Carried forward it leaves ``$150.00`` and settles at ``-$50.00``,
        which together are the ``$100.00`` planned.
        """
        return max(-self.variance, _NOTHING)

    @property
    def over(self) -> Decimal:
        """How far past the plan the spending went: ``max(spent - planned, 0)``."""
        return max(self.variance, _NOTHING)


def planned_and_spent(plan: PlanParent, planned: Decimal) -> PlannedAndSpent:
    """Return *plan*'s figure beside what was spent on it.

    A caller asking of one plan with two different figures, or of what would be left were a
    payment undone, builds the :class:`PlannedAndSpent` itself.

    Args:
        plan: The plan row or the transfer, a row with what was recorded for it loaded or
            loadable (:func:`app.services.money_moved.recorded_load`).
        planned: What it was to cost, as the amount model prices it
            (``cash_ledger.amounts_by_key``): a price that comes from the plan's definition
            is in no column of the plan.

    Returns:
        The :class:`PlannedAndSpent`.
    """
    return PlannedAndSpent(planned=planned, spent=spent_on(plan))
