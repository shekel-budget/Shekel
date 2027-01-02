"""
Shekel Budget App -- Shared Transaction-Cell Render Helper

The cross-blueprint home for rendering a plan item's grid cell -- a row's,
or a transfer side's.  Every HTMX response that re-renders a cell -- the
transaction CRUD and status routes, the transfer doors answering a side's
cell, and the entries CRUD routes' out-of-band cell refresh -- must ship
the same context (notably ``entry_sums`` and ``budgets``, which drive
the amount display and the envelope progress), so the render has exactly one
definition with a public name instead of a module-private helper imported across
blueprint packages.  Follows the package-level shared-helper convention
of ``app/routes/_commit_helpers.py``.
"""

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, NamedTuple
from urllib.parse import parse_qsl, urlsplit

from flask import render_template, request
from flask_login import current_user
from werkzeug.datastructures import MultiDict

from app.enums import SettledDayBasisEnum
from app.exceptions import NotFoundError
from app.models.account import Account
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import (
    AmountBasis,
    amounts_by_key,
    money_by_key,
    settled_amounts_by_key,
)
from app.services.account_resolver import resolve_cash_flow_set
from app.services.cash_flow_set import CashFlowSet, draws_with_its_money
from app.services.money_moved import shares_in_hand
from app.services.movement_account import owner_accounts
from app.services.entry_service import build_entry_sums_dict
from app.services.figure_notes import figure_notes_by_key
from app.services.hand_paid_bills import marks_by_part
from app.services.row_valuation import settled_figure
from app.services.settle_day import SettleDay, settle_day_of
from app.services.plan_parts import (
    PlanPart,
    Standing,
    plan_parts,
    planned_by_part,
)
from app.services.planned_and_spent import PlannedAndSpent, planned_amounts
from app.services.transaction_service import (
    credit_opens_the_popover_by_key,
)
from app.services.transfer_legs import (
    PlanItem,
    cell_key,
    held_records,
    item_of,
    parent_of,
    preload_side_records,
    side_legs,
)
from app.utils.dates import display_today
from app.utils.digit_strings import integer_arg, parse_row_id


@dataclass(frozen=True)
class RenderAmounts:
    """The TWO amounts of ONE item its popover publishes: what it IS and what it DID.

    A row is a PLAN until its money moves and a RECORD of what moved once it has
    (plan step **X-au-c3**), and a screen shows the record where there is one and
    the plan otherwise.  Both are needed to draw one popover, so they are
    resolved by ONE call and travel together -- a caller cannot take the budget
    and forget the settlement.  They are the WHOLE plan's; a cell and a card draw
    what the plan has in one paycheck (:func:`what_is_drawn`).

    **That pairing is a defect fixed rather than a convenience.**  An adversarial
    review of plan step X-au-c2b found the display rule written twice and
    differently, because each surface assembled its own context: the grid laid
    the seam's override map over the resolved one while every HTMX fragment
    published the resolved map ALONE under the same key, so one row showed two
    figures on two surfaces the same click opened.  Two independently-passed maps
    are the same shape of mistake one map further on.

    **One dataclass for a row and a transfer side** (**ruling#1983**,
    "price the parent, draw the side"): each map is keyed by the item's
    :func:`~app.services.transfer_legs.cell_key` -- a row's id, a side's
    ``(transfer id, account id)`` -- and valued by its parent, exactly as the
    grid page keys its prices.

    Attributes:
        money: ``{cell_key: what the item was to cost and what was used of it}`` --
            :func:`~app.services.cash_ledger.money_by_key`.  :attr:`budgets` is what its
            amount IS, read off it.
        settled: ``{cell_key: what its money DID}``, ``None`` per item that
            has not settled --
            :func:`~app.services.cash_ledger.settled_amounts_by_key`.  It read a TOTAL twin
            (``recorded_amounts_by_id``) through ``X-bi-4a``, whose one
            difference was ``None`` for a settled row that RECORDED NOTHING --
            a legacy shape (finding **N-181**) this popover's Actual box
            existed to repair, and one the counting map refused; a settled
            row's record is the sum of its entries since plan step
            ``balance:X-bi-4b-1`` (ruling **R-BAL80**), so such a row is the
            ``$0.00`` record (ruling **R-BAL82**), the box shows ``0.00``, and
            typing the real figure is still the repair.
    """

    money: "dict[int | tuple[int, int], PlannedAndSpent]"
    settled: "dict[int | tuple[int, int], Decimal | None]"

    @property
    def budgets(self) -> "dict[int | tuple[int, int], Decimal]":
        """``{cell_key: what the item's amount IS}``."""
        return planned_amounts(self.money)


