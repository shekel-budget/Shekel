"""
Shekel Budget App -- The cells of the grid a door answers with.

**A cell is a box**: everything one row holds in one paycheck (:mod:`app.services.grid_box`).
So whichever purchase of a box was pressed, the door that changed it answers with the whole
box drawn again, its total and its count with it.  What else is in the box is read by the
loader the page itself is drawn from (:func:`~app.routes._grid_items.load_grid_items`), over
the accounts that page shows, so an answer cannot hold what the page would not.

Every response that draws a cell again -- the doors of a bill, a purchase or a transfer's
side, and the grid's own read of the money set aside -- draws it here, with everything the
partial reads, so the cell a click swaps in is the one the page would draw.
"""

from collections.abc import Collection, Sequence
from typing import Any, NamedTuple

from flask import render_template

from app.models.transaction import Transaction
from app.routes._grid_items import load_grid_items
from app.routes._render_helpers import (
    Fragment,
    fragment_of,
    page_cash_flow,
    what_is_drawn,
)
from app.services.balance_at import BalanceContext
from app.services.cash_flow_set import CashFlowSet
from app.services.cash_ledger import money_by_key
from app.services.companion_service import parts_shown_in
from app.services.entry_service import build_entry_sums_dict
from app.services.figure_notes import figure_notes_by_key
from app.services.grid_box import BoxKey, GridBox, grid_boxes, sums_by_box
from app.services.grid_view_service import row_of
from app.services.hand_paid_bills import marks_by_part
from app.services.movement_account import owner_accounts
from app.services.plan_parts import PlanPart, plan_parts, planned_by_part
from app.services.transaction_service import credit_opens_the_popover_by_key
from app.services.transfer_legs import PlanItem, TransferLeg
from app.utils.dates import display_today


class DrawnBox(NamedTuple):
    """One box a fragment draws, and the cell or card on the page it draws.

    Attributes:
        box: What is in it.
        shown_in: The paycheck of that cell or card, which the element around it says again
            (:class:`~app.routes._render_helpers.Drawn`).
    """

    box: GridBox
    shown_in: int


def box_drawn(fragment: Fragment) -> DrawnBox:
    """Return the box a press on a plan is answered with, and the cell it is drawn in.

    What the plan's row holds in the paycheck of the cell the request came from
    (:func:`~app.routes._render_helpers.what_is_drawn`).  Where the row holds nothing there,
    its plan is in another paycheck now, and where the page shows none of it, what the plan
    itself has.

    Args:
        fragment: What the answer is drawn from
            (:func:`~app.routes._render_helpers.fragment_of`), opened after whatever the door
            wrote.
    """
    part, shown_in = what_is_drawn(fragment.standing)
    return DrawnBox(_box_around(part, shown_in, fragment.read_pass), shown_in)


def box_shown_to_a_companion(fragment: Fragment) -> DrawnBox:
    """Return the box a companion's press on a plan is answered with, and the card it is in.

    What their page of that paycheck shows of the plan's row (ruling#8074), and where it
    shows none of it, what the plan itself has: as :func:`box_drawn`, from the rows a
    companion may see.

    Args:
        fragment: As :func:`box_drawn`'s.
    """
    part, shown_in = what_is_drawn(fragment.standing)
    row = row_of(part.item)
    held = grid_boxes(
        one for one in parts_shown_in(fragment.read_pass, shown_in)
        if row_of(one.item) == row
    )
    return DrawnBox(held[0] if held else _alone(part), shown_in)


def _alone(part: PlanPart) -> GridBox:
    """Return the box that holds *part* and nothing else."""
    return GridBox(row_of(part.item), part.paycheck, (part,))


def _box_around(part: PlanPart, period_id: int, read_pass: BalanceContext) -> GridBox:
    """Return what the page shows of *part*'s row in a paycheck, or *part* alone.

    Args:
        part: What one plan has in a paycheck.
        period_id: The paycheck of the cell.
        read_pass: The fragment's pass.
    """
    page = None if isinstance(part.item, TransferLeg) else page_cash_flow()
    if page is not None:
        held = boxes_at({BoxKey(row_of(part.item), period_id)}, page, read_pass)
        if held:
            return held[0]
    return _alone(part)


