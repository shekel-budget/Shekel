"""
Shekel Budget App -- Grid route package: the grid's own reads after a change.

The HTMX partials the grid page draws again in place rather than reloading,
each on ``balanceChanged``: the table's totals and balances, the cells of the
money set aside for one-time expenses, what a phone
shows (its cards' figures, its totals and its Plan tab), and the note under the
balance of a card's payment that may already be sent.

**Each is asked for by an element of the page that no answer replaces**
(``#table-read``, ``#unplanned-read`` and ``#waiting-payments`` in
``grid/grid.html``, ``#phone-read`` in ``grid/_mobile_grid.html``).  htmx sends
nothing for an element that is gone,
so while the table's sections asked for themselves and were replaced by the
answer, a second bill paid during the read was never counted (step#7148).

**All but the note answer for the paychecks the page is showing, named by id.**  Every
figure of the table's and the phone's comes off the one
:func:`~app.routes.grid._shared._build_grid_view` call the full render also
reads (ruling R-K): a fragment computed by a second producer could disagree
with the row above it and the user would see the contradiction, not the cause.  The
cells come off the one drawing of a cell that every door's answer is
(:func:`~app.routes._grid_cells.render_cells_at`).

They answer ``204 No Content`` rather than ``404`` on a transient miss --
an idempotent GET refresh must leave a live DOM alone.
"""

from typing import NamedTuple

from flask import render_template, request
from flask_login import current_user

from app.models.account import Account
from app.services.cash_flow_set import CashFlowSet
from app.services.account_resolver import resolve_cash_flow_set
from app.services.balance_at import BalanceContext
from app.services.grid_box import BoxKey
from app.services.grid_view_service import row_of
from app.services.one_time_expenses import rows_set_aside
from app.services.pay_calendar import DerivedPeriod
from app.utils.auth_helpers import require_owner
from app.utils.digit_strings import integer_arg

from app.routes._grid_cells import render_cells_at
from app.routes._low_balance import low_balance_threshold
from app.routes.grid._bp import grid_bp
from app.routes.grid._figures import _phone_figures, _read_figures
from app.routes.grid._rows import _build_grid_row_data
from app.routes.grid._shared import (
    _accrual_row_label,
    _build_grid_view,
    _opens_how_close,
    _resolve_visible_window,
    _waiting_payments,
)


class _PartialBase(NamedTuple):
    """Read pass, grid account and named paycheck, shared by the grid's reads.

    Produced by :func:`_resolve_partial_base`, the prefix that :func:`table_figures`,
    :func:`phone_figures` and :func:`waiting_payments` share.
    The resolver's no-baseline ``None`` (and each route's 204 on it) moved to
    the application handler at plan step X-v2, ruling R-BW.

    Attributes:
        balance_ctx: The read pass's ``BalanceContext`` (scenario + as-of).
        cash_flow: The owner's cash-flow set (checking and its cards, the
            balance line named; ruling ``credit_card:R-CC16``, plan step
            CC-4-1), or ``None`` for the user-with-zero-accounts edge case.
            The same resolution the page performs, so a refresh recomputes
            the SAME set's subtotals behind the same balance line.
        period: The first paycheck the page shows, or ``None`` when the request
            names none of this owner's.
    """

    balance_ctx: BalanceContext
    cash_flow: CashFlowSet | None
    period: DerivedPeriod | None

    @property
    def account(self) -> Account | None:
        """The balance line's account, or ``None`` -- named once, as the page names it."""
        return self.cash_flow.balance if self.cash_flow is not None else None