def fragment_basis(item: PlanItem) -> AmountBasis:
    """Return the basis ONE fragment's item is priced against.

    A read pass's, opened here for the item's parent's owner
    (:func:`fragment_pass`).  Asked by a fragment that
    prices its item under more than one question (the quick edit: what the
    row is worth, and what its own figure is), so one request derives one
    basis.  A render that reads more than its item opens the pass itself and
    asks :func:`amounts_against` for that pass's basis (the full-edit popover,
    whose left-in-credit line reads the card's balance, task#3095).

    Args:
        item: The row or transfer side the fragment renders.

    Returns:
        The pass's :class:`AmountBasis`, pricing the owner's baseline scenario.

    Raises:
        BaselineMissingError: The owner has no baseline scenario (ruling R-BW).
    """
    # **A SETTLED salary row now costs a projection here, and it did not
    # before** (plan step balance:X-au-d, named by that step's adversarial
    # review rather than found later).  Such a row used to resolve through
    # amount rule 1 -- a column read -- and the read-time repair returned early
    # on ``is_projected``; it DECLARES its definition now, so rendering one
    # fragment runs ``paycheck_calculator.project_salary`` over the owner's
    # whole pay-period set.  Measured on the 2026-09-02 production clone: 8
    # statements, and one basis, for one row.
    #
    # It opens its own read pass: this is the one-row render path, reached by
    # an HTMX swap that loaded nothing else.  It needs a pass rather than a
    # bare basis because a card's worked-out payment is priced off the pass's
    # fold (task#2859), and it is opened here, after whatever the door wrote,
    # so it reads that write.  A pass-shaped caller
    # (the grid, the fold, the reconcile panel) already builds one basis for
    # everything it loaded, which is what findings N-228 / N-268 / N-309 are
    # about; this is the shape those findings do not cover and the cost is one
    # derivation rather than one per row.
    return fragment_pass(item).amounts()


def fragment_pass(item: PlanItem) -> BalanceContext:
    """Open the read pass ONE fragment's item is drawn from (:func:`fragment_basis`).

    Asked on its own by a fragment that draws more than the item's amounts: the
    grid's cell, the phone's card and an envelope's purchase list, which draw what
    the item has in a paycheck (:func:`what_is_drawn`), and the marker on a figure,
    worked out from what this pass priced it from
    (:func:`~app.services.figure_notes.figure_notes_by_key`).

    **Opened for the PARENT's owner**: for a row its own column
    (``fk_transactions_owner_account`` holds its owner equal to its account's), for a
    transfer's side its transfer's, which is what makes the pass right for the item
    whichever door called (**ruling#1983**).  **Its scenario is the owner's
    baseline**, so a row of another refuses (``resolve_transaction_amount``), as the
    pages that draw these cells load no other; nothing writes such a row in Phase 1.
    """
    return BalanceContext.build(parent_of(item).user_id)


class CellShown(NamedTuple):
    """One item's cell or card, as the page holding it was drawn.

    Attributes:
        shown_in: Its paycheck's id.
        divided: Whether the item had another beside it
            (:attr:`~app.services.plan_parts.PlanPart.is_divided`).
    """

    shown_in: int
    divided: bool


def _cell_asked(read_pass: BalanceContext) -> CellShown | None:
    """Return the cell or card this request came from, or ``None``.

    ``shown_in`` and ``divided``, which the element around every cell and card, and a
    popup they open, sends with each request made inside it (``says_its_paycheck`` in
    ``grid/_grid_row_macros.html``), so no form lists them and no press leaves them out
    (step#6533).  ``None`` where nothing sent one, as another page's press does not,
    and where what was sent is no saved paycheck of the owner's.

    Args:
        read_pass: The fragment's pass (:func:`fragment_pass`): the item's owner's.
    """
    sent = parse_row_id(request.values.get("shown_in"))
    paycheck = read_pass.calendar().period_by_id(sent)
    if paycheck is None:
        return None
    return CellShown(paycheck.period_id, "divided" in request.values)


class Drawn(NamedTuple):
    """What one fragment draws of an item, and the cell or card on the page it draws.

    Attributes:
        part: What the item has in one paycheck.
        shown_in: The paycheck of that cell or card, which the element around it says
            again (``says_its_paycheck``).  Not *part*'s own where the item was moved in
            another tab since the page was drawn: the page still holds the old cell, and
            one that said the new paycheck would send the next press to a cell the page
            does not hold.
    """

    part: PlanPart
    shown_in: int


class Fragment(NamedTuple):
    """What ONE answer about one item is drawn from, opened once for all of it.

    Attributes:
        read_pass: The answer's pass (:func:`fragment_pass`), opened after whatever the
            door wrote.
        standing: Where the item stands on it, seen from the cell or card the request
            came from.
    """

    read_pass: BalanceContext
    standing: Standing


