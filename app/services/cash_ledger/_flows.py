"""
Shekel Budget App -- Cash ledger: what each still-planned item MOVES its account by.

A flow, not a stock: this answers "how much will move through this account",
where a balance answers "what is held at time T".  That distinction is why this
layer is not part of the :mod:`app.services.balance_at` seam -- a planned
item's delta is what the seam's cash fold adds up, by landing day for the
balance line and by pay period for the grid's subtotal rows, not a step on the
way to a balance.

ONE function since task#4541 (ruling#4568):
:func:`planned_deltas`, the amount model's door onto a whole PLAN, which loads
what it prices once and answers each item's signed figure.  It replaced
``sum_projected``, a Projected-only ``(income, expense)`` reduction the fold
asked once per landing day and again once per pay period, over rows its own
loader had pre-loaded with pricing's options: so each item was priced once per
grouping, and the load lived at the caller, which is what step#4093
removes.  Measured on a ten-period scratch fold (every figure identical to the
cent): 16 statements per fold under the caller's load, 63 had each group
loaded what it lacked, 17 with one load over the whole plan whatever its size.

**Its per-period siblings are gone, and what they were FOR is why.**
``period_subtotal`` / ``period_subtotals`` / ``PeriodSubtotal`` loaded a window's
rows themselves and reduced them per pay period, so that

    balances[p] - balances[p-1] == period_subtotals(...)[p].net

held by construction.  It held only because both sides counted exactly the
still-UNPAID rows of one anchor-seeded walk -- neither could see a settled row at
all, so every past column read ``$0.00`` while thousands of dollars moved through
it (finding N-41).  Ruling R-K changed what a subtotal COUNTS: the subtotals now
count EVERY row attributed to a period and the balance counts money that MOVED,
so the identity gained a named remainder and lives with the producer that derives
both sides from ONE valued row set,
:class:`app.services.balance_at._cash_periods.CashPeriodFigures`.  That makes it
their SUCCESSOR rather than their peer, which is why they deleted instead of
surviving as a second per-period basis: plan step X-c2b1 took their last
production caller (the grid footer) and X-c2b3 deleted them.

What survives here is the half that made the old identity hold and still makes
the new one hold: ONE per-item valuation, so no grouping can price an item
differently from the balance it reconciles against.  Since task#4541 it is
also ONE pricing of each item, which the two groupings read rather than
re-derive.  Two producers that agreed only by coincidence is what F-002 Pair C
/ F-004 were, and E-25 restored.

**Why the engine lives HERE (plan step D1c).**  The reduction sat inside
``balance_calculator`` -- a PRODUCER module -- and was called from outside the
balance cluster, which is what made that module unmovable (finding N-30).  It
is an explicitly-ruled NON-producer, and what an item moves an account by is
not a balance rule, so it belongs with the valuation rules it composes rather
than with the walk that consumes it.  The arrow runs one way: the producers
import this, and this imports none of them.

Services-boundary discipline (``CLAUDE.md`` Architecture / B6-01).  Plain data
in, plain data out; no Flask import.  The door fills the session's objects in
place (:func:`._inputs._load_inputs`) and writes nothing.
"""

from collections.abc import Iterable
from decimal import Decimal

from app.services.money_moved import Share
from app.services.transfer_legs import PlanItem, PlanParent, parent_of
from app.services.tried_purchase import TriedPurchase
from app.services.unpaid_item import UnpaidSide
from app.utils.balance_predicates import is_projected

from ._amount_source import AmountBasis, _contribution_of
from ._amounts import _entry_aware_amount
from ._input_graph import PROJECTION
from ._inputs import _load_inputs

#: What a parent no longer projected moves the plan by.
_NOTHING = Decimal("0.00")

#: What a plan can hold, saved or not.
_Planned = UnpaidSide | PlanItem | Share | TriedPurchase


