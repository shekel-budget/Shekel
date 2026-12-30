"""Balance-at-T seam -- what each ITEM moves on ONE account: the cash fold's rows, item by item.

A plan item is one thing the owner budgets: a bill, an envelope, a paycheck,
one side of a transfer.  Its money can be on more than one account: a $500.00
grocery envelope on checking with $165.00 of it bought on the card moves
$335.00 through checking, and a bill put on the card with Credit moves nothing
there.  How much is a fact about the item's MOVEMENTS
(``financial_event_sides.account_id``, ruling **R-BAL75**) and never about the
account its row is filed on.

**One producer, two groupings** (ruling#4938, task#4808).
:func:`item_moves` reads each amount off the account's assembled fold: the
movements the account's books hold for an item, dated or in flight
(:func:`_recorded`), and what its plan still holds back there, each with the
paycheck it counts in.  The grid's subtotals are their sum by paycheck
(:func:`~._cash_periods._budget_legs`), and the analytics calendar's day, month
and year figures are their sum by the item drawn (:func:`cash_moved_by_item`), so
the two screens count one set of figures.  The calendar asked which account the
ROW was on instead, and added the row's whole worth: $500.00 of groceries with
$165.00 on the card read $665.00 for January, where checking fell $500.00.

**Each amount says its own paycheck** (step#6533): money that moved, the one it
counts in (:meth:`~app.services.money_moved.Share.counted_in`), and a plan still
to be paid, the one it is in
(:attr:`~app.services.unpaid_item.ItemPaychecks.now_in`).  So an item can be in two,
and no reader here asks a plan which paycheck it was planned for.

**And its recorded half alone, for what has left already** (ruling#4939,
task#4940).  :func:`expenses_paid_from` adds the same movements without
what a plan holds back, which the Savings page's average monthly expenses is
worked from.

**And its transfers alone, by the balance's own days** (step#7072).
:func:`transfer_moves` lists what each transfer moves on the account through one
day, so the goals a transfer names have its money from the day the account's
balance does.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.  Seam-PRIVATE but for :func:`cash_moved_by_item`,
:func:`expenses_paid_from` and :func:`transfer_moves`.
"""

from collections.abc import Collection, Iterable, Iterator
from datetime import date
from decimal import Decimal
from itertools import chain
from typing import TYPE_CHECKING, NamedTuple

from app.models.account import Account
from app.models.transfer_template import TransferTemplate
from app.services.definition_goals import goals_of
from app.services.goal_splits import side_split_id
from app.services.money_moved import Share
from app.services.pay_calendar import DerivedPeriod
from app.services.transfer_legs import PlanItem, TransferLeg, cell_key

from . import _cash_fold
from ._cash_plan import is_a_transfers_side
from ._inputs import _require_scenario

if TYPE_CHECKING:
    # Type-only: the read pass imports the seam, never the reverse
    # (``_context``'s docstring, task#4520).
    from ._context import BalanceContext

_ZERO_MONEY = Decimal("0.00")

#: An item's identity, :func:`~app.services.transfer_legs.cell_key`'s: a row's
#: id, or a transfer leg's ``(transfer id, account id)``.
ItemKey = int | tuple[int, int]


class ItemMove(NamedTuple):
    """One amount an item moves on one account, and the paycheck it counts in.

    Attributes:
        item: The item.
        paycheck: The paycheck whose totals hold the amount.
        amount: The figure on the item's leg, which its TYPE decides and never this
            sign (:func:`~._cash_periods._budget_legs` says why): money IN for income,
            money OUT for an expense.  Negative where the money came back, a refund
            (ruling **bank_import:R-II**).  UNROUNDED.
    """

    item: PlanItem
    paycheck: DerivedPeriod
    amount: Decimal


def _recorded(folded: "_cash_fold.AssembledCashFold") -> "Iterator[ItemMove]":
    """Yield each amount that moved on the fold's account.

    The RECORDED half of :func:`item_moves`: the money the fold replays, and the
    money on its way, which the plan carries beside its still-projected rows
    (ruling **R-BAL77**).

    Args:
        folded: The account's assembled fold.

    Yields:
        One per movement: a share is signed into the account, so an expense's is
        negated and a refund comes out negative.
    """
    calendar = folded.estimate.ctx.calendar()
    for share in chain(folded.walk.moved, folded.plan.on_their_way):
        yield ItemMove(
            share.plan,
            share.counted_in(calendar),
            share.amount if share.plan.is_income else -share.amount,
        )


