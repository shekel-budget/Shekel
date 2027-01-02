"""
Shekel Budget App -- Transaction route package: read-only HTMX partials.

The GET routes that return display / edit / create form fragments for the
grid: the display cell, the quick edit, an item's window (:mod:`._item_window`)
and the quick-create / full-create / empty-cell placeholders.  None of these
mutate state.
"""

from typing import NamedTuple

from flask import render_template, request
from flask_login import current_user

from app import ref_cache
from app.enums import TxnTypeEnum
from app.models.category import Category
from app.models.account import Account
from app.services.account_resolver import resolve_cash_flow_set
from app.services.cash_flow_set import CashFlowSet
from app.services.balance_at import BalanceContext
from app.services.pay_calendar import DerivedPeriod
from app.services.scenario_resolver import get_baseline_scenario
from app.services.unplanned_answer import answer_to_add
from app.utils.auth_helpers import require_owner
from app.utils.dates import display_today
from app.utils.digit_strings import integer_arg
from app.routes._grid_cells import render_transaction_cell
from app.routes._render_helpers import fragment_basis, fragment_pass
from app.routes.transactions._bp import transactions_bp
from app.routes.transactions._box_window import render_box
from app.routes.transactions._helpers import (
    _get_owned_transaction,
    _resolve_owned_fks,
    _resolve_owned_period,
)
from app.routes.transactions._item_window import own_budget, render_window


@transactions_bp.route("/transactions/<int:txn_id>/cell", methods=["GET"])
@require_owner
def get_cell(txn_id):
    """HTMX partial: return the display-mode cell content for a transaction."""
    txn = _get_owned_transaction(txn_id)
    if txn is None:
        return "Not found", 404
    return render_transaction_cell(txn)


@transactions_bp.route("/transactions/<int:txn_id>/quick-edit", methods=["GET"])
@require_owner
def get_quick_edit(txn_id):
    """HTMX partial: return the minimal inline amount input."""
    txn = _get_owned_transaction(txn_id)
    if txn is None:
        return "Not found", 404
    own = own_budget(txn, fragment_basis(txn))
    return render_template(
        "grid/_transaction_quick_edit.html",
        txn=txn,
        # What the row's OWN figure is NOW, which is what the field must be
        # primed with (plan step X-au-c2b; its own rather than its total since
        # plan step balance:X-ax, :class:`OwnBudget`).  It read
        # ``txn.estimated_amount``, the COLUMN: on a derived row that is
        # empty, so the field would open BLANK and a save would book whatever
        # the user typed over a figure they never saw.  Priming it with the
        # resolved figure also makes the save honest -- typing the same number
        # back is a no-op, where accepting a blank would not be.
        #
        # A MAP the template indexes, not the scalar this first published: an
        # adversarial review measured that a missing scalar renders
        # ``value=""`` in SILENCE while a missing map raises, and these two
        # forms are the surfaces where an empty figure is POSTED BACK.  A
        # fallback that ships a blank into a save is the shape this whole step
        # exists to delete, so it may not survive on the edit doors.
        own_budgets=own.own,
        carried_in=own.carried,
    )


@transactions_bp.route("/transactions/<int:txn_id>/full-edit", methods=["GET"])
@require_owner
def get_full_edit(txn_id):
    """HTMX partial: return the window an amount on the grid opens.

    A transfer's window is the TRANSFER's door (``transfers.get_full_edit``)
    since leaf ``X-bi-6-1``: the grid draws a transfer as a leg read off its
    parent and the leg's cell asks that door with its ``leg_account_id``.
    This door answered the transfer form for a SHADOW row until then; a
    shadow is no row this blueprint admits now
    (:func:`~app.routes.transactions._helpers._get_owned_transaction`).
    """
    txn = _get_owned_transaction(txn_id)
    if txn is None:
        return "Not found", 404
    return render_window(txn)


