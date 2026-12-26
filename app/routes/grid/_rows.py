"""
Shekel Budget App -- Grid route package: the rows of a window, and the Plan tab's.

What turns the items a request loaded (:mod:`~app.routes.grid._items`) into what a
template lists: the row keys and matched items of a window
(:func:`_build_grid_row_data`), the envelope cards' purchase lists
(:func:`_build_entry_lists`) and the phone's Plan tab (:func:`_build_plan_view`).

Moved out of :mod:`~app.routes.grid.page` at step#4866, whose read of a phone's figures
(:mod:`~app.routes.grid.partials`) draws from the builders the page draws from.
"""

from typing import NamedTuple

from flask_login import current_user

from app.models.transaction import Transaction
from app.services import grid_view_service
from app.services.entry_service import (
    PurchaseList,
    build_entry_lists_dict,
)
from app.services.grid_view_service import RowKey
from app.services.transfer_legs import PlanItem
from app.utils.balance_predicates import is_cancelled
from app.utils.period_projections import SIX_MONTHS


# The span the mobile "Plan" tab looks forward over, in MONTHS.
#
# Plan answers "what does the next half-year look like from today?", decoupled
# from the URL's `periods` / `offset` so the This Period arrow nav cannot
# starve it of forward visibility.  It is `period_projections.SIX_MONTHS`
# rather than a literal 6, and that is the point: it is deliberately the same
# span as the desktop selector's `6M` button, and naming the number once is
# what makes the two agree STRUCTURALLY.  A first draft wrote two literal
# sixes and asserted in a comment that they "cannot come to disagree", which
# is the agreement-by-sentence ledger row **F-17** is about.
#
# **It was `PLAN_WINDOW_PERIODS = 13` -- a pay-period COUNT -- until plan step
# R-F17.** 13 periods is six months only at a biweekly cadence; at a weekly one
# the tab covered three months and at a monthly one it covered thirteen.
PLAN_WINDOW_MONTHS = SIX_MONTHS


class _GridRowData(NamedTuple):
    """Row-render values produced by :func:`_build_grid_row_data`.

    The four fields are the grid's per-render "row contract": they are
    produced together and spliced together into the ``grid/grid.html``
    render context, so carrying them as a :class:`typing.NamedTuple`
    (rather than a four-tuple unpacked into four parallel locals) keeps
    both :func:`index` and :func:`_build_plan_view` under pylint's
    ``R0914`` local-count threshold and names each value at the call
    site.

    **No purchase list is among them** (pay-calendar plan step C4-a-3):
    :func:`_build_entry_lists` builds those for the page alone.

    Attributes:
        income_row_keys: Ordered income-section row keys for the row
            window (the visible window, or the full projection when
            ``show_all``).
        expense_row_keys: Ordered expense-section row keys.
        matched_by_row_period: ``(category_id, template_id, txn_name,
            period_id) -> matched transactions`` index read by the cell
            template.
        due_captions: ``{txn_id -> the due date to caption, or None}``
            for the cell template's "Due:" line
            (:func:`~app.services.grid_view_service.due_captions_by_key`,
            pay-calendar plan step C4-a-1).  The template decided it
            itself off ``t.pay_period.start_date`` until then, which is
            a lazy relationship load issued from inside the render.
    """

    income_row_keys: list[RowKey]
    expense_row_keys: list[RowKey]
    matched_by_row_period: dict[tuple[int, int | None, str, int], list[Transaction]]
    due_captions: dict[int, "date | None"]