def boxes_at(
    keys: Collection[BoxKey], cash_flow: CashFlowSet, read_pass: BalanceContext,
) -> list[GridBox]:
    """Return those of some boxes that hold anything, read as the page reads them.

    Args:
        keys: The boxes, each in a saved paycheck of the owner's.
        cash_flow: The accounts the page shows.
        read_pass: The owner's read pass.
    """
    rows = {key.row for key in keys}
    calendar = read_pass.calendar()
    items = load_grid_items(
        cash_flow, read_pass,
        [calendar.period_by_id(period_id) for period_id in {key.period_id for key in keys}],
    )
    parts = plan_parts([item for item in items if row_of(item) in rows], read_pass)
    return [box for box in grid_boxes(parts) if box.key in keys]


def render_transaction_cell(
    item: PlanItem, fragment: Fragment | None = None, **extra: Any,
) -> str:
    """Render the cell a press on *item* came from: the box it is in, as it is now.

    **One renderer for a row and a transfer's side** (**ruling#1983**): the transfer
    doors hand it the side :func:`~app.services.transfer_legs.leg_of` builds after the act,
    because the act may have just moved it
    (``routes/transfers/_helpers._render_leg_surface``).

    **What the C key and the palette's Credit do** (task#3114, ruling#3112):
    ``credit_opens_popover``, the map the grid
    page publishes from the same producer
    (``transaction_service.credit_opens_the_popover_by_key``), read off the
    OWNER's accounts (:func:`~app.services.movement_account.owner_accounts`),
    so the fragment a click swaps in stamps what the page stamped.

    Where the element around the cell is drawn too (``wrap_div``), it is named by the
    paycheck the request sent (:func:`box_drawn`).  A cell of another row is
    :func:`render_changed_cells`'s.

    Args:
        item: The row, or the transfer side, pressed.
        fragment: What an answer that draws more than the cell is drawn from
            (:func:`~app.routes._render_helpers.fragment_of`); ``None`` opens the cell's own.
        **extra: Additional keyword arguments forwarded to
            render_template (e.g. ``wrap_div=True``, ``wrap_oob=True``,
            ``conflict=True``, ``error=<message>``).

    Returns:
        Rendered HTML string.

    Raises:
        AmountUnresolvable: From the resolver, for a plan whose rule cannot
            answer.
        BaselineMissingError: The owner has no baseline scenario (ruling R-BW).
    """
    fragment = fragment_of(item) if fragment is None else fragment
    return _draw([box_drawn(fragment)], fragment.read_pass, **extra)


def _draw(drawn: Sequence[DrawnBox], read_pass: BalanceContext, **extra: Any) -> str:
    """Draw some cells of one owner's, with everything the partial reads.

    What each plan is worth, and what the rest of its cell says, is asked once for them
    all.

    Args:
        drawn: The boxes, and the paycheck of each one's cell on the page.
        read_pass: The pass they were read on.
        **extra: :func:`render_transaction_cell`'s, for each.
    """
    if not drawn:
        return ""
    parts = [part for cell in drawn for part in cell.box.parts]
    items = [part.item for part in parts]
    money = money_by_key(items, read_pass.amounts())
    owner = owner_accounts(read_pass.user_id)
    marks = marks_by_part(parts, money, read_pass, display_today())
    context = {
        "credit_opens_popover": credit_opens_the_popover_by_key(items, owner),
        "planned_here": planned_by_part(parts, money),
        "entry_sums": build_entry_sums_dict(parts, money, owner),
        "figure_notes": figure_notes_by_key(items, read_pass),
        "bill_marks": marks,
        "box_sums": sums_by_box([cell.box for cell in drawn], money, marks),
        **extra,
    }
    return "".join(
        render_template(
            "grid/_cell.html", box=cell.box, shown_in=cell.shown_in, **context,
        )
        for cell in drawn
    )