def fragment_of(item: PlanItem, read_pass: BalanceContext | None = None) -> Fragment:
    """Return what an answer about *item* is drawn from: its pass, and where it stands.

    Args:
        item: The row or transfer side.
        read_pass: The pass of an answer that has opened one; ``None`` opens it here.
    """
    read_pass = fragment_pass(item) if read_pass is None else read_pass
    cell = _cell_asked(read_pass)
    return Fragment(read_pass, Standing(
        tuple(plan_parts([item], read_pass)),
        cell_in=None if cell is None else cell.shown_in,
        was_divided=cell is not None and cell.divided,
    ))


def what_is_drawn(standing: Standing) -> Drawn:
    """Return what ONE fragment draws of an item, and for which cell or card.

    What the item has in the paycheck of the cell or card the request came from
    (:func:`_cell_asked`).  Where it has nothing there, or none was sent, its own
    (:func:`~app.services.plan_parts.plan_parts`, the function the pages draw it by): the
    paycheck it is unpaid in, else the one what is left of it stands in.  A press that
    leaves nothing there has the page loaded again (:func:`refresh_after`).

    Args:
        standing: Where the item stands (:func:`fragment_of`).
    """
    part = standing.here or standing.parts[0]
    return Drawn(
        part, part.paycheck.period_id if standing.cell_in is None else standing.cell_in,
    )


def cell_shown(item: PlanItem, read_pass: BalanceContext) -> CellShown:
    """Return the cell *item*'s popup was opened from.

    The one sent, whether or not the item still has anything there: the popup's Save
    lands in the cell that opened it, on a page that may be older than a move made in
    another tab.  Where none was sent, the cell of its own paycheck.

    Args:
        item: The row or transfer side the popup is for.
        read_pass: The popup's pass.
    """
    asked = _cell_asked(read_pass)
    if asked is not None:
        return asked
    own = plan_parts([item], read_pass)[0]
    return CellShown(own.paycheck.period_id, own.is_divided)


def amounts_against(item: PlanItem, basis: AmountBasis) -> RenderAmounts:
    """Return both amount maps for ONE item, a row or a transfer side.

    For the popover, whose Actual box posts back what the item's money DID and whose
    plan box what its amount IS.  Every template that shows a row's amount reads this
    map rather than ``txn.estimated_amount``, because under the amount model a derived
    row stores nothing in that column and the box would render an empty string where a
    figure belongs: an absent map raises where a missing scalar renders ``value=""`` in
    silence.

    **It answers by the same rule the pages do**
    (:func:`~app.services.cash_ledger.amounts_by_key`).  An adversarial review found
    that rule written twice and differently: the grid merged the seam's override map
    over its resolved one while every fragment published the resolved map ALONE, so a
    drifted salary row showed its live net on the grid and its stale column in the
    quick-edit box the same click opened -- and that box is what a save posts back from.

    **One call answers both** (plan step X-au-c3): a row that has settled shows what it
    RECORDED, so a surface publishing the budget alone would show the plan for a row
    whose money has already moved.

    Args:
        item: The row or transfer side the fragment renders.
        basis: The item's own (:func:`fragment_basis`), or that of the read
            pass the render already holds for the item's owner.

    Returns:
        A :class:`RenderAmounts`, one entry per map.

    Raises:
        AmountUnresolvable: From the resolver, for a parent whose rule cannot
            answer.
        BaselineMissingError: The owner has no baseline scenario (ruling R-BW).
    """
    return RenderAmounts(
        money=money_by_key([item], basis),
        settled=settled_amounts_by_key([item]),
    )