def planned_deltas(
    items: Iterable[_Planned], basis: AmountBasis,
) -> "dict[_Planned, Decimal]":
    """Return what each still-planned item moves its account by, keyed by the item.

    **The amount model's door onto a whole plan** (task#4541,
    ruling#4568), the set door the seam's cash fold asks ONCE per
    account (``balance_at._cash_fold._cash_plan``) before it adds the
    figures up by landing day and by pay period.  It loads what it prices
    for the whole set first -- what the parents miss of
    :data:`~._input_graph.PROJECTION`, re-selected in one
    batched statement per input (:func:`._inputs._load_inputs`) -- so a plan
    of one item and a plan of a thousand cost the same statements, a plan
    missing nothing costs none, and the pricing after it runs no query.

    **The plan holds four kinds** (plan step ``balance:X-bi-4a``), each
    with its own figure:

    * a :class:`~app.services.money_moved.Share` on its way -- a purchase
      the bank has not been seen to take (ruling **R-BAL77**) -- moves the
      account by its own signed figure, whatever its parent's status, a
      Cancelled one's included (step#6230): its parent's status is not what
      puts it in the plan;
    * the purchase the owner is trying
      (:class:`~app.services.tried_purchase.TriedPurchase`, step#7085), which
      has no parent, moves it DOWN by what it costs;
    * an account's side of something unpaid
      (:class:`~app.services.unpaid_item.UnpaidSide`), or the row or
      :class:`~app.services.transfer_legs.TransferLeg` saved for it, is
      priced as its PARENT (**ruling#1983**): an income
      item moves the account UP by what the parent contributes
      (:func:`~._amount_source._contribution_of`), an expense DOWN by what it holds
      back (:func:`~._amounts._entry_aware_amount`, the envelope
      reservation, which for a row with no purchase and for every transfer
      is the same contribution).  Only the DIRECTION is asked of the item,
      because a leg's side of its transfer is what says which way it moves
      this account;
    * a row or leg whose parent is no longer Projected moves it by
      ``0.00``.  The fold's loader admits only Projected parents; the door
      re-asks the shared ``is_projected`` predicate rather than trust it, so
      the loader and the door cannot disagree about which items are in the
      plan.

    **Signed as the walk signs a movement** (``Share.amount``): money
    in is positive, money out negative.  So a landing day's net is the sum
    of its items' figures, and a pay period's income and expense subtotals
    split them by the item's TYPE (``is_income``) exactly as the walk's
    settled facts are split -- never by the figure's sign, since an expense
    whose figure inverted is still an expense.  The two groupings read ONE
    figure per item; this is ``sum_projected``'s per-item rule, which priced
    each item once per grouping until ruling#4568.

    **The basis is REQUIRED** (plan step S1-c): one record, built once per
    account by the reader that owns the walk, so a caller cannot hand the
    door half of one.  **It reads no clock, and neither does anything it is
    handed** (plan steps X-c2c1 and X-au-g-2b): what an item moves its
    account by is a function of the item, and ruling R-G's clamp in the
    seam's fold, which decides WHEN it lands, is the only place a cash
    balance consults a date.

    Every item in *items* is a key of the result, so a caller indexes it
    with ``[]`` and an item it forgot to price raises a ``KeyError`` where it
    is read.

    Args:
        items: The plan's items -- sides of unpaid items, still-Projected rows,
            transfer legs, movements in flight and a purchase being tried, in
            any mixture, loaded in
            whatever shape the caller's own reads needed.  They may span
            accounts, but every one
            must belong to *basis*'s owner and scenario.
        basis: The read pass's
            :class:`~app.services.cash_ledger._amount_source.AmountBasis`.

    Returns:
        ``{item: Decimal}`` -- each item's signed figure, covering every
        item.

    Raises:
        AmountUnresolvable: From the resolver, for the first item in order
            whose parent's rule cannot answer; the plan is refused whole.  A
            refusal is never a fallback.
        UnsupportedStateError: From the resolver, for a salary-linked row
            whose profile is in a state the tax law does not list.
        ValueError: An unpaid item has no saved row
            (:attr:`~app.services.unpaid_item.UnpaidSide.plan`).  None reaches
            here: what a schedule names with no row is listed apart.
    """
    items = list(items)
    _load_inputs(
        [
            _parent_of(item) for item in items
            if not isinstance(item, Share | TriedPurchase)
        ],
        PROJECTION,
    )
    return {item: _planned_delta(item, basis) for item in items}


def _parent_of(item: UnpaidSide | PlanItem) -> PlanParent:
    """Return the row *item* is priced as: its own, or its transfer's."""
    return parent_of(item.plan if isinstance(item, UnpaidSide) else item)


def _planned_delta(item: _Planned, basis: AmountBasis) -> Decimal:
    """Return what one plan item moves its account by -- :func:`planned_deltas`' rule.

    Args:
        item: A side of an unpaid item, a row, a transfer leg, a movement in flight or a
            purchase being tried.
        basis: The read pass's amount basis.

    Returns:
        The item's signed figure: positive in, negative out, ``0.00`` for a
        row or leg whose parent is no longer Projected.
    """
    if isinstance(item, Share):
        # Money that moved, signed already: ``-figure`` under an envelope.
        return item.amount
    if isinstance(item, TriedPurchase):
        return -item.amount
    parent = _parent_of(item)
    if not is_projected(parent):
        return _NOTHING
    if item.is_income:
        return _contribution_of(parent, basis)
    return -_entry_aware_amount(parent, basis)