@transactions_bp.route("/transactions/<int:txn_id>/box", methods=["GET"])
@require_owner
def get_box(txn_id):
    """HTMX partial: return the window a box of several opens, which lists what is in it.

    The box *txn_id* is in, in the paycheck of the cell pressed (ruling#7985).  Any plan in
    it names it: the cell sends the one it is drawn by, and a purchase's own window its own.
    """
    txn = _get_owned_transaction(txn_id)
    if txn is None:
        return "Not found", 404
    return render_box(txn, fragment_pass(txn))


# ---- the empty-cell family ------------------------------------------
#
# The three fragments a cell with no transaction in it can show -- the blank,
# the quick-create input, the full-create popover -- are all addressed by the
# same coordinate, so they resolve it through one function.


class _GridCell(NamedTuple):
    """The grid coordinate one of the three empty-cell fragments renders for.

    Produced by :func:`_resolve_grid_cell`, the query-string prefix that
    :func:`get_quick_create`, :func:`get_full_create` and
    :func:`get_empty_cell` share: all three read the same four ids and
    ownership-check the same three of them, and until plan step **C2-f3e**
    each wrote that out for itself.

    Attributes:
        category: The row's :class:`~app.models.category.Category`, proved to
            belong to the requester.
        period: The column's paycheck, as the owner's own calendar answered it --
            one this owner holds by construction rather than one a comparison let
            through.  Its ``budget.pay_periods`` id is what
            the two create forms POST back as ``pay_period_id``, so it is the
            paycheck any row created from this cell is funded by.
        account: The viewed :class:`~app.models.account.Account`, proved to
            belong to the requester.
        transaction_type_id: Income or expense.  A reference-table id and so
            not ownership-checked; that it is also unvalidated is one of the
            ``request.args.get(..., type=integer_arg)`` sites plan step
            ``balance:X-ah`` owns.
    """

    category: Category
    period: DerivedPeriod
    account: Account
    transaction_type_id: int


