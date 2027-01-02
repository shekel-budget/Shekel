"""
Shekel Budget App -- Grid View Service

Pure template-data producer for the budget grid: which row a plan is drawn in
(:func:`row_of`), the rows of a page in order (:func:`build_row_keys`), and what a
cell or a card is called on the page and says of the plan in it.  What a row holds in
one paycheck is a box (:mod:`app.services.grid_box`), filled by the same
:func:`row_of`, so a plan is never in a row the page does not list it under.

A plan is a :class:`~app.models.transaction.Transaction` row or, since leaf
``X-bi-6-1`` (ruling **R-BAL87**), a :class:`~app.services.transfer_legs
.TransferLeg` -- one side of a transfer, drawn from the parent rather than
from a shadow row.  Which paycheck to draw one in is
its part's to say (:class:`~app.services.plan_parts.PlanPart`, step#6533) and never
the plan's.

Single source of truth shared by the owner's grid
(``app/routes/grid/page.py::index``) and the companion's page
(``app/routes/companion.py::index``), whose rows are drawn by the same macros
(``app/templates/grid/_grid_row_macros.html``).

Architecture (per CLAUDE.md "Architecture" and
``docs/coding-standards.md``):

  * No Flask imports.  Takes plain SQLAlchemy collections and returns plain
    values.  One read of the session: :func:`drawn_status` and
    :func:`drawn_status_of` take a status by primary key, from the identity map
    once loaded (task#3054).
    :func:`draws_blank` asks an item's definition what works its amount out,
    which pricing the row has already loaded: ``GET /grid`` issued
    156 statements with it and without it, four rows of tax returns
    among what it was asked of (measured 2026-12-30, step#7648).
  * No monetary arithmetic.  Status / category / income-vs-expense
    filtering only; every displayed dollar amount still flows through
    ``balance_resolver`` per mobile-first v3 plan Section 1 rule 2.
  * **A cancelled item keeps its cell and its row** (ruling#6683,
    ruling#6684): it counts for nothing, and its cell, or its card on a
    phone, is where its owner opens it to undo the cancel.  A surface that opens no card
    leaves cancelled items out of what it hands here
    (``routes/grid/_rows._build_plan_view``,
    ``companion_service._visible_rows``).
"""

from collections import namedtuple
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import NamedTuple

from app.extensions import db
from app.models.category import Category
from app.models.ref import Status
from app.models.transaction import Transaction
from app.services.cash_ledger import (
    AmountRule,
    amount_rule,
    is_card_payment_definition,
)
from app.services.nothing_to_pay import has_nothing_to_pay
from app.services.plan_parts import PlanPart
from app.services.row_valuation import settled_figure
from app.services.status_seam import settled_on_a_card
from app.services.transaction_service import settled_status_id
from app.services.transfer_legs import (
    TRANSFER_FROM_PREFIX,
    TRANSFER_TO_PREFIX,
    PlanItem,
    TransferLeg,
    parent_of,
)

#: A grid item is a :data:`~app.services.transfer_legs.PlanItem`: a plan
#: row, or one side of a transfer read off its parent.  Named here for the
#: signatures below; :func:`~app.services.transfer_legs.cell_key` is the
#: one place the two are told apart for identity.
GridItem = PlanItem


class GridRow(NamedTuple):
    """Which row of the grid a plan is drawn in (:func:`row_of`).

    **A row is one item, under the category and in the section each plan is filed in**
    (step#6532): one name is one item, so what the item holds stands in one row whatever
    each purchase was called.  The category and the section are the plan's own, since a paid
    plan of a repeating item keeps those it was paid under when its item is filed again.

    Attributes:
        is_income: Whether it is among the money in.
        category_id: The category it is under; ``None`` for a transfer's side whose owner
            has no category for it.
        item_id: The item, ``budget.transaction_templates.id``; ``None`` for a transfer's
            side.
        name: A transfer's side's label, which stands in for the item it has none of;
            ``None`` for an item's row.
    """

    is_income: bool
    category_id: int | None
    item_id: int | None
    name: str | None


def row_of(plan: PlanItem) -> GridRow:
    """Return the row *plan* is drawn in.

    Args:
        plan: A row or one side of a transfer.
    """
    if isinstance(plan, TransferLeg):
        return GridRow(plan.is_income, plan.category_id, None, plan.name)
    return GridRow(plan.is_income, plan.category_id, plan.template_id, None)


# What a page lists of one row of the grid.
RowKey = namedtuple("RowKey", [
    "row",            # GridRow -- which row it is
    "label",          # str -- the item's name, or a transfer side's
    "group_name",     # str -- category group for section headers
    "item_name",      # str -- category item (used for sort tiebreaker)
    "display_name",   # str -- label shown in the row <th>
    "item",           # TransactionTemplate | None -- the item; None for a transfer side
])