def item_moves(folded: "_cash_fold.AssembledCashFold") -> "Iterator[ItemMove]":
    """Yield each amount every item moves on the fold's account, in its paycheck.

    Every amount is what the fold itself replays: a movement, dated or
    in flight, at its own leg (:func:`_recorded`), and a still-projected row or
    leg at the plan's one figure for it
    (:attr:`~._cash_plan._CashPlan.assembled_deltas`, the amount model's answer
    the fold's day nets add up too, ruling#4568), which is why these
    figures and the balance reconcile to the cent.

    **A partially-spent envelope is all three at once, and their sum is what
    it costs this account** (rulings **R-FM**, **R-BAL77**): its dated
    purchases, its purchases in flight, and the budget it still holds back.

    Args:
        folded: The account's assembled fold.

    Yields:
        The recorded amounts, then the planned ones.  An item with nothing on the
        account has none: a bill the owner put on the card, or a transfer closed at
        ``$0.00``, which holds no record.
    """
    yield from _recorded(folded)
    deltas = folded.plan.assembled_deltas
    for item in folded.plan.rows:
        if not isinstance(item, Share):
            # Signed as the walk signs a movement, so an expense is negated to
            # read the right way up, as :func:`_recorded` reads a share.
            delta = deltas[item]
            yield ItemMove(
                item.plan, item.item.paychecks.now_in, delta if item.is_income else -delta,
            )


def cash_moved_by_item(
    items: Iterable[PlanItem], account: Account, ctx: "BalanceContext",
) -> "dict[ItemKey, Decimal]":
    """Return what each of *items* moves on *account*, whichever account it is filed on.

    The analytics calendar's figures (ruling#4938): its day, month and
    year totals add each drawn item's answer here, as the grid's totals add the
    same producer's by paycheck (:func:`item_moves`).  Whole, whichever paychecks its
    amounts count in: a day draws an item once.  Read off the pass's one cash fold of
    *account*, which the calendar's balance line reads too.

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
    moved = {cell_key(item): _ZERO_MONEY for item in items}
    for move in item_moves(_cash_fold.assembled_fold(account, ctx)):
        key = cell_key(move.item)
        if key in moved:
            moved[key] += move.amount
    return moved


def expenses_paid_from(
    account: Account, period_ids: Collection[int], ctx: "BalanceContext",
) -> Decimal:
    """Return what expenses have taken from *account* so far, counted in *period_ids*.

    The recorded half of the figures the grid's expense subtotals add
    (:func:`_recorded`), what a plan still holds back left out: bills paid from
    the account, purchases made from it whether or not their envelope is
    closed, and transfers out of it.  So money bought on a card counts in the
    card's payment and nowhere else (ruling#4939), and a bill paid from
    another account does not count here.

    Args:
        account: The account the money left, session-attached.  Its kind is not
            consulted.
        period_ids: The paychecks, by the one each amount COUNTS in, which can
            differ from the one it left in.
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
            move.amount for move in _recorded(_cash_fold.assembled_fold(account, ctx))
            if not move.item.is_income and move.paycheck.period_id in period_ids
        ),
        _ZERO_MONEY,
    )


class TransferMove(NamedTuple):
    """What one transfer moves on one account, and which of its goals it says that is for.

    Attributes:
        split_id: The split the transfer, or the definition of one not saved yet, names
            for its side here (:func:`~app.services.goal_splits.side_split_id`), or ``None``.
        amount: What it moves the account by, signed into the account.  UNROUNDED.
    """

    split_id: int | None
    amount: Decimal


def transfer_moves(
    account: Account, through: date, ctx: "BalanceContext",
) -> list[TransferMove]:
    """Return what each transfer moves on *account* by the end of *through*.

    The transfers inside the balance the account's cash fold has that day, each on the day
    the fold counts it from:

    * one that moved, from the day the balance counts its money
      (:meth:`~app.services.cash_ledger.CashLedgerWalk.counted_from`), whichever paycheck
      it was planned for;
    * one still planned, from the day it lands (:attr:`~._cash_plan._CashPlan.held`): never
      today or before, so an unpaid one a week overdue is in from tomorrow;
    * past the last saved paycheck, each one its definition would make there, from the day
      that lands (:meth:`~._cash_estimate.EstimatedFlow.lands_on`).

    Next month's planned transfer is in none of them, as it is in no balance until then.

    Args:
        account: The account, session-attached: any but a debt, whose worked-out payment
            the plan leaves out.
        through: The day.
        ctx: The read pass.

    Raises:
        AmountUnresolvable: When a definition states no price for one *through* reaches past
            the last saved paycheck.
        BaselineMissingError: When ``ctx`` carries no scenario.
        ForeignAccountError: When *account* belongs to another owner.
    """
    _require_scenario(ctx)
    folded = _cash_fold.assembled_fold(account, ctx)
    moved = [
        (share.plan, share.amount) for share in folded.walk.moved
        if isinstance(share.plan, TransferLeg)
        and folded.walk.counted_from(share.side) <= through
    ]
    planned = [
        (held.item.plan, held.net) for held in folded.plan.held
        if is_a_transfers_side(held.item) and held.held_from <= through
    ]
    return [
        *(
            TransferMove(side_split_id(leg.transfer, is_income=leg.is_income), amount)
            for leg, amount in chain(moved, planned)
        ),
        *(
            TransferMove(
                side_split_id(
                    goals_of(flow.template).on(flow.priced.unwritten.days.priced_on),
                    is_income=flow.is_income,
                ), flow.signed,
            )
            for flow in folded.estimated_flows_through(through)
            if isinstance(flow.template, TransferTemplate)
            and flow.lands_on(ctx.as_of) <= through
        ),
    ]