def _build_grid_row_data(transactions, periods, show_all, all_categories):
    """Build row keys, the (row_key, period) match index, and the due captions.

    Row keys + the (row_key, period) -> matched-transactions dict are
    produced by the pure :mod:`app.services.grid_view_service`.  The
    service is also called from :func:`app.routes.companion.index` so
    the owner mobile grid and the companion view share one definition
    of the row-key dedup, sort order, and cell-matching predicate
    (mobile-first v3 plan Commit 13 / D-B).

    Row generation is scoped to the visible window by default so the
    grid stays uncluttered when planning far in advance.  ``show_all``
    opts back in to the full forward projection for full-picture
    review.  Balance math, cell matching, and subtotals work off the
    un-filtered ``transactions`` list -- any txn hidden from row-key
    generation has ``pay_period_id`` outside the visible window, so
    it contributes $0 to every visible-period subtotal and its cells
    were never going to render.

    **It builds no ENTRY maps** since pay-calendar plan step C4-a-3, and
    :class:`_GridRowData` carries why: this runs twice per render and only one
    of the two runs draws a purchase list.

    Returns a :class:`_GridRowData` carrying ``income_row_keys``,
    ``expense_row_keys``, ``matched_by_row_period`` and ``due_captions``.
    """
    if show_all:
        row_source_txns = transactions
    else:
        visible_period_ids = {p.period_id for p in periods}
        row_source_txns = [
            t for t in transactions
            if t.pay_period_id in visible_period_ids
        ]

    income_row_keys = grid_view_service.build_row_keys(
        row_source_txns, all_categories, is_income_section=True,
    )
    expense_row_keys = grid_view_service.build_row_keys(
        row_source_txns, all_categories, is_income_section=False,
    )
    matched_by_row_period = grid_view_service.build_matched_by_row_period(
        income_row_keys, expense_row_keys, periods, transactions,
    )

    # The caption map is built over exactly the rows that get a CELL -- the
    # values of the match index -- rather than over ``transactions``, which
    # carries rows outside the visible window.  That is what makes the payday
    # lookup total: every key it needs is a period being drawn, and a row it
    # cannot cover would raise rather than caption silently.
    due_captions = grid_view_service.due_captions_by_key(
        _drawn_items(matched_by_row_period),
        {period.period_id: period.start_date for period in periods},
    )

    return _GridRowData(
        income_row_keys=income_row_keys,
        expense_row_keys=expense_row_keys,
        matched_by_row_period=matched_by_row_period,
        due_captions=due_captions,
    )


def _drawn_items(
    matched_by_row_period: dict[tuple[int, int | None, str, int], list[PlanItem]],
) -> list[PlanItem]:
    """Return every item the page draws a cell for: the match index's values.

    The row set the cell's own maps are built over -- the due captions and
    what the C key does (task#3114) -- rather than every loaded
    item, which carries rows outside the visible window: a map built over
    the cells drawn covers each one the template indexes, and asks nothing of
    a row it never draws.

    Args:
        matched_by_row_period: ``_GridRowData.matched_by_row_period``.

    Returns:
        The items, rows and transfer sides, in the index's order.
    """
    return [item for cell in matched_by_row_period.values() for item in cell]


def _build_entry_lists(
    transactions, budgets, all_periods, owner,
) -> dict[int, PurchaseList]:
    """Build the purchase list each ENVELOPE card opens onto, for the page.

    Called once, by :func:`~app.routes.grid.page.index`: the phone's read draws no purchase
    list, since each is redrawn by the purchase saved in it and may hold what the owner is
    typing (step#4866).

    Drawn on the server rather than by each card asking for its own
    (``hx-trigger="load"``): with 6 paychecks and about 10 envelopes in each, one page sent
    some 60 requests, past the ``RATELIMIT_DEFAULT`` ceiling of "30 per minute", and the
    cards over it stuck on the loading spinner.

    Args:
        transactions: Every item the page loaded, rows and transfer sides
            alike (finding#2050) -- NOT the visible-window slice.  A
            side holds no purchase and tracks none, so the map holds none.
            The mobile card macro indexes it by ``txn.id``
            for any row it draws, and narrowing it to the rendered window
            is a behaviour question plan step C4-a-3 did not open (R-PC35's own
            rejected list).
        budgets: The page's ONE ``{transaction_id: amount}`` map.
        all_periods: The window *transactions* was LOADED by --
            the pass's ``reported_periods()``, the value
            :func:`~app.routes.grid._figures._read_figures` scopes the load with, so the span
            map below cannot cover fewer paychecks than the rows it is handed.  Passing the
            visible slice instead would be a ``KeyError`` on a live render.  The spans are
            what the out-of-period purchase warning is judged against, keyed the way a row
            names its paycheck.
        owner: The owner's accounts, from which
            each envelope's add-purchase picker and CC tick are derived (plan
            step ``credit_card:CC-5-2``, task#3232), and which say what is on
            a card.

    Returns:
        ``{txn_id -> its PurchaseList}``.
    """
    return build_entry_lists_dict(
        transactions, budgets,
        {period.period_id: period for period in all_periods},
        owner,
        # The OWNER is looking: the grid is owner-only, so its purchase
        # lists name the owner's bank lines (plan step
        # ``credit_card:CC-5-4a-5``).
        current_user.id,
    )


