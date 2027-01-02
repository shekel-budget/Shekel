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

**A plan paid in more than one paycheck is divided between them** (step#6537,
:func:`divided`).  ``$100.00`` of groceries with ``$40.00`` bought in one paycheck and the rest
waiting in the next is ``$40.00`` of ``$40.00`` in the first and ``$60.00`` left in the second.

**The amount model makes every one of these** (``cash_ledger.money_by_key``), so a reader
cannot work out what is left and leave a figure out.  This module knows no pay period, no
status and no account.

Services-boundary discipline: plain data in, plain data out; no Flask import, no query, no
write.  All money is :class:`~decimal.Decimal`.
"""

from __future__ import annotations

from collections.abc import Hashable, Mapping, Sequence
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


def divided(
    plan: PlannedAndSpent, spent: Sequence[Decimal], rest_at: int,
) -> tuple[PlannedAndSpent, ...]:
    """Return what each paycheck holds of one plan that money was spent on in several.

    **Each plans what was spent in it, and no more than was left of the plan by then**, taking
    them in order, so a plan overspent is over in the paycheck it was overspent in.  The
    plan's own paycheck plans the rest, whatever that is::

        Groceries, $100.00, waiting in the third:
            $70.00 of $70.00 | $50.00 of $30.00, $20.00 over | nothing left
        $120.00, closed in the second with $20.00, $50.00 and $30.00 spent:
            $20.00 of $20.00 | $50.00 of $70.00, $20.00 left | $30.00 of $30.00

    **Money refunded is there to spend again in any of them**, as it is in a plan that is not
    divided (:attr:`PlannedAndSpent.left`).  ``$100.00`` with ``$120.00`` spent in one
    paycheck and ``$30.00`` of it refunded in the next has ``$10.00`` left: the first is
    ``$120.00`` of ``$120.00``, and the second plans ``-$20.00``, ``$30.00`` back against it.

    **Planned, spent, taken, left and over each add up to the plan's own**, and what is left
    of it is all in its own paycheck.

    Args:
        plan: The plan's own figures; its :attr:`~PlannedAndSpent.spent` is not read, being
            the sum of *spent*.
        spent: What was spent in each paycheck, the first paycheck's first.
        rest_at: Which of them is the plan's own, which what one-time expenses took of it is
            in as well.

    Returns:
        One for each of *spent*, in its order.  A plan in one paycheck is the plan as it was.
    """
    used = [
        each + plan.taken if at == rest_at else each for at, each in enumerate(spent)
    ]
    left = plan.planned - sum((each for each in used if each < 0), _NOTHING)
    planned = []
    for each in used:
        planned.append(min(each, left))
        left -= max(planned[-1], _NOTHING)
    planned[rest_at] = plan.planned - sum(
        (each for at, each in enumerate(planned) if at != rest_at), _NOTHING,
    )
    return tuple(
        PlannedAndSpent(
            planned=planned[at], spent=each, taken=plan.taken if at == rest_at else _NOTHING,
        )
        for at, each in enumerate(spent)
    )