def _resolve_grid_cell():
    """Resolve and ownership-check the grid cell this request's query names.

    Plan step **C2-f3e**, closing ledger row **P51**.

    **The period is answered by the OWNER'S CALENDAR, and that is what makes
    the ownership check structural.**  It was a fourth
    :func:`_resolve_owned_fks` spec -- fetch ``budget.pay_periods`` by primary
    key, then compare ``row.user_id`` against the requester.  A calendar holds
    ONE owner's whole schedule and nothing else, so an id that is not in it is
    not this owner's, and a single lookup answers "no such period" and "not
    yours" with the identical 404 the security response rule asks for.  There
    is no comparison left for a later edit to drop.  This is the shape plan
    step C2-f2b put on ``grid.partials.phone_figures`` and plan
    step C2-f3c put on ``_resolve_carry_forward_context`` one module over.

    **It did NOT take the last ORM ``PayPeriod`` out of this blueprint, and a
    first draft of this paragraph claimed it did.**  Measured with
    ``tests._test_helpers.pay_periods_hydrated``: after C2-f3e
    ``/transactions/<id>/cell``, ``/quick-edit`` and ``/full-edit`` each still
    hydrated exactly one, because :func:`._helpers._get_owned_transaction`
    walked ``txn.pay_period.user_id`` -- one of the ELEVEN such comparisons
    ledger row **P75** counted, beside EIGHT more that fetched the row by
    primary key.  **Plan step ``pay_calendar:C13-b`` retired all nineteen**,
    and what it did to THESE three is documented where the hydration now
    happens: :func:`app.routes._grid_cells.render_transaction_cell`, which
    reads ``pay_period.start_date`` for the due caption and used to get it
    free off the ownership walk.  The count did not fall; the load MOVED, and
    that docstring carries the re-measurement.

    **What it costs, stated rather than glossed**, because the honest
    comparison is not free: a primary-key ``session.get`` becomes
    :func:`~app.services.pay_calendar.calendar_for`'s two queries and a
    derivation over the owner's whole payday set.  That is once per fragment
    request, where the page that offers the fragment already derives one per
    render, and the two cheap probes are ordered FIRST so a request naming a
    foreign category or account is refused before any of it runs.  No row
    count is quoted here on purpose: the owner's payday set GROWS as the
    rolling top-up extends the schedule, and eleven docstrings in this
    repository already state that moving number, ten of them at a value it has
    since passed.

    Returns:
        ``(cell, None)`` on success, or ``(None, (message, 404))`` on the
        first ownership failure -- a Flask response tuple the caller returns
        directly to HTMX.  The paycheck carried is the DERIVED one and never the
        id off the query string, so no unchecked value can reach a form
        even if a later edit moves the guard.

    Raises:
        PayCalendarError: The owner's paydays cannot define a calendar (see
            :func:`~app.services.pay_calendar.calendar_for`).  Uncaught, as it
            is at every other route that derives one: the grid page these
            fragments are swapped into derives its own calendar to render at
            all, so an owner who can reach this door has one that derives.
    """
    category_id = request.args.get("category_id", type=integer_arg)
    period_id = request.args.get("period_id", type=integer_arg)
    account_id = request.args.get("account_id", type=integer_arg)
    transaction_type_id = request.args.get(
        "transaction_type_id", type=integer_arg,
        default=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
    )

    # Ownership: prevent IDOR -- return the identical 404 for "does not exist"
    # and "belongs to another user" so an attacker cannot distinguish the two
    # cases and enumerate another user's category names.  See audit finding H1.
    objs, err = _resolve_owned_fks([
        (Category, category_id, "Not found"),
        (Account, account_id, "Not found"),
    ])
    if err is not None:
        return None, err

    # The lookup and its forensic half are ``_resolve_owned_period``'s since
    # plan step ``pay_calendar:C13-b``, which gave this shape a name so the
    # three WRITE doors could take it too.  They were silent -- they ran
    # through ``_resolve_owned_fks`` -- and now share this one's
    # ``log_refused_lookup`` call, which is that helper's own stated rule: an
    # owner-scoped lookup cannot tell "no such row" from "not yours", which is
    # the stronger security property and exactly why it must not also mean no
    # trail.  The body stays this blueprint's uniform ``"Not found"`` so a
    # fragment's 404 still says nothing about WHICH of its four ids was wrong.
    period, err = _resolve_owned_period(period_id, "Not found")
    if err is not None:
        return None, err

    return _GridCell(
        category=objs[Category],
        period=period,
        account=objs[Account],
        transaction_type_id=transaction_type_id,
    ), None


@transactions_bp.route("/transactions/new/quick", methods=["GET"])
@require_owner
def get_quick_create():
    """HTMX partial: return a quick-create input for an empty cell.

    Query params: category_id, period_id, account_id, transaction_type_id.
    """
    cell, err = _resolve_grid_cell()
    if err is not None:
        return err

    # Look up the baseline scenario for hidden fields.  Not part of the cell
    # coordinate: :func:`get_empty_cell` renders the cell for an owner who has
    # none, and answering it 400 would be a new refusal rather than a shared
    # one.
    scenario = get_baseline_scenario(current_user.id)
    if not scenario:
        return "No baseline scenario", 400

    return render_template(
        "grid/_transaction_quick_create.html",
        category=cell.category,
        # The ID, not the row -- the whole ``PayPeriod`` was being carried for
        # this one integer (plan step C2-f3e, ledger row **P51**), which left
        # the three create partials stating their period contract two ways.
        period_id=cell.period.period_id,
        account_id=cell.account.id,
        scenario_id=scenario.id,
        transaction_type_id=cell.transaction_type_id,
    )