def transfer_budgets(xfer: Transfer) -> "dict[int, Decimal]":
    """Return ``{transfer_id: what this transfer's amount IS}``, one entry.

    The transfer twin of :attr:`RenderAmounts.budgets`, and the ONE producer
    every surface showing a transfer's figure reads (plan step **X-au-f**).
    The three transfer fragments -- the cell, the quick edit and the full-edit
    popover -- took ``xfer.amount`` straight off the parent until this step,
    which was correct exactly while a generated transfer STORED its figure.
    That column empties for a generated transfer at this step's cutover leaf,
    at which point a template reading it renders Jinja's ``None`` into a money
    box and posts the literal string ``"None"`` back through
    ``TransferUpdateSchema`` (which refuses it).  Asking the amount model
    instead is the same move ``routes/transactions/forms`` already made for the
    transaction popover.

    **It is a MAP rather than a scalar for the reason
    :func:`amounts_against` states**: two of the three fragments POST this
    figure back into a money box, and a missing scalar renders ``value=""`` in
    silence where an absent map raises.  **What it does NOT buy is protection
    from the WRONG map**, and an adversarial review is why that is written
    down: ``budgets`` is one context key over two id spaces that are not
    disjoint, so a transaction-keyed map handed to a transfer fragment answers
    a HIT rather than a ``KeyError``.  No path does that today -- the one route
    that could, ``transactions/forms.get_full_edit``, has rendered no transfer
    form since leaf ``X-bi-6-1`` gave a transfer's popover the transfer's own
    door -- and the guarantee is that a MISSING map is loud, not that a
    mismatched one is.

    **It is SEPARATE from :func:`transfer_settled_amount` rather than one
    value with it, and the split is by what each surface renders.**  The
    quick edit shows a PLAN and nothing else, while that producer answers
    what the money DID -- so bundling them would hand the quick-edit
    swap a figure it does not display.  Until plan step
    ``balance:X-bi-6-4d-2`` that producer also took the legs' records (its
    caller's load of them), a load the quick edit would have paid for too;
    the figure is the transfer's since, and it takes none.
    The popover shows both and calls both; so does the transfers page's
    CELL since leaf ``X-bi-6-1`` closed finding **N-303** (it showed the plan
    over a figure just corrected, because it was not handed the other map).  *A
    first draft of this paragraph cited finding N-296 for that load's cost and an
    adversarial review opened the row: N-296 is a per-DEFINITION eager load in
    BATCH callers, whose remedy was then `pricing_load_options` and whose step
    was `X-bm`.  It says nothing about this.  The argument above needs no
    citation.*

    **SINGLE-ROW reads only.**  Plan step X-au-f-2 gave a loan payment's PARENT
    its producer (ruling **R-BAL10**), so this now builds a read pass and one
    call per row is what an N+1 would look like.  A transfer that owns its
    figure or reads its definition's series costs the pass's baseline lookup
    and no more -- the basis resolves nothing until a rule asks it -- only a
    DERIVE-mode loan payment reaches the loan, and only a card's worked-out
    payment folds the card.  The one batch surface -- the grid, which since leaf ``X-bi-6-1``
    draws a transfer's LEGS off the parent -- prices them through
    :func:`~app.services.cash_ledger.amounts_by_key` with the page's
    own basis (``routes/grid/_figures._read_figures``), the same door
    this asks; every parent-transfer render site here is a one-row HTMX
    swap.

    **It asks that door with a set of one** (step#4093,
    ruling#4123): pricing one transfer is private to the amount model, so the
    transfer is handed in as its plan item
    (:func:`~app.services.transfer_legs.item_of`, its from-side leg, which
    the door values as the transfer) and read back at that item's key, and
    the door loads what pricing it reads first.  The map this returns stays
    keyed by the TRANSFER's id, which is what the fragments index.

    **The read pass is OPENED here rather than threaded, exactly as the
    transaction twin opens one** (:func:`fragment_basis`, whose comment
    carries the argument): a FRAGMENT is handed no pass -- it is reached by an
    HTMX swap that loaded nothing else -- and a pass-shaped caller builds one
    basis for everything it loaded instead.  Its owner is the transfer's OWN
    column, which is what makes it right for the row being priced whichever
    site called; its scenario is the owner's baseline, and a card's worked-out
    payment in any other refuses rather than answering from that baseline.

    Args:
        xfer: The transfer the fragment renders.  It states no ownership rule of
            its own and needs none: it reads ``user_id`` only to open the pass
            for the transfer's own owner and, on the OWN arm, the pass's
            baseline lookup is all it costs, so there is nothing here to
            scope.  Every caller is a transfers-blueprint render (the quick
            edit, the full-edit popover, :func:`render_transfer_cell`) handed
            a transfer its door loaded for the owner
            (``_get_owned_transfer``).  The one caller that established ownership
            TRANSITIVELY, ``routes/transactions/forms.get_full_edit`` through
            the transfer's shadow, rendered the transfer form until leaf
            ``X-bi-6-1``; an adversarial review had measured that difference.

    Returns:
        ``{xfer.id: Decimal}``, holding exactly one entry.

    Raises:
        AmountUnresolvable: From the resolver, for a transfer whose rule cannot
            answer.  A refusal is never a fallback (see
            :mod:`app.services.cash_ledger._amount_source`).
        BaselineMissingError: The owner has no baseline scenario (ruling R-BW).
    """
    item = item_of(xfer)
    budgets = amounts_by_key([item], BalanceContext.build(xfer.user_id).amounts())
    return {xfer.id: budgets[cell_key(item)]}