def _build_plan_view(
    balance_ctx, current_period, all_transactions, grid_view, all_categories,
):
    """Build the read-only "Plan" tab context window.

    The Plan tab on the mobile grid answers "what does the next half-
    year look like from today?" regardless of how the user is
    navigating in This Period (which can leave the URL at
    ``?periods=1&offset=N``).  This helper computes a parallel data
    slice anchored at ``current_period`` and walking forward far enough to
    cover :data:`PLAN_WINDOW_MONTHS` months of the OWNER's paychecks.

    **No entry sums or entry lists are computed** (pay-calendar plan step
    C4-a-3): Plan renders future periods read-only and envelope entries are
    by design a current / past concept.

    Args:
        balance_ctx: The request's read pass, for its own pay calendar -- the
            same memoized derivation the visible window was cut from, so Plan
            and This Period are two views of one schedule rather than two
            reads of the table.
        current_period: The paycheck the owner is in, the plan window's anchor.
        all_transactions: The items (rows and legs) already loaded by
            :func:`~app.routes.grid._items.load_grid_items`.  Re-used here instead of
            re-querying; ``_build_grid_row_data`` filters by visible
            window internally so the same list works for the wider
            Plan window.
        grid_view: The :class:`~app.services.balance_at.GridBalanceView`
            produced by :func:`_build_grid_view`.  Its columns are SLICED to
            the plan periods -- never recomputed, which is what keeps the Plan
            recap and the This Period card two windows onto one projection
            rather than two projections.
        all_categories: User's full category set (active + archived).
            Forwarded to the row-key builder so archived-category
            transactions still render.

    Returns:
        Dict with six ``plan_*`` keys, spliced into the phone's context by
        :func:`~app.routes.grid._figures._phone_figures`:

          - ``plan_periods``: a
            :class:`~app.services.pay_calendar.PeriodWindow` starting at
            ``current_period`` and holding as many of the owner's paychecks as
            fall inside :data:`PLAN_WINDOW_MONTHS` months.  May be shorter when
            the user has fewer remaining generated periods.
          - ``plan_income_row_keys`` / ``plan_expense_row_keys``:
            row-key lists scoped to the plan window.
          - ``plan_matched_by_row_period``: same shape as the
            interactive ``matched_by_row_period`` -- keys are
            ``(category_id, template_id, txn_name, period_id)``.
          - ``plan_columns``: dict[period_id ->
            :class:`~app.services.balance_at.GridColumn`], the view's own
            columns for the plan window.
          - ``plan_row_flags``: the window's
            :class:`~app.services.balance_at.GridRowFlags` (ruling R-O's
            conditional-row rule, evaluated for THIS window rather than the
            visible one -- the Plan tab reaches periods the grid may not
            show).
    """
    calendar = balance_ctx.calendar()
    # How many of THIS owner's paychecks land inside the plan span (plan step
    # R-F17), where a hardcoded 13 stood for "six months, biweekly".
    #
    # **The floor of one is a POLICY, and saying so is the correction an
    # adversarial review of this step forced.** The comment here argued it was
    # an invariant -- "the paycheck the owner is currently IN already spans the
    # whole of it" -- and that is false for every phase but the period's first
    # day: at a 244-day cadence with today on day 240, the current period ends
    # in four days and this renders four forward days under a tab meaning the
    # next half-year.  The honest statement is the policy: a TAB must render
    # something, so it renders the paycheck the owner is in.  The desktop
    # selector OMITS such a button instead (ruling R-R31), because a button is
    # optional where a tab is not.
    plan_window = max(
        calendar.cadence.paychecks_within(PLAN_WINDOW_MONTHS), 1,
    )
    plan_periods = calendar.window(
        current_period.period_index, plan_window,
    )

    # The tab opens no card, so a cancelled item drawn here could not be
    # brought back from it: This Period draws it (ruling#6683).
    row_data = _build_grid_row_data(
        [item for item in all_transactions if not is_cancelled(item)],
        plan_periods, False, all_categories,
    )

    return {
        "plan_periods": plan_periods,
        "plan_income_row_keys": row_data.income_row_keys,
        "plan_expense_row_keys": row_data.expense_row_keys,
        "plan_matched_by_row_period": row_data.matched_by_row_period,
        "plan_columns": {
            p.period_id: grid_view.columns[p.period_id]
            for p in plan_periods if p.period_id in grid_view.columns
        },
        "plan_row_flags": grid_view.row_flags(plan_periods),
    }
