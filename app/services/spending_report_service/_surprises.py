"""Estimate surprises: the closed plans that came out at another figure than planned.

The one real signal the retired Variance tab carried.  Only a CLOSED plan is asked
(ruling#6876): Groceries with ``$90.00`` of its ``$100.00`` bought is not ``$10.00``
under while the envelope is still open.

Boundary discipline: no Flask import, no query of its own -- it reduces items
the window module already loaded, and the amount model's door loads what
pricing them reads (step#4093).  All money is ``Decimal``.
"""

from app.models.transaction import Transaction
from app.services import spending_analysis
from app.services.cash_ledger import AmountBasis, comes_out_of_set_aside, money_by_key
from app.services.planned_and_spent import PlannedAndSpent
from app.services.transfer_legs import PlanItem, cell_key, key_order, parent_of
from app.utils.money import ZERO

from ._types import Surprise, Surprises

# Longest surprises list the rail shows, the ranked-rail top-N convention.
_MAX_SURPRISES = 5


def _build_surprises(
    closed: list[PlanItem], basis: AmountBasis,
) -> Surprises:
    """Build the estimate-surprises list and its net over the window.

    A surprise is a closed plan on which more or less was spent than it was
    planned at (:attr:`~app.services.planned_and_spent.PlannedAndSpent.variance`).
    A bill closed at ``$0.00`` is one, by the whole of its plan, though it holds
    no money and so is in no category.

    **A paycheck's one-time expenses are measured together, against the money set aside
    for them** (ruling#7575, step#6129).  ``$350.00`` set aside and three orders of
    ``$410.00`` in all is one surprise of ``+$60.00`` on that money, once it is closed.
    An order that comes out of it is none of its own, before that or after.  One on top of
    it is, and so is one where nothing is set aside.

    The list is ranked by ``abs(delta)`` descending and capped at
    :data:`_MAX_SURPRISES`; the net sums EVERY surprise's delta so the headline
    reflects the whole window, not just the shown rows.

    Args:
        closed: The window's closed expense items -- rows and transfer legs (leaf
            ``balance:X-bi-6-1b``) -- the
            :attr:`~app.services.cash_flow_set.PlanBand.SETTLED` band and no other:
            what is left on an open plan is not a surprise.
        basis: The read pass's :class:`~app.services.cash_ledger.AmountBasis`,
            built once by the caller.  It is REQUIRED rather than optional
            because a row whose plan is derived cannot be priced without one,
            and an optional basis would put the refusal back one branch later.

    Returns:
        The :class:`Surprises` (capped rows + full net).
    """
    # What each was PLANNED at, priced as ONE set through the amount model's
    # door, which loads what pricing them reads before it prices, whatever the
    # window module's loaders loaded.  Keyed by the item and valued by its
    # parent (ruling#1983), so a transfer leg reads its transfer's plan.  A
    # refusal of any item refuses the report.
    #
    # **Never the row's own ``estimated_amount`` column** (finding **BAL-462**):
    # a row priced by its definition stores none, and reading the column here
    # returned a 500 for every window on a production clone (2026-09-05).
    #
    # The model answers a closed row's plan as its definition prices that date
    # TODAY, so a price back-dated over it -- the template form's "Amount
    # effective from" accepts a past date -- moves what it was planned at.  Of
    # the 116 settled rows the cutovers emptied on production, all 78 expense
    # ones answered what the column had held
    # (``tests/manual/measure_settled_derived_plan_reproduction.py``,
    # 2026-09-05): a measurement of that day's data, not a fact the schema holds.
    figures = money_by_key(closed, basis)
    missed = [item for item in closed if figures[cell_key(item)].variance != ZERO]
    surprises = [
        _surprise(item, figures[cell_key(item)]) for item in missed
        if not (isinstance(item, Transaction) and comes_out_of_set_aside(item, basis))
    ]

    # **A total order, because a CAP follows it** (finding **P74**, developer
    # ruling 2026-08-25).  Keyed on ``abs(delta)`` alone, two items that missed
    # their plan by the same amount were separated only by the order the loader
    # returned them in, so at the boundary the database decided WHICH ROW IS ON
    # THE SCREEN, not merely in what order.  ``item_key`` is the item's
    # identity, read through ``key_order``, the one total order over a row's id
    # and a leg's pair (X-bi-6-1b).  ``net`` is unaffected either way: it sums
    # every surprise, not the shown ones.
    surprises.sort(key=lambda s: (-abs(s.delta), key_order(s.item_key)))
    return Surprises(
        rows=surprises[:_MAX_SURPRISES],
        net=sum((s.delta for s in surprises), ZERO),
        all_matched=not missed,
    )


def _surprise(item: PlanItem, money: PlannedAndSpent) -> Surprise:
    """Return *item*'s line of the list: its names, its plan and what it went on."""
    group_name, item_name = spending_analysis.category_names(item)
    return Surprise(
        item_key=cell_key(item),
        name=item.name,
        group_name=group_name,
        item_name=item_name,
        money=money,
        payday=item.payday if parent_of(item).takes_one_time_expenses else None,
    )