def transfer_settled_amount(
    xfer: Transfer, user_id: int,
) -> "dict[int, Decimal | None]":
    """Return ``{transfer_id: what the transfer's money DID}``, one entry.

    What :func:`amounts_against`'s second map holds for each of the
    transfer's sides, asked once of the transfer, for the two surfaces whose
    subject is the TRANSFER rather than one of its sides: the full-edit
    popover, whose Actual box (what the bank took) it prefills, and the
    transfers page's cell (:func:`render_transfer_cell`).

    **It asks the transfer** (**ruling#1983**, "price the parent, draw the
    side"; rule 14): :func:`~app.services.row_valuation.settled_figure`, the
    value :func:`~app.services.cash_ledger.settled_amounts_by_key` maps over
    the transfer's sides, keyed by ``cell_key``.  So what this popover
    corrects and what the cell beside it shows are one walk.  A transfer moves
    ONE figure (:attr:`~app.models.transfer.Transfer.settled_figure`), and each
    of its sides has a day (:func:`transfer_side_boxes`).

    **Keyed by the TRANSFER's id, not a side's ``cell_key``**: the template's
    subject is the transfer.  **A map rather than a scalar for the reason
    :func:`amounts_against` states**: a missing scalar renders ``value=""``
    in silence while a missing map raises, and this form is a surface where an
    empty figure would be POSTED BACK as the transfer's settled figure.

    **It answers for a SOFT-DELETED transfer**: the transfers page's cell
    reaches here on the stale response after a rival's delete won
    (``_stale_transfer_response``), and nothing here refuses one.  The popover
    door refuses a deleted transfer itself (``transfers.get_full_edit``).

    Args:
        xfer: The transfer the fragment is rendering.
        user_id: The owner, a defense-in-depth ownership check: a transfer
            that is not *user_id*'s is refused as not found.

    Returns:
        ``{xfer.id: figure}``, ``None`` when the transfer has not settled.

    Raises:
        NotFoundError: If *xfer* is not *user_id*'s.
    """
    if xfer.user_id != user_id:
        raise NotFoundError(f"Transfer {xfer.id} not found.")
    if xfer.status.is_settled:
        # What moved is its event's: one statement for all of it, not one for each table.
        preload_side_records((xfer,))
    return {xfer.id: settled_figure(xfer)}


#: How a side's day is known where it was given one, in the popover's words (ruling
#: **R-BAL142**'s own wording: the bank showed it, you reconciled it, you typed
#: it).  A side nobody gave a day has no entry: its caption names the side it follows, or
#: its day alone where it follows none, as a card's side keeping the payment's own
#: date does (ruling#4906).
_KNOWN_AS = {
    SettledDayBasisEnum.OBSERVED: "bank-shown",
    SettledDayBasisEnum.ASSERTED: "reconciled",
    SettledDayBasisEnum.ENTERED: "you typed it",
}


@dataclass(frozen=True)
class TransferSideBox:
    """One side's date box on the transfer popover (ruling **R-BAL108**).

    Attributes:
        field: The form field the box posts (``TransferUpdateSchema``):
            ``settled_on_from`` for the side the money leaves,
            ``settled_on_to`` for the side it arrives at.
        account_id: The account the side is on.
        account_name: Its display name.
        prefill: What the box is prefilled with and what the PATCH grades its
            submission against: the day the side was GIVEN, else ``None`` -- the box
            of a side whose day is worked out renders EMPTY (ruling
            **R-BAL164**), so any day typed there, the worked-out one included,
            is that side's own.
        caption: How the side's day is known, in plain words, or ``None`` for
            a side holding no day (a ``$0.00`` close records no movement, so
            nothing moved on any day).
    """

    field: str
    account_id: int
    account_name: str
    prefill: SettleDay | None
    caption: "str | None"


def transfer_side_boxes(
    xfer: Transfer,
) -> "tuple[TransferSideBox, TransferSideBox]":
    """Return the popover's two date boxes, from-side then to-side.

    Each side's day is the one the reader of money that moved says it has
    (``money_moved.Side.bank_day``), given or worked out, both asked at once.  The caller
    loads what moved in ONE statement for every reader of its request
    (``transfer_legs.preload_side_records``, ledger row **BAL-530**).  The ONE producer
    both the popover's render and the PATCH's grading read, so what a box was prefilled
    with and what its submission is graded against cannot part.

    Args:
        xfer: The transfer.

    Returns:
        The two boxes.
    """
    days = {
        share.side.account_id: share.side.bank_day
        for share in shares_in_hand(held_records(side_legs(xfer)))
    }
    boxes = []
    for field, account, other in (
        ("settled_on_from", xfer.from_account, xfer.to_account),
        ("settled_on_to", xfer.to_account, xfer.from_account),
    ):
        # A ``$0.00`` close records neither side, any other payment both.
        day, other_day = days.get(account.id), days.get(other.id)
        if day is None:
            caption = None
        elif day.basis is not None:
            caption = _KNOWN_AS[day.basis]
        elif other_day.basis is not None and other_day == day:
            caption = f"same as {other.name}, {day.civil:%m-%d} (a guess)"
        else:
            caption = f"{day.civil:%m-%d} (a guess)"
        boxes.append(TransferSideBox(
            field=field, account_id=account.id, account_name=account.name,
            prefill=settle_day_of(day), caption=caption,
        ))
    return boxes[0], boxes[1]


