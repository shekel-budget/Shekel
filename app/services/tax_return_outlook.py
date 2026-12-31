"""
Shekel Budget App -- What each tax return of a year still has to come, or what came of it

The Taxes tab says under each return's figure what the plan holds for it: the day its refund
is planned for, or the tax owed due.  Once the money is recorded it says what came and how
close Shekel's estimate was, federal and state apart (step#7648, ruling#7781).

**It asks and works nothing out.**  A year's figure is
:class:`~app.services.tax_refund.TaxYears`', what the plan holds is
:func:`~app.services.balance_at.tax_return_money_for`'s, and what was recorded is
:mod:`app.services.money_moved`'s, all on the caller's one read pass, so the tab and the plan's
rows show one amount.

Services-boundary discipline (``CLAUDE.md`` Architecture): no Flask import, no write.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

from app import ref_cache
from app.enums import TaxReturnKindEnum
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services.balance_at import (
    BalanceContext,
    TaxReturnMoney,
    tax_return_money_for,
    unpaid,
)
from app.services.money_moved import (
    Share,
    payments_of_each,
    recorded_load,
    refund_estimated,
)
from app.services.tax_refund import recorded_rows, tax_year_settled_on
from app.services.tax_return_items import live_items
from app.services.template_amount_service import is_tax_return_template
from app.utils.money import ZERO

#: :func:`~app.services.tax_return_items.live_items`' answer, read once for a page.
_Items = Mapping[tuple[TaxReturnKindEnum, bool], TransactionTemplate]


@dataclass(frozen=True)
class PlannedOnReturn:
    """What the plan holds for one return, still to come.

    Attributes:
        item_id: The recurring item it is one of, for the link that changes it.
        is_income: Whether it is the refund, or the tax owed.
        money: Its day and its amount.
    """

    item_id: int
    is_income: bool
    money: TaxReturnMoney


@dataclass(frozen=True)
class RecordedOnReturn:
    """What came of one return: the money recorded for it, and what was expected.

    Attributes:
        payments: What moved, soonest first: one nearly always, two where a refund came and
            tax was paid on the same return.
        estimated: What the return was estimated to come to when the soonest was recorded, below
            zero where tax was owed; ``None`` where its year was not worked out that day.
    """

    payments: tuple[Share, ...]
    estimated: Decimal | None

    @property
    def came_to(self) -> Decimal:
        """What the return came to in all, below zero where it was tax paid."""
        return sum((payment.amount for payment in self.payments), ZERO)

    @property
    def off_by(self) -> Decimal | None:
        """How far off the estimate was: above zero where it said too much.

        Too much of what came: of a refund where one did, and of tax where tax was paid.
        Worked: ``$130.06`` expected and ``$125.00`` came, ``$5.06``; ``$40.00`` owed expected
        and ``$50.00`` paid, ``-$10.00``; ``$20.00`` owed expected and ``$5.00`` came,
        ``-$25.00``; a ``$20.00`` refund expected and ``$5.00`` paid, ``$25.00``.  ``None``
        where nothing was expected.
        """
        if self.estimated is None:
            return None
        too_high = self.estimated - self.came_to
        both_are_tax = self.came_to < ZERO and self.estimated <= ZERO
        return -too_high if both_are_tax else too_high


@dataclass(frozen=True)
class TaxReturnOutlook:
    """One return of a tax year, as the Taxes tab tells it.

    Attributes:
        kind: The return.
        estimate: What it comes to now, below zero where tax is owed; ``None`` where the year
            cannot be worked out.
        planned: What the plan holds for it, or ``None``: it is counted nowhere, or it came.
        recorded: What came of it, or ``None`` while nothing has.
        is_left_out: Whether tax is owed that the plan does not count though it counts the
            return's refunds: its bill was archived or deleted, so later balances stand too
            high by it.
    """

    kind: TaxReturnKindEnum
    estimate: Decimal | None
    planned: PlannedOnReturn | None
    recorded: RecordedOnReturn | None
    is_left_out: bool


def tax_return_outlooks(ctx: BalanceContext, year: int) -> tuple[TaxReturnOutlook, ...]:
    """Return each of the owner's returns for tax year *year*, the federal one first.

    Args:
        ctx: The page's read pass.
        year: The tax year.

    Raises:
        BaselineMissingError: This pass has no baseline scenario.
    """
    items = live_items(ctx.user_id)
    return tuple(_outlook(kind, ctx, year, items) for kind in TaxReturnKindEnum)


def recorded_on(
    kind: TaxReturnKindEnum, ctx: BalanceContext, year: int,
) -> RecordedOnReturn | None:
    """Return what was recorded for *kind*'s return for *year*, or ``None`` with nothing.

    An archived item's money counts: its return was settled all the same.

    Args:
        kind: The return.
        ctx: The read pass.
        year: The tax year.
    """
    if not ctx.amounts().tax_years.is_recorded(kind, year):
        return None
    rows = [
        row for row in recorded_rows(ctx.user_id, ctx.scenario_id).options(recorded_load())
        if tax_year_settled_on(row.occurs_on) == year and _kind_of(row) is kind
    ]
    moved = sorted(
        (
            (payment, row)
            for payments, row in zip(payments_of_each(rows), rows, strict=True)
            for payment in payments
        ),
        key=lambda pair: (pair[0].happened.day, pair[0].side.id),
    )
    return RecordedOnReturn(
        payments=tuple(payment for payment, _ in moved),
        estimated=refund_estimated(moved[0][1]),
    )


def last_year_in_plan(ctx: BalanceContext) -> int | None:
    """Return the last tax year whose refund, or tax owed, stands unpaid in a saved paycheck.

    Those are the ones an owner can meet in the grid, so the tab offers a page for each.

    Args:
        ctx: The page's read pass.

    Returns:
        The year, or ``None`` with no such row.
    """
    return max(
        (
            tax_year_settled_on(item.days.occurrence) for item in unpaid(ctx).items
            if is_tax_return_template(item.definition) and item.days.occurrence is not None
        ),
        default=None,
    )


def _outlook(
    kind: TaxReturnKindEnum, ctx: BalanceContext, year: int, items: _Items,
) -> TaxReturnOutlook:
    """Return *kind*'s return for *year*: once any of it is recorded, that is its story."""
    estimate = ctx.amounts().tax_years.refund_of(kind, year)
    recorded = recorded_on(kind, ctx, year)
    halves = (True, False) if estimate is None else (estimate >= ZERO,)
    return TaxReturnOutlook(
        kind=kind, estimate=estimate, recorded=recorded,
        planned=None if recorded else _planned(
            [items[kind, half] for half in halves if (kind, half) in items], ctx, year,
        ),
        is_left_out=(
            recorded is None and halves == (False,)
            and (kind, True) in items and (kind, False) not in items
        ),
    )


def _planned(
    items: list[TransactionTemplate], ctx: BalanceContext, year: int,
) -> PlannedOnReturn | None:
    """Return what the plan holds for a return for *year*, or ``None``.

    Args:
        items: The item its figure is in.  With no figure, the refund and then the tax owed:
            the refund is the one shown, unless its owner typed what is owed over that year's.
        ctx: The page's read pass.
        year: The tax year.
    """
    held = [
        PlannedOnReturn(item_id=item.id, is_income=item.is_income, money=money)
        for item in items
        if (money := tax_return_money_for(item, ctx, year)) is not None
    ]
    worked_out = [planned for planned in held if planned.money.is_worked_out]
    return next(iter(worked_out or held), None)


def _kind_of(row: Transaction) -> TaxReturnKindEnum:
    """Return which return *row*, a tax return item's, is the money of."""
    return ref_cache.tax_return_kind_member(row.template.tax_return_kind_id)


__all__ = [
    "PlannedOnReturn",
    "RecordedOnReturn",
    "TaxReturnOutlook",
    "last_year_in_plan",
    "recorded_on",
    "tax_return_outlooks",
]