@transactions_bp.route("/transactions/new/full", methods=["GET"])
@require_owner
def get_full_create():
    """HTMX partial: return the full create popover form.

    Query params: category_id, period_id, account_id, transaction_type_id.

    **The form offers an ACCOUNT PICKER over the owner's cash-flow set**
    (plan step ``credit_card:CC-4-2``, ruling **R-CC16**): the cell's
    ``account_id`` is the balance line of the grid that opened the popover,
    and the set it HEADS --
    :func:`~app.services.account_resolver.resolve_cash_flow_set` with that
    id as the override, the resolution ``/grid?account_id=`` makes -- is
    what the picker lists, that account selected.  A member heads the whole
    set (checking and its cards); an owned cash-flow account outside it
    (savings) heads a set of one.

    **An id the grid resolver would NOT put on the line -- a loan, an
    archived account, or any id for an owner with no grid-eligible account
    -- is the cell's own set of one, never the primary's set.**  This is a
    WRITE form: it carries the account it was opened with and the create
    door decides, exactly as it decides the quick-create's hidden input.
    The grid PAGE falls through to the primary for the same crafted URL,
    and a first draft copied that; the review named the difference (two
    create doors answering one id two ways) and the developer ruled
    2026-09-18: carry the id, let the door refuse -- a write never
    re-targets silently.  **What that door refuses today is narrower than
    the ruling's premise said**: a foreign account is 404 and an amortizing
    loan is 422 (``create._reject_transaction_on_loan``), but an ARCHIVED
    account is ADMITTED -- neither create door reads ``is_active`` -- so a
    crafted id for one lands a plan row on an account no grid surface loads.
    Pre-existing at both doors (the quick-create carried the same id
    before this step), found by CC-4-2's re-review, reported to the
    developer and the coordinator as a candidate ledger row rather than
    closed here.  Only a crafted URL reaches any of this: the empty cell
    names the page's balance line, which the resolver admitted.

    ONE member renders the hidden input the form always carried, so the
    pre-card popover is byte-identical.  The quick-create keeps its hidden
    default: it is the one-keystroke path.
    """
    cell, err = _resolve_grid_cell()
    if err is not None:
        return err

    scenario = get_baseline_scenario(current_user.id)
    if not scenario:
        return "No baseline scenario", 400

    cash_flow = resolve_cash_flow_set(
        current_user.id, current_user.settings, cell.account.id,
    )
    if cash_flow is None or cash_flow.balance.id != cell.account.id:
        cash_flow = CashFlowSet.single(cell.account)
    # No ``statuses``: the create form has no status control -- a new
    # transaction is born Projected (the create route assigns it), so there is
    # nothing for the user to pick.  Status changes happen later through the
    # mark-done / cancel / credit / full-edit actions on the saved row.
    return render_template(
        "grid/_transaction_full_create.html",
        category=cell.category,
        # The ID, not the row -- see :func:`get_quick_create`.
        period_id=cell.period.period_id,
        # The cell's own account in every case (the docstring's rule); the
        # set's balance is that account by construction above.
        account_id=cell.account.id,
        accounts=cash_flow.members,
        # What the new expense will say of Unplanned money (ruling#7574), ``None``
        # where it is not asked.
        unplanned_answer=answer_to_add(
            cell.account, cell.period,
            BalanceContext.build(current_user.id, as_of=display_today()),
            is_income=ref_cache.transaction_type_is_income(cell.transaction_type_id),
        ),
        scenario_id=scenario.id,
        transaction_type_id=cell.transaction_type_id,
    )


@transactions_bp.route("/transactions/empty-cell", methods=["GET"])
@require_owner
def get_empty_cell():
    """HTMX partial: return the empty cell.

    Used by Escape key to revert a quick-create form back to a blank cell.
    Query params: category_id, period_id, account_id, transaction_type_id.
    """
    cell, err = _resolve_grid_cell()
    if err is not None:
        return err

    return render_template(
        "grid/_transaction_empty_cell.html",
        category=cell.category,
        # IDS, not rows.  The partial builds one URL and reads nothing else off
        # either; its other render entry -- the desktop grid macro -- has only
        # a ``DerivedPeriod`` to give it since plan step C2-f2b.  The ACCOUNT
        # moved the same way here: both callers hold an ORM row, so it was not
        # the two-types defect **P51** records, but it was the same whole row
        # carried for one integer, and leaving it made the family's contract
        # false in its own header comment.
        period_id=cell.period.period_id,
        account_id=cell.account.id,
        txn_type_id=cell.transaction_type_id,
    )