def _short_display_name(name: str) -> str:
    """Strip a transfer leg's prefix from its name for the row header.

    A transfer's leg is labelled "Transfer to X" / "Transfer from X"
    (:func:`~app.services.transfer_legs.leg_label`, whose two prefixes are
    read here rather than re-spelled).
    The grid cell already shows a transfer icon, so the prefix
    is visual noise in the row label.  Strip it to show only the meaningful
    part.
    """
    lower = name.lower()
    if lower.startswith(TRANSFER_TO_PREFIX.lower()):
        return name[len(TRANSFER_TO_PREFIX):]
    if lower.startswith(TRANSFER_FROM_PREFIX.lower()):
        return name[len(TRANSFER_FROM_PREFIX):]
    return name


def leg_dom_id(transfer_id: int, account_id: int, period_id: int) -> str:
    """Return the DOM id of a transfer leg's grid cell in one paycheck.

    ``xfer-leg-<transfer id>-<account id>-<paycheck id>``: the leg's
    :func:`cell_key` and the paycheck, spelled as an element id, so the
    transfer's popup, which holds the transfer and the leg's account and no
    item, can target the cell that opened it.  :func:`cell_dom_id` composes either
    shape's from an item.

    Args:
        transfer_id: The parent's ``budget.transfers.id``.
        account_id: The account the leg is on.
        period_id: The paycheck whose column the cell is in.

    Returns:
        The id of the element around the cell.
    """
    return f"xfer-leg-{transfer_id}-{account_id}-{period_id}"


def cell_dom_id(item: GridItem, period_id: int) -> str:
    """Return the DOM id of the table's cell *item* is drawn in, in one paycheck.

    ``txn-cell-<its row>-<paycheck id>`` for a row and :func:`leg_dom_id` for a leg.
    **By the row and the paycheck, and not by the plan** (step#6532): a cell holds all its
    row has in that paycheck, so it keeps its name whichever purchase is pressed, added or
    deleted.

    Asked where the element around a cell is drawn (``grid/_transaction_cell.html``)
    and by a popup, which targets the cell that opened it from outside the table.
    What is drawn inside a cell, and every script, finds that element by where
    it stands, so no second spelling of the name exists to part from this one.

    Args:
        item: A row or a leg.
        period_id: The paycheck whose column the cell is in.

    Returns:
        The id of the element around the cell.
    """
    if isinstance(item, TransferLeg):
        return leg_dom_id(item.transfer.id, item.account_id, period_id)
    return f"txn-cell-{_row_dom_name(item)}-{period_id}"


def _row_dom_name(txn: Transaction) -> str:
    """Return *txn*'s :func:`row_of` as the part of an element's id that names it."""
    row = row_of(txn)
    return f"{'in' if row.is_income else 'out'}-{row.category_id or 0}-{row.item_id}"


def edit_form_id(txn: Transaction) -> str:
    """Return the DOM id of the one form *txn*'s popup is.

    A button of the popup drawn outside the form names it by this, in the popup and in
    what the money set aside's window opens on (``item_window/_unplanned.html``).
    """
    return f"txn-edit-{txn.id}"


def box_card_dom_id(item: GridItem, prefix: str = "") -> str:
    """Return the DOM id of the phone row *item* is drawn in: the owner's, or a companion's of
    several (ruling#8074).

    ``card-<prefix->-<its row>`` for a row, named as the table's cell is
    (:func:`cell_dom_id`), and :func:`card_dom_id` for a leg.  A phone shows one paycheck,
    so the row alone names it.

    Args:
        item: A row or a leg.
        prefix: The tab namespace (``"tp"`` for This Period), or ``""``.
    """
    if isinstance(item, TransferLeg):
        return card_dom_id(item, prefix)
    return f"card-{prefix}-{_row_dom_name(item)}" if prefix else f"card-{_row_dom_name(item)}"


def card_dom_id(item: GridItem, prefix: str = "") -> str:
    """Return the DOM id of *item*'s own card: a transfer side's, or one on a companion's page,
    where it is one line of a row of several.

    ``card-<prefix->-<id>`` for a row and ``card-<prefix->xfer-<transfer
    id>-<account id>`` for a leg, where an empty *prefix* omits its segment
    -- the per-tab namespace ``render_one_card`` has always applied so one
    item can render in two visible tabs.  Composed here so the card macro,
    the action bar's ``hx-target`` and the single-card response agree.  The owner's row
    holds all its row has in the paycheck (:func:`box_card_dom_id`).

    Args:
        item: A row or a leg.
        prefix: The tab namespace (``"tp"`` for This Period), or ``""``.

    Returns:
        The wrapper id.
    """
    if isinstance(item, TransferLeg):
        namespace = f"{prefix}-" if prefix else ""
        return f"card-{namespace}xfer-{item.transfer.id}-{item.account_id}"
    return row_card_dom_id(item.id, prefix)