def _page_account_override() -> int | None:
    """Return the ``account_id`` of the PAGE this fragment will be swapped into.

    htmx sends the browser's current URL with every request it makes
    (``HX-Current-URL``, on ``htmx.ajax`` and on the popover forms it
    ``process``es too), and the grid's balance line is a function of that
    URL: ``/grid?account_id=<card>`` puts the card on the line.  A fragment
    drawn against that line must read the same override the page read, so it
    takes it from the header the way the page takes it from
    ``request.args`` -- through the same werkzeug ``type=`` coercion,
    :func:`~app.utils.digit_strings.integer_arg`, so the two cannot read one
    value two ways -- and answers ``None`` when the header is absent, carries
    no ``account_id``, or carries one that is not an integer a PostgreSQL
    ``integer`` can hold.  A request with no such header (a non-htmx caller, a test
    client) therefore reads the primary.

    **The header is the requester's own and it moves NO write**: it feeds
    :func:`~app.services.account_resolver.resolve_cash_flow_set`, whose
    admission test refuses any account that is not the requester's, and a
    refused, foreign, junk or absent value all render the same primary --
    there is no oracle in it.  A malformed URL (``urlsplit`` raises on a bad
    netloc) reads ``None`` for the same reason a junk id does: this runs
    AFTER the commit, and a render must not turn a persisted write into a
    500.

    **What makes reading ``account_id`` off ANY host page safe is a census,
    and the census is this paragraph** (the re-review of CC-4-2 asked for
    it; re-taken at step#6210 and step#4602): two answers reach
    :func:`_page_cash_flow`.  One is a row's changed on a grid
    (:func:`refresh_after`), whose cell and purchase list only ``/grid`` draws
    for the row's owner.  The other is the transfer cell
    (:func:`render_transfer_cell`).  No page draws that cell (step#6222): a
    transfer door answers with it when the press names no side, or one that
    is no longer an end of the transfer, and those presses are made from
    ``/grid``, where ``?account_id=`` IS the balance line.
    ``/analytics/calendar`` reads an
    ``account_id`` with the SAME meaning since plan step CC-4-3 -- the balance
    line within the set -- and issues no such fragment; the dashboard reads
    the set with no ``account_id`` of its own and issues no cell fragment (its
    two fragments, the anchor form and the pulse section, carry no id on the
    PAGE's URL; the anchor form's rides on the FRAGMENT's); every
    ``accounts.*`` page carries its id as a PATH parameter, so its query is
    empty.  A page that later gains both this fragment and an ``account_id``
    with another meaning must either name the balance line's meaning for that
    parameter or scope this read to the grid's path; it is a deliberate
    decision, not a free ride.

    Returns:
        The page's ``account_id`` query value, or ``None``.
    """
    current_url = request.headers.get("HX-Current-URL")
    if not current_url:
        return None
    try:
        query = urlsplit(current_url).query
    except ValueError:
        return None
    return MultiDict(parse_qsl(query)).get("account_id", type=integer_arg)


def fragment_balance_line() -> Account | None:
    """Return the BALANCE LINE the transfer cell's direction arrow is drawn against.

    The account whose balance the PAGE renders (ruling **R-CC16**, plan step
    ``credit_card:CC-4-1``): the requester's cash-flow set's balance, resolved
    by the ONE call the grid page makes,
    :func:`~app.services.account_resolver.resolve_cash_flow_set`, with the
    page's own ``?account_id=`` override read off htmx's ``HX-Current-URL``
    (:func:`_page_account_override`), so a re-drawn cell cannot name a
    different balance line from the page around it.  A transfer with this
    account at one end draws its arrow: incoming on the card's balance line,
    outgoing on checking's.

    **It was ``resolve_grid_account`` with NO override until CC-4-2's
    adversarial review** (the transfer cell's spelling since plan step
    X-au-f-1): two spellings of one value that agreed only while the page
    carried no override.  Developer ruling 2026-09-18 (CC-4-2's review, M1):
    read the page URL, one producer.

    **The requester IS the transfer's owner**, which its one caller has
    established before it asks (:func:`transfer_settled_amount` refuses
    another owner's transfer), so nothing is tested here.  Until step#6210
    the transaction cell and the phone card asked too, for the badge naming
    an item's other account (ruling#6211 took it off), and a companion's card
    was the one that needed the test.

    Returns:
        The balance line of the page the fragment lands on; ``None`` for an
        owner with no grid-eligible account, as the page's own context is,
        which the template reads as "no arrow".
    """
    view = _page_cash_flow()
    return view.balance if view is not None else None