def _resolve_partial_base(user_id: int) -> _PartialBase:
    """Resolve what each of the grid's reads asks first.

    Query parameters: ``account_id``, the balance line's account, as on the page; and
    ``period_id``, the first paycheck the page shows.  **By id and never by the page's
    ``offset``**, which counts from today's paycheck: on a page left open over a payday it
    names the next column, and the answer would stand under the wrong headings.

    **The OWNERSHIP check is STRUCTURAL since plan step C2-f2b.**  The submitted id is asked of
    the read pass's own calendar, which holds ONE owner's paydays, so another user's id is
    simply absent and there is no comparison to forget.

    **The no-baseline guard this opened with is GONE, and its answer is now the
    whole app's** (plan step X-v2, ruling R-BW).  Returning ``None`` here so
    each caller could answer ``204`` was the right answer to the wrong-sized
    question: the seam raises :class:`~app.exceptions.BaselineMissingError` and
    one application-level handler returns ``204 No Content`` for ANY HTMX
    request, which is precisely this idempotent leave-the-DOM-alone refresh.

    Args:
        user_id: ID of the requesting user.

    Returns:
        The :class:`_PartialBase`.
    """
    balance_ctx = BalanceContext.build(user_id)
    cash_flow = resolve_cash_flow_set(
        user_id, current_user.settings,
        request.args.get("account_id", type=integer_arg),
    )
    return _PartialBase(
        balance_ctx=balance_ctx,
        cash_flow=cash_flow,
        period=balance_ctx.calendar().period_by_id(
            request.args.get("period_id", type=integer_arg),
        ),
    )


def _paychecks_shown(base: _PartialBase) -> list[DerivedPeriod]:
    """Return the paychecks the page's table shows, none where the request names none.

    Query parameters: ``period_id``, the first of them (:func:`_resolve_partial_base`), and
    ``periods``, how many columns the page DRAWS.  Never how many were asked for: a window
    that starts before the first payday is drawn short, and that many from its first paycheck
    would be more columns than the page has.
    """
    drawn = request.args.get("periods", default=0, type=integer_arg)
    if base.period is None or drawn < 1:
        return []
    return base.balance_ctx.calendar().window(base.period.period_index, drawn)


@grid_bp.route("/grid/table")
@require_owner
def table_figures():
    """HTMX partial: every total and balance of the grid's table, drawn again after a change.

    The table's last word on each paycheck stands in three sections: Total Income, Total
    Expenses with Net Cash Flow, and the sticky footer that says how the projected balance is
    reached.  This answers with all three at once, from one balance walk, so ``balance[p] -
    balance[p-1] == net[p] + period_timing[p] + book_vs_bank[p] + contribution[p] +
    accrual[p]`` holds on the screen after a change as it does on the page: both sides are one
    row set (rulings R-K / R-AH), a card's automatic redemptions aside (ruling#5802).

    ``#table-read`` (``grid/grid.html``) asks for it on every ``balanceChanged``, and each
    section goes to its place by its id.  Until step#7148 the footer and the income section each
    asked for themselves and were replaced by the answer, so a second bill paid during the read
    was stored and never counted.

    The view is built over the owner's whole saved schedule and the window only picks its
    columns: a projection based on the visible slice would answer a different question at the
    window's left edge.

    Query parameters: ``period_id`` and ``account_id`` (:func:`_resolve_partial_base`), and
    ``periods`` (:func:`_paychecks_shown`).

    Returns 204 No Content, which leaves the page as it is, when the request names none of this
    owner's paychecks or no column.  A user with no baseline scenario gets the same 204 from the
    application-level ``BaselineMissingError`` handler (plan step X-v2), which is where the
    ``AttributeError`` the footer's read once guarded against (F-099) is made impossible.
    """
    base = _resolve_partial_base(current_user.id)
    periods = _paychecks_shown(base)
    if not periods:
        return "", 204

    view, _anchor = _build_grid_view(base.cash_flow, base.balance_ctx)
    return render_template(
        "grid/_table_figures.html",
        periods=periods,
        columns=view.columns,
        row_flags=view.row_flags(periods),
        accrual_label=_accrual_row_label(base.account),
        low_balance_threshold=low_balance_threshold(),
        opens_how_close=_opens_how_close(base.account, base.balance_ctx),
    )