#: What a row Paid on a credit card is drawn as.  A label and no status: no
#: row holds it and ``ref.statuses`` has none (ruling#5810).
CREDIT_LABEL = "Credit"


@dataclass(frozen=True)
class DrawnStatus:
    """What the screen shows of an item's status (:func:`drawn_status`).

    Attributes:
        name: The word its labels and the popover's context line say: the
            stored status's, or :data:`CREDIT_LABEL` for a row on a card.
        is_settled: Whether it carries the Paid tick.  ``False`` for a row on
            a card, which is stored Paid and draws CC in the tick's place
            (finding#3063).
        on_card: Whether it is a row Paid on a credit card: the CC badge, the
            credit chip.
    """

    name: str
    is_settled: bool
    on_card: bool


def drawn_status_of(part: PlanPart) -> DrawnStatus | None:
    """Return what the screen shows of the status of what an item has in one paycheck.

    The item's own (:func:`drawn_status`), but where some of it was paid here and the rest
    still waits in another paycheck: **that part is Paid**, or Received, as the money itself
    is (a Decision on step#6537).  $60.00 of groceries bought from the paycheck before carries
    the tick there, with the other $340.00 still to spend in this one.

    Args:
        part: What the item has in the paycheck its cell or its card is in.

    Returns:
        The :class:`DrawnStatus`; ``None`` as :func:`drawn_status` answers it.
    """
    if part.is_own or settled_figure(parent_of(part.item)) is not None:
        return drawn_status(part.item)
    paid = db.session.get(Status, settled_status_id(part.item))
    return DrawnStatus(name=paid.name, is_settled=paid.is_settled, on_card=False)


def drawn_status(item: GridItem) -> DrawnStatus | None:
    """Return what the screen shows of *item*'s status: Credit when it is on a card.

    **The one answer to "what status does the owner see"** of an item (task#3054), a
    Jinja global of the same name: the word on its page, and the analytics calendar's
    entries (:mod:`~app.services.calendar_day_flows`).  A cell or a card, which draws
    what the item has in ONE paycheck, asks :func:`drawn_status_of`.

    **Worked out from two stored facts** (ruling#5810): the row is Paid and
    its payment's account is a card (``status_seam.settled_on_a_card``).
    Every other item is drawn as it is stored.  A transfer LEG is its
    transfer's status, never Credit, since the Credit press takes a row.

    The one session read here: a row's status by primary key.  It is joined
    onto the row when it loads, so the identity map answers without a query,
    and the column rather than the ``status`` relationship is read, which a
    status written earlier in the transaction leaves behind.

    Args:
        item: A row or a leg, with a row's purchases loaded or loadable.

    Returns:
        The :class:`DrawnStatus`; ``None`` only for a status id no
        ``ref.statuses`` row holds.
    """
    if isinstance(item, TransferLeg):
        stored = item.status
    elif settled_on_a_card(item):
        return DrawnStatus(name=CREDIT_LABEL, is_settled=False, on_card=True)
    else:
        stored = db.session.get(Status, item.status_id)
    if stored is None:
        return None
    return DrawnStatus(
        name=stored.name, is_settled=stored.is_settled, on_card=False,
    )


def draws_blank(item: GridItem, shown: Decimal) -> bool:
    """Return whether *item*'s cell draws no figure: a payoff with nothing to pay, or a tax
    return's row with nothing to count.

    Every card has one payment, a payoff row each payday made with the card,
    blank when nothing is owed (the card's amendment of 2026-11-05,
    task#3698).  So a paycheck where the card owes nothing draws no ``$0``,
    where every paycheck drew one before.  True for a transfer side with
    nothing to pay (:func:`~app.services.nothing_to_pay.has_nothing_to_pay`)
    whose definition is the card's worked-out payment
    (:func:`~app.services.cash_ledger.is_card_payment_definition`).  The grid
    cell, the mobile card and the Plan row ask it, each drawing the figure a
    screen reader still reads and the click the cell still takes.

    **And a tax return's row that comes to nothing** (a Decision on
    step#7648).  A return has two rows a year, the refund and the tax owed, and
    one of them is always ``$0.00``; so are both where the year is not worked
    out yet, which the cell says in a note
    (:func:`~app.services.figure_notes.figure_notes_by_key`) and draws no figure
    for, there being none.  One its owner typed ``$0.00`` on prints it.

    **Those two alone, where a list of what is due leaves out every
    item with nothing to pay** (ruling#7018): the grid keeps each one's cell,
    and every other zero prints, a ``$0.00`` bill's (finding N-344) and an
    empty envelope's.  A ``$0.00`` one of either marked Paid is a record of
    paying nothing, and prints its zero too.

    Args:
        item: A row or a leg.
        shown: The figure the cell shows: what it recorded, else its plan.

    Returns:
        ``True`` when the cell draws no figure.
    """
    if not has_nothing_to_pay(item, shown):
        return False
    if isinstance(item, TransferLeg):
        return is_card_payment_definition(item.transfer.template)
    return amount_rule(item) is AmountRule.TAX_RETURN


