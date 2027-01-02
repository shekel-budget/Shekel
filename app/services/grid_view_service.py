"""
Shekel Budget App -- Grid View Service

Pure template-data producer for the budget grid.  Builds the sorted
row-key sequence (one entry per logical line item: a template-linked
group or a standalone name) and the
``(category_id, template_id, txn_name, period_id) -> [part]``
matching dict that drives every cell render, where a part is what one item
has in that paycheck (:class:`~app.services.plan_parts.PlanPart`, step#6533)
and an item is a
:class:`~app.models.transaction.Transaction` row or, since leaf
``X-bi-6-1`` (ruling **R-BAL87**), a :class:`~app.services.transfer_legs
.TransferLeg` -- one side of a transfer, drawn from the parent rather than
from a shadow row.  Every predicate here asks an item the questions both
shapes answer (``category_id``, ``status_id``, ``is_income``, ``recurs``,
``name``, ``due_date``); :func:`cell_key` is the one
place the two identities are told apart.  Which paycheck to draw one in is
its part's to say and never the item's.

Single source of truth shared by:

  * the owner-facing grid (``app/routes/grid/page.py::index``), which
    consumes the dict from the desktop ``render_row_cells`` and the
    mobile ``render_row_card`` macros in
    ``app/templates/grid/_grid_row_macros.html``;
  * the companion view (``app/routes/companion.py::index``), whose
    ``companion/_paycheck.html`` draws its cards with the same
    ``render_row_card``.

Architecture (per CLAUDE.md "Architecture" and
``docs/coding-standards.md``):

  * No Flask imports.  Takes plain SQLAlchemy collections and the
    ``RowKey`` shape; returns plain ``list[RowKey]`` and ``dict``.  One
    read of the session: :func:`drawn_status` and :func:`drawn_status_of`
    take a status by primary key, from the identity map once loaded (task#3054).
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
from app.services.pay_calendar import DerivedPeriod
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
from app.utils.balance_predicates import is_cancelled

#: A grid item is a :data:`~app.services.transfer_legs.PlanItem`: a plan
#: row, or one side of a transfer read off its parent.  Named here for the
#: signatures below; :func:`~app.services.transfer_legs.cell_key` is the
#: one place the two are told apart for identity.
GridItem = PlanItem


# Lightweight struct for a single row in the budget grid.  Rows of a
# RECURRING definition collapse to one row per (category, template)
# regardless of per-instance name drift; every other item -- a one-off's
# row (a rule-less definition's, ruling **R-BAL34**), a transfer's side --
# collapses to one row per (category, name), so ``template_id`` here is set
# exactly when the row is a recurring definition's.
RowKey = namedtuple("RowKey", [
    "category_id",    # int -- FK to budget.categories
    "template_id",    # int or None -- the RECURRING definition, else None
    "txn_name",       # str -- row label (template name or the txn name)
    "group_name",     # str -- category group for section headers
    "item_name",      # str -- category item (used for sort tiebreaker)
    "display_name",   # str -- label shown in the row <th>
    "category",       # Category -- full ORM object for empty-cell rendering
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
    item, can target the cell that opened it.  The row's twin is
    ``txn-cell-<id>-<paycheck id>``; :func:`cell_dom_id` composes either from
    an item.

    Args:
        transfer_id: The parent's ``budget.transfers.id``.
        account_id: The account the leg is on.
        period_id: The paycheck whose column the cell is in.

    Returns:
        The id of the element around the cell.
    """
    return f"xfer-leg-{transfer_id}-{account_id}-{period_id}"