@grid_bp.route("/grid/unplanned")
@require_owner
def unplanned_cells():
    """HTMX partial: the cells of the money set aside for one-time expenses, after a change.

    An ``$80.00`` order marked paid at ``$95.00`` leaves ``$15.00`` less of it, in a cell the
    press knows nothing of, and in every later one that money left over is carried into
    (step#6129).  So all of them the table shows are drawn again on every
    ``balanceChanged``, whichever door the change came through, and each goes to its place by
    its id.  ``#unplanned-read`` (``grid/grid.html``) asks, on a page that has one.

    A read of its own: the table's answer can hold only table sections
    (``grid/_table_figures.html``).  A phone's cards are in its own read already.

    Query parameters: ``period_id`` and ``account_id`` (:func:`_resolve_partial_base`), and
    ``periods`` (:func:`_paychecks_shown`).

    Returns 204 No Content, which leaves the page as it is, when the request names none of this
    owner's paychecks or no column.
    """
    base = _resolve_partial_base(current_user.id)
    periods = _paychecks_shown(base)
    if not periods or base.cash_flow is None:
        return "", 204
    rows = [
        row for row in rows_set_aside(current_user.id, base.balance_ctx.scenario_id)
        if row.account_id in base.cash_flow.member_ids
    ]
    return render_cells_at(
        {BoxKey(row_of(row), period.period_id) for row in rows for period in periods},
        base.cash_flow, base.balance_ctx,
    )


@grid_bp.route("/grid/phone")
@require_owner
def phone_figures():
    """HTMX partial: every figure a phone shows, drawn again after a change.

    A phone draws one item in several places: its card, the totals of its paycheck, its line on
    the Plan tab and every later balance there.  This answers with all of them at once, from
    the one builder ``GET /grid`` draws them from
    (:func:`~app.routes.grid._figures._phone_figures`), so no two of them can disagree and each
    is what loading the page again would show (step#4866).

    ``#phone-read`` (``grid/_mobile_grid.html``) asks for it on every ``balanceChanged`` below
    768 px.  The Plan tab's body is the answer proper; the rest goes to its place by its id.
    The items' windows are not in it: an open one is drawn again by what is pressed in it.

    Query parameters: ``period_id``, the paycheck This Period shows, and ``account_id``
    (:func:`_resolve_partial_base`).

    Owner-only (``@require_owner``): a companion's page shows no totals and no Plan, and loads
    itself again after a purchase.

    Returns 204 No Content, which leaves the page as it is, when the request names none of this
    owner's paychecks, and when no saved paycheck covers today.  A user with no baseline
    scenario gets the same 204 from the application-level ``BaselineMissingError`` handler
    (plan step X-v2) rather than from a guard here.
    """
    base = _resolve_partial_base(current_user.id)
    period = base.period
    resolved = _resolve_visible_window(base.balance_ctx, 1, 0)
    if resolved is None or period is None:
        return "", 204
    current_period, _ = resolved

    figures = _read_figures(base.balance_ctx, base.cash_flow)
    row_data = _build_grid_row_data(
        figures.parts, [period], False, figures.categories,
    )
    return render_template(
        "grid/_phone_figures.html",
        **_phone_figures(figures, current_period, period),
        period=period,
        income_row_keys=row_data.income_row_keys,
        expense_row_keys=row_data.expense_row_keys,
        boxes=row_data.boxes,
    )


@grid_bp.route("/grid/waiting-payments")
@require_owner
def waiting_payments():
    """HTMX partial: what may already have left the account for a card, drawn again after a change.

    A tick, an answer or a balance typed can bring a card's question up or settle it, so
    ``#waiting-payments`` (``grid/grid.html``), under the balance, asks on every
    ``balanceChanged`` (**ruling#7208**, 3B).  It is a read of its own: the table's answer can
    hold only table sections (``grid/_table_figures.html``), and the balance's cell is drawn
    two ways and gives its place to the editor, which this stays under.

    Query parameter: ``account_id``, the balance line's account (:func:`_resolve_partial_base`).

    Returns:
        A line for each card whose page is asking, and nothing at all with none.
    """
    base = _resolve_partial_base(current_user.id)
    return render_template(
        "grid/_waiting_payments.html",
        waiting_payments=_waiting_payments(base.account, base.balance_ctx),
    )
