"""
Shekel Budget App -- Grid route package: what the page DRAWS, and its prices.

The grid's window and the two per-cell amount maps over it, moved whole
out of :mod:`~app.routes.grid.page` at plan step ``balance:X-bi-6-1`` (ruling
**R-BAL87**), the leaf that widened the window from one shape to two: the
cash-flow set's OWN plan rows, and one
:class:`~app.services.transfer_legs.TransferLeg` per transfer the set shows,
read off ``budget.transfers`` rather than off a shadow row.  The page module
crossed pylint's 1000-line ceiling under that widening, and this is the
responsibility that grew -- so it is the one that moved, by the sibling-split
convention rather than by shaving prose.

Two producers and one value type: :func:`load_grid_items` answers "what
does this render draw" -- one list of plan items, rows then transfer sides,
from the one loader every reader of the set's plan items calls since
**step#2130** -- and :func:`build_amount_maps` answers "what does each
item's cell say its amount IS and what its money DID" -- each map holding both shapes under
:func:`~app.services.transfer_legs.cell_key`.  Only
:func:`~app.routes.grid._figures._read_figures` calls them, for the page and
for a phone's read after a change; the partials that draw totals alone read
the balance seam, not the window.
"""

from typing import NamedTuple

from sqlalchemy.orm import joinedload

from app.models.transaction import Transaction
from app.services.cash_flow_set import (
    Paychecks,
    PlanBand,
    PlanScope,
    load_plan_items,
)
from app.services.cash_ledger import (
    amounts_by_key,
    settled_amounts_by_key,
)
from app.services.money_moved import recorded_load
from app.services.transfer_legs import PlanItem


def load_grid_items(cash_flow, balance_ctx, all_periods) -> list[PlanItem]:
    """Load the set's own rows and the legs of every transfer it shows.

    **The rows are the PAYCHECK's across the set -- checking and its cards --
    not one account's** (developer ruling ``credit_card:R-CC16``, plan step
    CC-4-1), and since leaf ``X-bi-6-1`` (ruling **R-BAL87**) a transfer is
    not among them as a row at all: the set's OWN rows are loaded through
    :func:`~app.services.cash_flow_set.own_rows_clause` -- every member's
    plan rows, no shadow -- **with any row that has money on the balance
    account beside them** (ruling#7096): a Savings bill checking paid is in
    checking's totals, so it is a row of checking's grid.  And each transfer the
    set touches is drawn as a
    :class:`~app.services.transfer_legs.TransferLeg` read off the parent in
    ``budget.transfers``, from the side
    :func:`~app.services.cash_flow_set.leg_accounts_shown` names (ruling
    ``credit_card:R-CC23``: once, from the balance line's side, when both
    endpoints are members).  It was ``Transaction.account_id == account.id``,
    then the paycheck-rows clause that dropped only the far leg; the loader
    keeps both properties (a balance line outside the set is a set of one)
    and reads no shadow row.

    **The grid's scope, stated once** (**step#2130**): the set, the
    pass's scenario, the paychecks of ``all_periods``, every status (a cell
    decides what it shows, a cancelled row's included) and every type, which
    :func:`~app.services.cash_flow_set.load_plan_items` turns into the rows'
    query and the transfers' alike.  The rows come in id order then the
    sides (**finding#2186**): a cell holding two rows -- a
    carried-forward row beside its period's own -- lists them in that order
    on every render, where it listed them in whatever order the planner
    returned.

    **No set draws nothing.**  ``cash_flow`` is ``None`` for an owner with no
    ACTIVE grid-eligible account -- one who archived their only checking
    account as much as one who never opened any -- and the grid draws the
    set's items, so there are none: the empty balance view beside them says
    the same, as does every other screen with no set (the dashboard's and the
    Spending report's empty states, the calendar's 404).  Until
    **step#2130** this arm ran the row query with no account filter at all,
    an owner scope missing from a query, and for the owner who archived their
    accounts it listed every live row of their scenario -- any account's,
    the archived ones' included -- under a balance line with no account to
    place them on.  Its docstring called that result "naturally empty", true
    only for an owner holding no row.  The step's adversarial review found
    the difference; the design was decided under ruling **R-BAL207**.

    ``all_periods`` is the pass's reported window, every member of which is
    MATERIALISED -- so ``period_id`` is never ``None`` and the ``IN`` clause
    cannot be silently scoped by a null.

    **It loads what this page reads off an item, and nothing for pricing**
    (task#4569, ruling#4121 and ruling#4123): a row's ``template``,
    joined (the row keys read its name and whether it recurs,
    ``grid_view_service.build_row_keys``, and its rule rides the template's
    own joined load), and its ``entries`` (the settled map reads
    a row's record, the entry sums its purchases, the phone card's purchase
    list every one of them).  A transfer's reads are its
    own columns and its ``lazy="joined"`` endpoints, status and category, so
    it takes none.  What pricing reads -- a definition's price series and
    salary link, a transfer's definition and period -- the amount model's
    set doors load themselves.  Until that task this applied the valuation's
    whole option set, a second home of the doors' load.

    Returns:
        This render's plan items: the rows, then the transfer sides.
    """
    # Read before the no-account answer, so a missing baseline raises here
    # for every owner (``_resolve_grid_context`` names this as where it does).
    scenario_id = balance_ctx.scenario_id
    if cash_flow is None:
        return []
    return load_plan_items(
        PlanScope(
            cash_flow=cash_flow,
            scenario_id=scenario_id,
            window=Paychecks(tuple(p.period_id for p in all_periods)),
            band=PlanBand.EVERY,
            expenses_only=False,
            money_on_balance=True,
        ),
        (
            joinedload(Transaction.template),
            recorded_load(),
        ),
        (),
    )


class GridAmountMaps(NamedTuple):
    """The two per-cell amount maps a grid page publishes.

    Each holds every row by ``id`` and every leg by its ``cell_key`` (leaf
    ``X-bi-6-1``): one map per question, two shapes per map, and the
    template subscripts both with ``cell_key(t)``.

    Attributes:
        budgets: What each item's amount IS (its plan).
        settled: What each item's money DID, ``None`` until it has.
    """

    budgets: dict
    settled: dict


def build_amount_maps(items: list[PlanItem], basis) -> GridAmountMaps:
    """Build the two amount maps over the rows AND the legs.

    Each map is ONE call over every item, keyed by the side and valued by
    its parent (**ruling#1983**), so a leg's cell and a row's read one
    context key each and both legs of one transfer read one figure.  The
    keys cannot collide (an ``int`` and a tuple), which is what lets one
    dict hold both.

    Args:
        items: The page's plan items, :func:`load_grid_items`'s list.
        basis: The read pass's amount basis (``balance_ctx.amounts()``).

    Returns:
        The :class:`GridAmountMaps` for this render.
    """
    return GridAmountMaps(
        budgets=amounts_by_key(items, basis),
        settled=settled_amounts_by_key(items),
    )
