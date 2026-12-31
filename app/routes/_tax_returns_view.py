"""
Shekel Budget App -- The Taxes tab's figure for each return, as its template draws it

Turns :func:`app.services.tax_return_outlook.tax_return_outlooks`' signed money into amounts and
which way they go, so the template says "$37.84 owed" and works nothing out (step#7648,
ruling#7781's layout A).

Route-tier: no query and no write.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.enums import TaxReturnKindEnum
from app.services.money_moved import Share
from app.services.tax_return_outlook import (
    PlannedOnReturn,
    RecordedOnReturn,
    TaxReturnOutlook,
)
from app.utils.money import ZERO


@dataclass(frozen=True)
class Figure:
    """An amount and which way it goes.

    Attributes:
        amount: The amount, never below zero.
        is_refund: Whether it comes back; ``False`` for tax.
    """

    amount: Decimal
    is_refund: bool

    @classmethod
    def of(cls, signed: Decimal) -> "Figure":
        """Return *signed*, below zero where it is tax, as a :class:`Figure`."""
        return cls(amount=abs(signed), is_refund=signed >= ZERO)


@dataclass(frozen=True)
class PlanLine:
    """The line under an estimate: what the plan holds for it.

    Attributes:
        item_id: The recurring item, for its Change link.
        day: The day it is planned for.
        is_bill: Whether it is tax owed.
        other_amount: What the plan holds where that is not the figure above the line, or
            ``None`` where the two are one.
        is_worked_out: ``False`` where the plan counts nothing for it until its year is.
    """

    item_id: int
    day: date
    is_bill: bool
    other_amount: Decimal | None
    is_worked_out: bool


@dataclass(frozen=True)
class CameLine:
    """The lines under a return whose money is recorded.

    Attributes:
        moves: ``(the day, the figure)`` of each amount that moved, soonest first.
        estimated: What Shekel expected, or ``None`` where it had no estimate.
        off_by: How far off that was, or ``None`` where it was exactly right.
        is_too_much: Whether it was off by saying too much.
        estimated_other_way: Whether it expected tax and a refund came, or a refund and tax
            was paid, so the estimate has to say which it was.
    """

    moves: tuple[tuple[date, Figure], ...]
    estimated: Figure | None
    off_by: Decimal | None
    is_too_much: bool
    estimated_other_way: bool


@dataclass(frozen=True)
class ReturnShown:
    """One return as the tab leads with it.

    Attributes:
        name: ``Federal``, or the state's (``NC state``).
        figure: What came of it once any is recorded, else what it is estimated at; ``None``
            where its year cannot be worked out.
        plan: What the plan holds for it, or ``None``.
        came: What came of it, or ``None``.
        is_left_out: Whether the plan counts its refunds and not this year's tax
            (:class:`~app.services.tax_return_outlook.TaxReturnOutlook`).
    """

    name: str
    figure: Figure | None
    plan: PlanLine | None
    came: CameLine | None
    is_left_out: bool

    @property
    def has_a_story(self) -> bool:
        """Whether the plan holds or has recorded anything for it."""
        return self.plan is not None or self.came is not None


def returns_shown(
    outlooks: tuple[TaxReturnOutlook, ...], state_code: str,
) -> tuple[ReturnShown, ...]:
    """Return each of *outlooks* as the tab draws it.

    Args:
        outlooks: The year's returns.
        state_code: The state the filer's state return goes to.
    """
    return tuple(_shown(outlook, state_code) for outlook in outlooks)


def _shown(outlook: TaxReturnOutlook, state_code: str) -> ReturnShown:
    """Return *outlook* as the tab draws it."""
    name = "Federal" if outlook.kind is TaxReturnKindEnum.FEDERAL else f"{state_code} state"
    if outlook.recorded is not None:
        return ReturnShown(
            name=name, figure=Figure.of(outlook.recorded.came_to), plan=None,
            came=_came_line(outlook.recorded), is_left_out=False,
        )
    figure = None if outlook.estimate is None else Figure.of(outlook.estimate)
    return ReturnShown(
        name=name, figure=figure, came=None,
        plan=None if outlook.planned is None else _plan_line(outlook.planned, figure),
        is_left_out=outlook.is_left_out,
    )


def _plan_line(planned: PlannedOnReturn, figure: Figure | None) -> PlanLine:
    """Return the line for *planned* under *figure*."""
    money = planned.money
    agrees = figure is not None and figure.amount == money.amount
    return PlanLine(
        item_id=planned.item_id, day=money.dated_on, is_bill=not planned.is_income,
        other_amount=None if agrees else money.amount, is_worked_out=money.is_worked_out,
    )


def _came_line(recorded: RecordedOnReturn) -> CameLine:
    """Return the lines for *recorded*."""
    off_by = recorded.off_by
    expected = recorded.estimated
    return CameLine(
        moves=tuple(_moved(payment) for payment in recorded.payments),
        estimated=None if expected is None else Figure.of(expected),
        off_by=None if off_by is None or off_by == ZERO else abs(off_by),
        is_too_much=off_by is not None and off_by > ZERO,
        # Below zero where they pull against each other; nothing expected is neither.
        estimated_other_way=expected is not None and expected * recorded.came_to < ZERO,
    )


def _moved(payment: Share) -> tuple[date, Figure]:
    """Return the day and the figure of *payment*."""
    return payment.happened.day, Figure.of(payment.amount)


__all__ = ["CameLine", "Figure", "PlanLine", "ReturnShown", "returns_shown"]