def _page_cash_flow() -> CashFlowSet | None:
    """Return the cash-flow set of the grid the request came from, as that page resolved it.

    Returns:
        The set, seen from the page's own balance line; ``None`` for an owner
        with no grid-eligible account.
    """
    return resolve_cash_flow_set(
        current_user.id, current_user.settings, _page_account_override(),
    )


def refresh_after(txn: Transaction, standing: Standing) -> str:
    """Return the ``HX-Trigger`` of a change to *txn* that redraws its one cell.

    ``balanceChanged``, which redraws the totals beside the cell; or
    ``gridRefresh``, which reads the page again, where one cell cannot say what
    the change did:

    * **It took *txn* off the page.**  A Savings bill is on checking's grid
      while checking's money is in it (ruling#7096), so its payment put back on
      Savings, or its last checking purchase deleted or moved, leaves a row
      there that the totals no longer count.
    * **The cell pressed is not the whole of it** (step#6537).  Paid counts in
      the paycheck of the day it was paid, so a bill paid on another one's day
      leaves its cell for that one's, and a day corrected moves it again; a
      purchase made in the paycheck before draws a second cell there; and a
      press on either of two changes what the other says.

    **The requester IS the row's owner**, as :func:`fragment_balance_line` asks
    of its caller: a companion draws no grid.

    Args:
        txn: The row, after the change is committed.
        standing: Where it stands (:func:`fragment_of`).

    Returns:
        The event's name.
    """
    if not standing.one_cell_says_it:
        return "gridRefresh"
    page = _page_cash_flow()
    if page is None or draws_with_its_money(page, txn):
        return "balanceChanged"
    return "gridRefresh"


def render_transfer_cell(xfer: Transfer, **extra: Any) -> str:
    """Render a parent transfer's grid cell with the context it must carry.

    **The transfer twin of :func:`render_transaction_cell`, and this module's
    own opening paragraph is what it satisfies**: every HTMX response that
    re-renders a cell must ship the same context, *so the render has exactly one
    definition with a public name*.  The transaction cell had that; the transfer
    cell had SIX hand-assembled ``render_template`` calls across three modules
    and two blueprints, each repeating ``xfer``, a ``resolve_grid_account``
    lookup, and -- once plan step **X-au-f-1** made the figure a resolved one --
    a ``budgets`` map.

    **It was extracted at the moment the required context GREW, which is the
    only moment the omission is cheap.**  A seventh site added later without
    ``budgets`` is not a blank cell: Jinja raises on the subscript, so it is a
    500 on a live money surface, and on five of the six sites that surface is
    already an ERROR path -- a 409 conflict fragment or a designed 4xx -- where a
    500 replaces the message the user needed.  Naming the render once removes
    the way to forget.

    The ACCOUNT is resolved here rather than passed, because all six callers
    resolved the same thing from the same two arguments; it decides which
    direction arrow the cell draws.  Since plan step ``credit_card:CC-4-2`` the
    resolution is :func:`fragment_balance_line`'s -- the page's own, override
    included -- so the cell cannot name a balance line the page does not.

    **It publishes what the pair RECORDED beside the plan** (leaf ``X-bi-6-1``,
    closing finding **N-303**): the cell was handed ``budgets`` alone and so
    painted the plan over a figure the same click's popover had just corrected
    -- the "one row, two figures on two surfaces" shape :class:`RenderAmounts`
    exists to prevent.  The map comes from :func:`transfer_settled_amount`, the
    popover's own producer, so the cell and the popover cannot disagree about
    the pair.

    Args:
        xfer: The transfer to render.  Owner-established by the caller -- see
            :func:`transfer_budgets`, which states what that does and does not
            guarantee.
        **extra: Forwarded to ``render_template`` -- ``conflict=True``,
            ``error=<message>``, the flags each caller adds on top of the
            shared context.

    Returns:
        Rendered HTML string.

    Raises:
        AmountUnresolvable: From :func:`transfer_budgets`, for a transfer whose
            rule cannot answer.
        BaselineMissingError: The owner has no baseline scenario (ruling R-BW).
    """
    return render_template(
        "transfers/_transfer_cell.html",
        xfer=xfer,
        account=fragment_balance_line(),
        budgets=transfer_budgets(xfer),
        settled=transfer_settled_amount(xfer, current_user.id),
        **extra,
    )