def cell_dom_id(item: GridItem, period_id: int) -> str:
    """Return the DOM id of *item*'s desktop grid cell in one paycheck.

    ``txn-cell-<id>-<paycheck id>`` for a row and :func:`leg_dom_id` for a leg.
    **By the paycheck as well as the item** (step#6533): one plan can come to
    have something in two paychecks, so the item alone would name two cells.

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
    return f"txn-cell-{item.id}-{period_id}"


def edit_form_id(txn: Transaction) -> str:
    """Return the DOM id of the one form *txn*'s popup is.

    A button of the popup drawn outside the form names it by this, in the popup and in
    what the money set aside's window opens on (``item_window/_unplanned.html``).
    """
    return f"txn-edit-{txn.id}"


def card_dom_id(item: GridItem, prefix: str = "") -> str:
    """Return the DOM id of *item*'s mobile card wrapper.

    ``card-<prefix->-<id>`` for a row and ``card-<prefix->xfer-<transfer
    id>-<account id>`` for a leg, where an empty *prefix* omits its segment
    -- the per-tab namespace ``render_one_card`` has always applied so one
    item can render in two visible tabs.  Composed here so the card macro,
    the action bar's ``hx-target`` and the single-card response agree.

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

    Scans the supplied transactions and collects one row per logical
    line item.  Rows of a RECURRING definition dedupe by
    (category_id, template_id) and take their label from the current
    template name -- this keeps historic instances whose stored ``name``
    predates a template rename from splitting into a second row.
    Every other row dedupes by (category_id, name) and labels itself with
    the instance name.  **The fork is ``recurs``, not the link** (ruling
    **R-BAL34**, plan step ``balance:X-bi-7b``): a one-off carries a
    definition since that family's first leaf, and keyed on the link two
    same-named one-offs -- one grid row with two cells before -- became
    two rows both labelled by the name.  Display is cockpit grammar and
    identity is the correctness layer; the grid keeps the grouping the
    owner had, so a repeated informal one-off stays one row, and a
    one-off renamed at the popover moves to a new row as a link-less
    rename did.  Results are sorted by (group_name, item_name, txn_name)
    for stable alphabetical ordering within each category group.

    The caller controls scope: passing only visible-window transactions
    produces the default compact view (rows only for items active in
    the visible periods), while passing the full projection yields the
    show-all view.  Either way, cell matching in the template is
    unaffected -- it still walks each visible period's own parts.

    Args:
        transactions: iterable of grid items -- Transaction rows, or
            :class:`~app.services.transfer_legs.TransferLeg` values (which
            answer ``recurs`` ``False`` and file under their parent's
            category and label) -- to consider for row-key generation.
            Transactions with a non-null ``template_id`` must have their
            ``template`` relationship loaded (the grid route does this via
            ``selectinload``; the companion route does it via the join in
            ``companion_service.get_visible_transactions``) to avoid
            per-row lazy fetches; the rule ``recurs`` reads rides on the
            template's own joined load.
        categories: list of Category objects, in any order.  Used to map
            category_id -> Category for sort keys and for the empty-cell
            template.
        is_income_section: bool -- True to collect income transactions,
            False for expense transactions.

    Returns:
        list[RowKey] -- one entry per unique transaction row, sorted by
        (group_name, item_name, txn_name).  Deterministic across calls
        with the same data.
    """
    # Index categories by ID for O(1) lookup.
    cat_by_id = {c.id: c for c in categories}

    # Collect unique row keys.  For a recurring definition's rows the key
    # carries template_id (name omitted); for every other row the key
    # carries the instance name (template_id omitted).
    seen = set()
    row_keys: list[RowKey] = []

    for txn in transactions:
        if txn.is_deleted:
            continue

        # Filter by income/expense.
        if is_income_section and not txn.is_income:
            continue
        if not is_income_section and not txn.is_expense:
            continue

        # Look up the category.  Items may have category_id=NULL (a
        # transfer's leg when the user's default "Transfers:
        # Incoming/Outgoing" categories are missing).  These must still
        # appear in the grid -- use a fallback group.
        cat = cat_by_id.get(txn.category_id)
        group_name = cat.group_name if cat else "Uncategorized"
        item_name = cat.item_name if cat else ""

        if txn.recurs:
            # A recurring definition's row: collapse all instances into
            # one row labelled with the definition's current name.  A row
            # that ``recurs`` has loaded its template, so there is no
            # fallback to the instance name here.
            label = txn.template.name
            key = (txn.category_id, txn.template_id, None)
        else:
            label = txn.name
            key = (txn.category_id, None, txn.name)

        if key not in seen:
            seen.add(key)
            row_keys.append(RowKey(
                category_id=txn.category_id,
                template_id=key[1],
                txn_name=label,
                group_name=group_name,
                item_name=item_name,
                display_name=_short_display_name(label),
                category=cat,
            ))

    # Sort by (group_name, item_name, txn_name) for deterministic ordering.
    row_keys.sort(key=lambda rk: (rk.group_name, rk.item_name, rk.txn_name))

    return row_keys


def _match_row_in_period(
    rk: RowKey,
    period: DerivedPeriod,
    parts_by_period: dict[int | None, list[PlanPart]],
    is_income_section: bool,
) -> list[PlanPart]:
    """Return what the items matching ``rk`` have in ``period``.

    Inner half of :func:`build_matched_by_row_period`, lifted to its
    own function so the outer cross-product loop stays flat (pylint
    ``too-many-nested-blocks``) and so the per-cell predicate is
    individually testable without instantiating the full row-key set.
    See :func:`build_matched_by_row_period` for the predicate
    semantics.

    **The two arms exclude each other's rows** (ruling **R-BAL34**): a
    recurring definition's row is matched by its template alone, and a
    name row is matched by name among the rows that do NOT recur.  The
    predicate used to compare by NAME whenever EITHER side was link-less,
    so a one-off sharing ``(category_id, name)`` with a recurring
    definition was drawn into that definition's row AND its own, and the
    definition's generated rows into the one-off's -- six cells on the
    2026-09-12 production restore (``from_scratch_architecture.md`` 10.4,
    trace 5: one-off 2584 Mother's Day against template 24, one-off 2581
    Homeschool Curriculum against template 21).

    **A live item comes before a cancelled one**, because a key pressed on
    the cell, and the command palette, take the cell's first item.
    """
    matched: list[PlanPart] = []
    for part in parts_by_period.get(period.period_id, []):
        txn = part.item
        if txn.category_id != rk.category_id:
            continue
        if is_income_section and not txn.is_income:
            continue
        if not is_income_section and not txn.is_expense:
            continue
        if txn.is_deleted:
            continue
        if rk.template_id is not None:
            if txn.template_id != rk.template_id:
                continue
        elif txn.recurs or txn.name != rk.txn_name:
            continue
        matched.append(part)
    # A stable sort: each half keeps the order it was loaded in.
    matched.sort(key=lambda part: is_cancelled(part.item))
    return matched


def build_matched_by_row_period(
    income_row_keys: list[RowKey],
    expense_row_keys: list[RowKey],
    periods: Iterable[DerivedPeriod],
    parts: Iterable[PlanPart],
) -> dict[tuple[int, int | None, str, int], list[PlanPart]]:
    """Pre-compute the (row_key, period) -> matched parts dict.

    Single source of truth for the grid's matching predicate: for each
    row key and each visible period, find what belongs
    in that cell.  **An item is drawn in each paycheck it has a part in**
    (step#6533, :func:`~app.services.plan_parts.plan_parts`), never in the
    one its row names.  The Jinja grid templates (``grid.html`` and
    ``_mobile_grid.html``) previously hand-rolled this match in four
    duplicated blocks; the macros introduced in mobile-first v3 plan
    Commit 1 and the templates wired in Commits 3 and 4 consume this
    dict instead, so the predicate is defined once.

    Predicate (mirrors the Jinja loops at ``grid.html`` lines 158-173
    and 234-246 text-for-text):

    1. ``txn.category_id == rk.category_id``.
    2. Income section -> ``txn.is_income``; expense section ->
       ``txn.is_expense``.  Row keys are already partitioned by
       income/expense at ``build_row_keys`` time, but this redundant
       per-txn guard preserves the Jinja predicate verbatim.
    3. ``not txn.is_deleted``.
    4. A row key carrying a ``template_id`` (a recurring definition's
       row) matches by template id; a name row matches by name among the
       rows that do not recur (ruling **R-BAL34**; see
       :func:`_match_row_in_period`).

    Args:
        income_row_keys: row keys for the income section, in
            row-render order.
        expense_row_keys: row keys for the expense section, in
            row-render order.
        periods: iterable of :class:`~app.services.pay_calendar.DerivedPeriod`
            values -- the visible cells to render.  **The owner's own
            calendar answers them since plan step C2-f2b**, where they were
            ORM ``PayPeriod`` rows read out of the table by
            ``pay_period_service``; only ``period_id`` is read, and it is
            the same ``budget.pay_periods.id`` a part's paycheck carries.  A
            PROJECTED period (``period_id`` ``None``) matches nothing here:
            every part is in a saved one.
        parts: What the items to draw have in each paycheck, the items
            already filtered for user / account / scenario / soft-delete.
            The function groups these by paycheck internally so the caller
            does not need to.

    Returns:
        ``dict[(category_id, template_id, txn_name, period_id),
        list[PlanPart]]``.  Keys are 4-tuples uniquely identifying
        the (row, period) cell; values are non-empty lists of parts in
        insertion order, the live items' before the cancelled.  Cells with
        nothing in them are omitted (the macro callers default to ``[]``
        via ``dict.get``).
    """
    # Grouped by paycheck once so the inner predicate only iterates the
    # period-relevant subset.
    parts_by_period: dict[int | None, list[PlanPart]] = {}
    for part in parts:
        parts_by_period.setdefault(part.paycheck.period_id, []).append(part)

    matched_by_row_period: dict[
        tuple[int, int | None, str, int], list[PlanPart]
    ] = {}
    for row_keys, is_income_section in (
        (income_row_keys, True),
        (expense_row_keys, False),
    ):
        for rk in row_keys:
            for period in periods:
                matched = _match_row_in_period(
                    rk, period, parts_by_period, is_income_section,
                )
                if matched:
                    matched_by_row_period[(
                        rk.category_id,
                        rk.template_id,
                        rk.txn_name,
                        period.period_id,
                    )] = matched
    return matched_by_row_period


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
