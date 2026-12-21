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
the movements the account's books hold for it, dated or in flight
(:func:`_recorded`), plus what its plan still holds back there.  The grid's
subtotals are its sum by paycheck (:func:`~._cash_periods._budget_legs`), and
the analytics calendar's day, month and year figures are its sum by the day
each item is drawn on (:func:`cash_moved_by_item`), so the two screens count
one set of figures.  The calendar asked which account the ROW was on instead,
and added the row's whole worth: $500.00 of groceries with $165.00 on the card
read $665.00 for January, where checking fell $500.00.

**And its recorded half alone, for what has left already** (ruling plan#4939,
task plan#4940).  :func:`expenses_paid_from` adds the same movements without
what a plan holds back, which the Savings page's average monthly expenses is
worked from.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.  Seam-PRIVATE but for :func:`cash_moved_by_item` and
:func:`expenses_paid_from`.
"""

from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING

from app.models.account import Account
from app.services.cash_ledger import CashSourceFact, InFlightMovement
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


def _recorded(
    folded: "_cash_fold.AssembledCashFold", period_ids: Collection[int],
) -> "Iterator[tuple[ItemKey, CashSourceFact | InFlightMovement, Decimal]]":
    """Yield each movement on the fold's account of an item filed in *period_ids*.

    The RECORDED half of :func:`item_cash`: the dated movements the fold
    replays (:attr:`~app.services.cash_ledger.CashSourceFact.delta`) and the
    purchases in flight (:attr:`~app.services.cash_ledger.InFlightMovement
    .delta`), which the plan carries beside its still-projected rows (ruling
    **R-BAL77**).

    Args:
        folded: The account's assembled fold.
        period_ids: The paychecks whose items' movements to yield.

    Yields:
        ``(item key, movement, figure)``, the figure on the item's own leg
        (:attr:`ItemCash.amount`): both kinds are signed into the account, so
        an expense's is negated and a refund comes out negative.
    """
    for fact in folded.walk.source_facts:
        if fact.pay_period_id in period_ids:
            key = (
                fact.transaction_id if fact.transfer_id is None
                else (fact.transfer_id, folded.account_id)
            )
            yield key, fact, fact.delta if fact.is_income else -fact.delta
    for item in folded.plan.rows:
        if isinstance(item, InFlightMovement) and item.pay_period_id in period_ids:
            yield (
                item.transaction_id, item,
                item.delta if item.is_income else -item.delta,
            )


def item_cash(
    folded: "_cash_fold.AssembledCashFold", period_ids: Collection[int],
) -> "dict[ItemKey, ItemCash]":
    """Return what each item filed in *period_ids* moves on the fold's account.

    Every item is valued by what the fold itself replays: a movement, dated or
    in flight, at its own leg (:func:`_recorded`), and a still-projected row or
    leg at the plan's one figure for it
    (:attr:`~._cash_plan._CashPlan.assembled_deltas`, the amount model's answer
    the fold's day nets add up too, ruling plan#4568), which is why these
    figures and the balance reconcile to the cent.

    **A partially-spent envelope is all three at once, and their sum is what
    it costs this account** (rulings **R-FM**, **R-BAL77**): its dated
    purchases, its purchases in flight, and the budget it still holds back.

    Args:
        folded: The account's assembled fold.
        period_ids: The paychecks whose items to value.  An item outside them
            is not returned; it is priced all the same, the plan's figures
            being one answer for the whole plan.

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

    for key, movement, figure in _recorded(folded, period_ids):
        add(key, movement, figure)
    deltas = folded.plan.assembled_deltas
    for item in folded.plan.rows:
        if (
            item.pay_period_id in period_ids
            and not isinstance(item, InFlightMovement)
        ):
            # Signed as the walk signs a movement, so an expense is negated to
            # read the right way up, as :func:`_recorded` reads a fact.
            delta = deltas[item]
            add(cell_key(item), item, delta if item.is_income else -delta)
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


def expenses_paid_from(
    account: Account, period_ids: Collection[int], ctx: "BalanceContext",
) -> Decimal:
    """Return what the expenses filed in *period_ids* have taken from *account* so far.

    The recorded half of the figures the grid's expense subtotals add
    (:func:`_recorded`), what a plan still holds back left out: bills paid from
    the account, purchases made from it whether or not their envelope is
    closed, and transfers out of it.  So money bought on a card counts in the
    card's payment and nowhere else (ruling plan#4939), and a bill paid from
    another account does not count here.

    Args:
        account: The account the money left, session-attached.  Its kind is not
            consulted.
        period_ids: The paychecks, by the one each item is FILED in, which can
            differ from the one its money left in.
        ctx: The read pass.

    Returns:
        The total out, UNROUNDED: ``0.00`` when nothing was recorded, and
        negative where refunds outran what was bought.

    Raises:
        BaselineMissingError: When ``ctx`` carries no scenario.
        ForeignAccountError: When *account* belongs to another owner.
    """
    _require_scenario(ctx)
    return sum(
        (
            figure for _, movement, figure in _recorded(
                _cash_fold.assembled_fold(account, ctx), period_ids,
            )
            if not movement.is_income
        ),
        _ZERO_MONEY,
    )