def render_transaction_cell(
    item: PlanItem, fragment: Fragment | None = None, **extra: Any,
) -> str:
    """Render a row's or a transfer side's grid cell with its amount and entry context.

    Wraps render_template so every HTMX cell response includes everything the
    partial reads: what the item has in the paycheck the cell is in
    (:func:`what_is_drawn`), what it planned there, and the ``entry_sums`` dict the progress
    indicator on tracked transactions needs.

    **One renderer for both shapes** (**ruling#1983**): the partial,
    ``grid/_transaction_cell.html``, draws a row and a transfer side and tells
    them apart by its ``transfer_leg`` test, the way the grid page draws them.
    A side's ``entry_sums`` is empty because a side holds no purchase
    (:attr:`~app.services.transfer_legs.TransferLeg.purchases`).  The
    transfer doors hand it the side
    :func:`~app.services.transfer_legs.leg_of` builds after the act, because
    the act may have just moved it
    (``routes/transfers/_helpers._render_leg_surface``).

    **What the C key and the palette's Credit do** (task#3114, ruling#3112):
    ``credit_opens_popover``, the map the grid
    page publishes from the same producer
    (``transaction_service.credit_opens_the_popover_by_key``), read off the
    OWNER's accounts (:func:`~app.services.movement_account.owner_accounts`),
    so the fragment a click swaps in stamps what the page stamped.

    **It is the cell the request came from**, so where the element around it is
    drawn too (``wrap_div``), that one is named by the paycheck sent
    (:func:`what_is_drawn`).  A cell of another row is
    :func:`render_changed_cells`'s.

    Args:
        item: The row, or the transfer side, to render.
        fragment: What an answer that draws more than the cell is drawn from
            (:func:`fragment_of`); ``None`` opens the cell's own.
        **extra: Additional keyword arguments forwarded to
            render_template (e.g. ``wrap_div=True``, ``wrap_oob=True``,
            ``conflict=True``, ``error=<message>``).

    Returns:
        Rendered HTML string.

    Raises:
        AmountUnresolvable: From the resolver, for a parent whose rule cannot
            answer.
        BaselineMissingError: The owner has no baseline scenario (ruling R-BW).
    """
    read_pass, standing = fragment_of(item) if fragment is None else fragment
    return _draw_cells([what_is_drawn(standing)], read_pass, **extra)


def _draw_cells(
    drawn: Sequence[Drawn], read_pass: BalanceContext, **extra: Any,
) -> str:
    """Draw some cells of one owner's, with everything the partial reads.

    What each item is worth, and what the rest of its cell says, is asked once for them
    all.

    Args:
        drawn: What each item has there, and the paycheck of its cell on the page.
        read_pass: The pass they were read on.
        **extra: :func:`render_transaction_cell`'s, for each.
    """
    parts = [cell.part for cell in drawn]
    items = [part.item for part in parts]
    money = money_by_key(items, read_pass.amounts())
    owner = owner_accounts(read_pass.user_id)
    context = {
        # What the C key and the palette's Credit do on this cell, from the
        # producer the grid page asks (task#3114): read off the
        # OWNER's accounts, the ones ``credit_cards`` takes.
        "credit_opens_popover": credit_opens_the_popover_by_key(items, owner),
        "planned_here": planned_by_part(parts, money),
        "entry_sums": build_entry_sums_dict(parts, money, owner),
        "figure_notes": figure_notes_by_key(items, read_pass),
        "bill_marks": marks_by_part(parts, money, read_pass, display_today()),
        **extra,
    }
    return "".join(
        render_template(
            "grid/_transaction_cell.html",
            part=cell.part, shown_in=cell.shown_in, **context,
        )
        for cell in drawn
    )


def render_cells_in(
    items: Iterable[PlanItem], paycheck_ids: Collection[int], read_pass: BalanceContext,
) -> str:
    """Render every cell *items* have in some paychecks, out of band.

    For the grid's read that draws again the money set aside for one-time expenses
    (``grid.partials.unplanned_cells``): a change to any of them moves what is left in a
    cell the door that made it knows nothing of.

    Args:
        items: Rows and transfer sides of the pass's owner, each once.
        paycheck_ids: The paychecks the page shows.
        read_pass: The read pass.
    """
    return _draw_cells(
        [
            Drawn(part, part.paycheck.period_id)
            for part in plan_parts(items, read_pass)
            if part.paycheck.period_id in paycheck_ids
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
        fragment: What the row a save changed is drawn from (:func:`fragment_of`),
            opened after the commit.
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
    read_pass, standing = fragment
    cells = [_draw_cells([what_is_drawn(standing)], read_pass, **extra)]
    target = carried_into
    while target is not None:
        # In its own paycheck, never the one the request came from, which is
        # the changed envelope's.
        part = plan_parts([target], read_pass)[0]
        cells.append(_draw_cells(
            [Drawn(part, part.paycheck.period_id)], read_pass,
            wrap_div=True, wrap_oob=True,
        ))
        target = target.rolled_into
    return "".join(cells)