def row_card_dom_id(row_id: int, prefix: str = "") -> str:
    """Return the DOM id of a ROW's mobile card wrapper, from its id alone.

    :func:`card_dom_id`'s row arm, the way :func:`leg_dom_id` is
    :func:`cell_dom_id`'s leg arm: a caller holding no item can still target
    the card that asked.  That caller is the Mark Paid route answering a row
    that is GONE (plan step ``credit_card:CC-5-4a-4``, rulings **R-CC101** and
    **R-CC104**): a one-off row's delete removes it from the table, so only
    the id in the URL is left to name the card the refusal swaps into.

    Args:
        row_id: The row's ``budget.transactions.id``.
        prefix: The tab namespace (``"tp"`` for This Period), or ``""``.

    Returns:
        The wrapper id: ``card-<prefix->-<id>``, the empty prefix omitting
        its segment.
    """
    namespace = f"{prefix}-" if prefix else ""
    return f"card-{namespace}{row_id}"


def build_row_keys(
    transactions: Iterable[GridItem],
    categories: Iterable[Category],
    is_income_section: bool,
) -> list[RowKey]:
    """Build a deterministic, sorted list of RowKeys for the grid.

    One entry for each row the items fill (:func:`row_of`), labelled by the item's own
    name whoever wrote each plan of it, or a transfer side's.

    The caller controls scope: passing only visible-window transactions
    produces the default compact view (rows only for items active in
    the visible periods), while passing the full projection yields the
    show-all view.  Either way, cell matching in the template is
    unaffected -- it still walks each visible period's own parts.

    Args:
        transactions: iterable of grid items -- Transaction rows, or
            :class:`~app.services.transfer_legs.TransferLeg` values -- to
            consider for row-key generation.  A row's ``template`` must be
            loaded (the grid's loader joins it, and so does
            ``companion_service.get_visible_transactions``) to avoid a fetch
            for each.
        categories: list of Category objects, in any order.  Used to map
            category_id -> Category for the headings and the sort keys.
        is_income_section: bool -- True to collect income transactions,
            False for expense transactions.

    Returns:
        list[RowKey] -- one entry per row, sorted by (group_name, item_name,
        label), two items of one name on two accounts by their ids.
        Deterministic across calls with the same data.
    """
    # Index categories by ID for O(1) lookup.
    cat_by_id = {c.id: c for c in categories}

    row_keys: dict[GridRow, RowKey] = {}

    for txn in transactions:
        if txn.is_deleted:
            continue

        row = row_of(txn)
        if row.is_income is not is_income_section or row in row_keys:
            continue

        # Look up the category.  Items may have category_id=NULL (a
        # transfer's leg when the user's default "Transfers:
        # Incoming/Outgoing" categories are missing).  These must still
        # appear in the grid -- use a fallback group.
        cat = cat_by_id.get(row.category_id)
        label = txn.template.name if row.name is None else row.name
        row_keys[row] = RowKey(
            row=row,
            label=label,
            group_name=cat.group_name if cat else "Uncategorized",
            item_name=cat.item_name if cat else "",
            display_name=_short_display_name(label),
            item=txn.template if row.name is None else None,
        )

    return sorted(
        row_keys.values(),
        key=lambda rk: (rk.group_name, rk.item_name, rk.label, rk.row.item_id or 0),
    )


def due_caption(part: PlanPart) -> date | None:
    """Return the due date *part*'s cell says, or ``None`` where it says none.

    An item's due date is worth a line only when the money is owed on a day other
    than the paycheck's own payday; where the two coincide it says nothing new and
    the cell stays quiet.  Asked against the payday of the paycheck the part is IN
    (step#6533), which is the column the cell stands in.

    **Decided here and drawn by the cell** (pay-calendar plan step C4-a-1), a Jinja
    global as :func:`drawn_status` and :func:`draws_blank` are.  The template compared
    ``t.due_date`` with ``t.pay_period.start_date`` until that step, a lazy load
    issued from inside the render for each paycheck drawn; and until step#6533 each
    page published a map of the answers, off a map of the paydays, because an item
    does not carry its paycheck.  A part does, so there is nothing for a page to
    forget to publish.

    Args:
        part: What one item has in the paycheck its cell is in.

    Returns:
        The item's due date where it is not the paycheck's payday; ``None`` where it
        is, and for an undated transfer.
    """
    due = part.item.due_date
    return None if due == part.paycheck.start_date else due
