"""Balance-at-T seam -- what each ITEM moves on ONE account: the cash fold's rows, item by item.

A plan item is one thing the owner budgets: a bill, an envelope, a paycheck,
one side of a transfer.  Its money can be on more than one account: a $500.00
grocery envelope on checking with $165.00 of it bought on the card moves
$335.00 through checking, and a bill put on the card with Credit moves nothing
there.  How much is a fact about the item's MOVEMENTS
(``transaction_entries.account_id``, ruling **R-BAL75**) and never about the
account its row is filed on.

**One producer, two groupings** (ruling plan#4938, task plan#4808).
:func:`item_cash` reads each item's figure off the account's assembled fold:
the movements the account's books hold for it, dated or in flight, plus what
its plan still holds back there.  The grid's subtotals are its sum by paycheck
(:func:`~._cash_periods._budget_legs`), and the analytics calendar's day,
month and year figures are its sum by the day each item is drawn on
(:func:`cash_moved_by_item`), so the two screens count one set of figures.
The calendar asked which account the ROW was on instead, and added the row's
whole worth: $500.00 of groceries with $165.00 on the card read $665.00 for
January, where checking fell $500.00.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.  Seam-PRIVATE but for :func:`cash_moved_by_item`.
"""

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING

from app.models.account import Account
from app.services.cash_ledger import InFlightMovement, sum_projected
from app.services.transfer_legs import PlanItem, cell_key

from . import _cash_fold
from ._inputs import _require_scenario

if TYPE_CHECKING:
    # Type-only: the read pass imports the seam, never the reverse
    # (``_context``'s docstring, plan task plan#4520).
    from ._context import BalanceContext

_ZERO_MONEY = Decimal("0.00")

#: An item's identity, :func:`~app.services.transfer_legs.cell_key`'s: a row's
#: id, or a transfer leg's ``(transfer id, account id)``.
ItemKey = int | tuple[int, int]


@dataclass(frozen=True)
class ItemCash:
    """What one item moves on one account, and the budget column it is in.

    Attributes:
        pay_period_id: The BUDGET clock: the paycheck the item is filed in,
            which every movement of it takes from its parent.
        is_income: The item's leg, by its TYPE and never by the sign of
            :attr:`amount` (:func:`~._cash_periods._budget_legs` says why).
        amount: The figure on that leg: money IN for income, money OUT for an
            expense.  Negative where the money came back, an envelope its
            refunds carried below zero (ruling **bank_import:R-II**).
            UNROUNDED.
    """

    pay_period_id: int
    is_income: bool
    amount: Decimal


def item_cash(
    folded: "_cash_fold.AssembledCashFold", period_ids: Collection[int],
) -> "dict[ItemKey, ItemCash]":
    """Return what each item filed in *period_ids* moves on the fold's account.

    Every item is valued by what the fold itself replays: a dated movement at
    its settled fact's leg (:attr:`~app.services.cash_ledger.CashSourceFact
    .delta`), a movement in flight at its own, and a still-projected row or leg
    at the shared :func:`~app.services.cash_ledger.sum_projected` reduction,
    through the same :class:`~app.services.cash_ledger.AmountBasis`, which is
    why these figures and the balance reconcile to the cent.

    **A partially-spent envelope is all three at once, and their sum is what
    it costs this account** (rulings **R-FM**, **R-BAL77**): its dated
    purchases, its purchases in flight, and the budget it still holds back.

    Args:
        folded: The account's assembled fold.
        period_ids: The paychecks whose items to value.  An item outside them
            is not priced.

    Returns:
        One :class:`ItemCash` per item with something on the account, keyed by
        :data:`ItemKey`.  An item with nothing there is ABSENT: a bill the
        owner put on the card, or a transfer closed at ``$0.00``, which holds
        no record.
    """
    found: "dict[ItemKey, ItemCash]" = {}

    def add(key: ItemKey, item, amount: Decimal) -> None:
        held = found[key].amount if key in found else _ZERO_MONEY
        found[key] = ItemCash(item.pay_period_id, item.is_income, held + amount)

    for fact in folded.walk.source_facts:
        if fact.pay_period_id in period_ids:
            key = (
                fact.transaction_id if fact.transfer_id is None
                else (fact.transfer_id, folded.account_id)
            )
            # A settled expense's leg is NEGATIVE (money left), so negating it
            # puts the figure the right way up, a refund coming out negative.
            add(key, fact, fact.delta if fact.is_income else -fact.delta)
    for item in folded.plan.rows:
        if item.pay_period_id in period_ids:
            income, expense = sum_projected([item], folded.plan.basis)
            add(
                item.transaction_id if isinstance(item, InFlightMovement)
                else cell_key(item),
                item, income if item.is_income else expense,
            )
    return found


def cash_moved_by_item(
    items: Iterable[PlanItem], account: Account, ctx: "BalanceContext",
) -> "dict[ItemKey, Decimal]":
    """Return what each of *items* moves on *account*, whichever account it is filed on.

    The analytics calendar's figures (ruling plan#4938): its day, month and
    year totals add each drawn item's answer here, as the grid's totals add the
    same producer's by paycheck (:func:`item_cash`).  Read off the pass's one
    cash fold of *account*, which the calendar's balance line reads too.

    Args:
        items: Rows and transfer legs of the pass's owner and scenario, on any
            account.
        account: The account whose money to read, session-attached.  Its kind
            is not consulted.
        ctx: The read pass.

    Returns:
        ``{cell_key: Decimal}`` covering every item: the figure on the item's
        own leg, positive in for income and out for an expense, and ``0.00``
        for an item with no money on *account*.

    Raises:
        BaselineMissingError: When ``ctx`` carries no scenario.
        ForeignAccountError: When *account* belongs to another owner.
    """
    _require_scenario(ctx)
    items = list(items)
    moved = item_cash(
        _cash_fold.assembled_fold(account, ctx),
        {item.pay_period_id for item in items},
    )
    return {
        key: moved[key].amount if key in moved else _ZERO_MONEY
        for key in map(cell_key, items)
    }
