"""Balance-at-T seam -- what is still UNPAID: the owner's items, answered once a pass.

**The one function every screen, balance and check asks for what is still unpaid** (step#5219):
which item, due when, in which paycheck, on which accounts.  Until it, each ran a search of its
own for saved rows that say Projected, so each would find nothing once a row nobody touched is
no longer saved (step#5221).

:func:`unpaid` answers every unpaid item in the saved paychecks, off the saved rows today.
What a schedule names in a saved paycheck and no row answers is not among them.  A loan's plan
counts such a payment, by a walk of its own
(:func:`~._plan_definitions.estimated_from_definitions`), and the account paying it does not: one
list would move a figure wherever there is one, and step#5221 makes the two one (a Decision on
the card).

**The whole owner is loaded once a pass, whatever was asked** (a Decision on the card).  A row
its owner moved to another account or paycheck still answers its place, so a load narrowed to
either would miss it and its place would read as unpaid a second time.  Measured 2026-12-28 on a
production copy: 4 statements for all 633, against 33 one account at a time.

**Past the last saved paycheck** the same value comes from the same walk
(:func:`~._owner_definitions.owed_past_the_schedule`), one definition at a time, since its
readers want each occurrence priced (``_cash_estimate``, ``_card_estimate``).

**A pass is a read.**  What it answered stands while the pass does, so an act that writes builds
a new pass before it asks again, as it must for every other answer a pass holds.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes.  No figure: an item carries no
price.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cached_property
from typing import TYPE_CHECKING

from sqlalchemy.orm import selectinload

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.pay_calendar import FiledRow
from app.services.transfer_legs import PlanItem, parent_of
from app.services.unpaid_item import (
    ItemKey,
    Record,
    UnpaidItem,
    UnpaidSide,
    key_of,
    unpaid_on,
)
from app.utils.balance_predicates import (
    balance_contributing_clause,
    is_projected_clause,
)

if TYPE_CHECKING:
    # Type-only: the read pass imports the seam, never the reverse
    # (``_context``'s docstring, task#4520).
    from ._context import BalanceContext


@dataclass(frozen=True)
class Unpaid:
    """An owner's unpaid items, each found by its row, and each account's view of them.

    Attributes:
        items: Every one: the bills and income by row id, then the transfers.
    """

    items: tuple[UnpaidItem, ...]

    @cached_property
    def _sides_by_account(self) -> Mapping[int, tuple[UnpaidSide, ...]]:
        """Each account's sides, in :attr:`items`' order."""
        sides: dict[int, list[UnpaidSide]] = defaultdict(list)
        for item in self.items:
            for side in item.sides():
                sides[side.account_id].append(side)
        return {account_id: tuple(held) for account_id, held in sides.items()}

    @cached_property
    def _by_key(self) -> Mapping[ItemKey, UnpaidItem]:
        """Each item under which one it is (:func:`~app.services.unpaid_item.key_of`)."""
        return {item.key: item for item in self.items}

    def of(self, plan: PlanItem) -> UnpaidItem | None:
        """Return *plan* as an unpaid item, or ``None`` where it is not one.

        Args:
            plan: One of the owner's rows, or a side of one of their transfers.

        Returns:
            The item, which says which paycheck it is in; ``None`` for one paid, cancelled or
            deleted.
        """
        return self._by_key.get(key_of(parent_of(plan)))

    def on(self, account_id: int) -> tuple[UnpaidSide, ...]:
        """Return what is unpaid on *account_id*, a transfer on either end of it included.

        Args:
            account_id: One of the owner's accounts.

        Returns:
            Its side of each item; ``()`` where nothing is.
        """
        return self._sides_by_account.get(account_id, ())

    def transfers_into(self, account_id: int) -> tuple[UnpaidSide, ...]:
        """Return the unpaid transfers whose money *account_id* is to receive.

        A loan's payments to come, a card's, and a savings or retirement account's
        contributions.

        Args:
            account_id: One of the owner's accounts.

        Returns:
            The account's side of each, by payday and then row id.
        """
        return tuple(sorted(
            (
                side for side in self.on(account_id)
                if side.item.is_transfer and side.is_income
            ),
            key=lambda side: side.item.paychecks.planned_for.start_date,
        ))


def unpaid(ctx: BalanceContext) -> Unpaid:
    """Return everything the pass's owner still has to pay or be paid, in the saved paychecks.

    Args:
        ctx: The read pass: its owner and scenario scope the items, its calendar says which
            paycheck each is in.

    Returns:
        The pass's one :class:`Unpaid`, loaded on the first ask.

    Raises:
        BaselineMissingError: The owner has no baseline scenario.
    """
    held = ctx.unpaid.get(ctx.user_id)
    if held is None:
        held = Unpaid(tuple(
            unpaid_on(row, ctx.calendar().require_period(FiledRow.for_row(row)))
            for model in (Transaction, Transfer) for row in _unpaid_rows(model, ctx)
        ))
        ctx.unpaid[ctx.user_id] = held
    return held


def _unpaid_rows(
    model: type[Transaction] | type[Transfer], ctx: BalanceContext,
) -> list[Record]:
    """Return *model*'s unpaid rows of the pass's owner and scenario, by id.

    Each row's definition is loaded with them, which says what it is one of.

    Args:
        model: ``Transaction`` or ``Transfer``.
        ctx: The read pass.
    """
    return (
        db.session.query(model)
        .options(selectinload(model.template))
        .filter(
            model.user_id == ctx.user_id,
            model.scenario_id == ctx.scenario_id,
            balance_contributing_clause(model),
            is_projected_clause(model),
        )
        .order_by(model.id)
        .all()
    )


__all__ = ["Unpaid", "unpaid"]