def render_cells_at(
    keys: Collection[BoxKey], cash_flow: CashFlowSet, read_pass: BalanceContext,
) -> str:
    """Render some cells of the grid, each sent to its place by its id.

    For the grid's read that draws again the money set aside for one-time expenses
    (``grid.partials.unplanned_cells``): a change to any of them moves what is left in a
    cell the door that made it knows nothing of.

    Args:
        keys: Which boxes, each in a paycheck the page shows.
        cash_flow: The accounts the page shows.
        read_pass: The read pass.
    """
    return _draw(
        [
            DrawnBox(box, box.paycheck.period_id)
            for box in boxes_at(keys, cash_flow, read_pass)
        ],
        read_pass, wrap_div=True, wrap_oob=True,
    )


def render_changed_cells(
    fragment: Fragment, carried_into: Transaction | None, **extra: Any,
) -> str:
    """Render a changed row's cell, then every cell its budget was carried on to, out of band.

    An envelope Carry Forward Unpaid settled is linked to the next paycheck's
    row, *carried_into*, whose figure is worked out from what the envelope recorded
    (plan step ``balance:X-ax``, **ruling#3973**).  So a door that changes
    that record moves a figure in ANOTHER paycheck's column, which neither its
    own cell nor the ``balanceChanged`` refreshes (the balance row, the
    subtotals) redraw.
    After a ``$30.00`` purchase the projected balance was ``$30.00`` lower over
    a cell still showing the old total, until the page reloaded.

    The whole chain is drawn: a row carried into and then carried on passes the
    change along, and a settled one shows its plan beside what it recorded.

    **The doors that owe it are the grid's doors onto a settled row's record**:
    the purchase list's add, edit and delete
    (``entries._entry_mutation_response``) and the edit card's Save
    (``transactions.mutations._apply_regular_update``), whose Actual box states
    what an envelope with no purchases cost and whose Status sets one back,
    undoing its carry (**ruling#3977**).  Mark Paid on a row
    already paid changes nothing, a delete or a cancel reloads the page, and
    the bank-statement screens draw no grid cell.

    **It does not ask whether the page shows those paychecks.**  htmx drops a
    fragment whose element is not on the page and logs
    ``htmx:oobErrorNoTarget``; nothing else happens.  Working the window out
    again here could answer for other columns than the ones drawn (a page left
    open across a payday), and a cell withheld on that answer is the stale
    figure this exists to prevent.

    Owner's desktop surface only: the markup carries the rows' notes, so the
    caller holds the gate.

    **All on the caller's one read pass.**  Where an item is comes from the
    owner's one list of unpaid items, which each pass lists for itself, so a
    pass a cell would list it again for each (step#6533).

    **It takes the row the carry landed in, not the envelope it came from**,
    because undoing a carry clears the link: asked of the envelope afterwards,
    the one save that moves the next paycheck by the whole carried amount would
    find nothing to draw.  A door that can clear it reads the link before it
    writes.

    Args:
        fragment: What the row a save changed is drawn from
            (:func:`~app.routes._render_helpers.fragment_of`), opened after the commit.
        carried_into: The row its budget was carried into
            (``Transaction.rolled_into``), read before the write where the
            write may clear it and rendered after the commit; ``None`` for a
            row that carried nothing forward.
        **extra: :func:`render_transaction_cell`'s, for the changed row's own cell.

    Returns:
        The rendered cells, the changed row's first and then the nearest paycheck's.

    Raises:
        AmountUnresolvable: As :func:`render_transaction_cell`.
    """
    read_pass = fragment.read_pass
    own = _draw([box_drawn(fragment)], read_pass, **extra)
    further = []
    target = carried_into
    while target is not None:
        # In its own paycheck, never the one the request came from, which is
        # the changed envelope's.
        part = plan_parts([target], read_pass)[0]
        period_id = part.paycheck.period_id
        further.append(DrawnBox(_box_around(part, period_id, read_pass), period_id))
        target = target.rolled_into
    return own + _draw(further, read_pass, wrap_div=True, wrap_oob=True)
