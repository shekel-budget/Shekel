"""
Shekel Budget App -- Grid route package: the rows of a window, and the Plan tab's.

What turns what each loaded item has in each paycheck (:func:`~app.services.plan_parts
.plan_parts`) into what a template lists: the rows of a window and what each holds
(:func:`_build_grid_row_data`) and the phone's Plan tab (:func:`_build_plan_view`).

Moved out of :mod:`~app.routes.grid.page` at step#4866, whose read of a phone's figures
(:mod:`~app.routes.grid.partials`) draws from the builders the page draws from.
"""

from typing import NamedTuple

from app.services import grid_view_service
from app.services.grid_box import BoxKey, GridBox, boxes_by_cell, grid_boxes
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

    The three fields are the grid's per-render "row contract": they are
    produced together and spliced together into the ``grid/grid.html``
    render context, so carrying them as a :class:`typing.NamedTuple`
    (rather than a tuple unpacked into parallel locals) keeps
    both :func:`index` and :func:`_build_plan_view` under pylint's
    ``R0914`` local-count threshold and names each value at the call
    site.

    Attributes:
        income_row_keys: Ordered income-section row keys for the row
            window (the visible window, or the full projection when
            ``show_all``).
        expense_row_keys: Ordered expense-section row keys.
        boxes: What each row holds in each paycheck of the window
            (:func:`~app.services.grid_box.boxes_by_cell`).
    """

    income_row_keys: list[RowKey]
    expense_row_keys: list[RowKey]
    boxes: dict[BoxKey, list[GridBox]]


def _build_grid_row_data(parts, periods, show_all, all_categories):
    """Build a window's rows, and what each holds in each of its paychecks.

    The rows come from :mod:`app.services.grid_view_service`, which
    :func:`app.routes.companion.index` asks too, so
    the owner's grid and the companion's page share one definition
    of a row and its order; and what a row holds from
    :mod:`app.services.grid_box`, by the same rule of which row a plan is in.

    Row generation is scoped to the visible window by default so the
    grid stays uncluttered when planning far in advance.  ``show_all``
    opts back in to the full forward projection for full-picture
    review.

    Returns a :class:`_GridRowData` carrying ``income_row_keys``,
    ``expense_row_keys`` and ``boxes``.
    """
    visible_period_ids = {p.period_id for p in periods}
    row_source_items = [
        part.item for part in parts
        if show_all or part.paycheck.period_id in visible_period_ids
    ]

    income_row_keys = grid_view_service.build_row_keys(
        row_source_items, all_categories, is_income_section=True,
    )
    expense_row_keys = grid_view_service.build_row_keys(
        row_source_items, all_categories, is_income_section=False,
    )
    return _GridRowData(
        income_row_keys=income_row_keys,
        expense_row_keys=expense_row_keys,
        boxes=boxes_by_cell(grid_boxes(parts), visible_period_ids),
    )


def _drawn_items(boxes: dict[BoxKey, list[GridBox]]) -> list[PlanItem]:
    """Return every item in a cell the page draws.

    The row set what the C key does (task#3114) is asked of, rather than every
    loaded item, which carries rows outside the visible window: a map built over
    the cells drawn covers each one the template indexes, and asks nothing of
    a row it never draws.

    Args:
        boxes: ``_GridRowData.boxes``.

    Returns:
        The items, rows and transfer sides, in the index's order.
    """
    return [part.item for cell in boxes.values() for box in cell for part in box.parts]


def _build_plan_view(
    balance_ctx, current_period, all_parts, grid_view, all_categories,
):
    """Build the read-only "Plan" tab context window.

    The Plan tab on the mobile grid answers "what does the next half-
    year look like from today?" regardless of how the user is
    navigating in This Period (which can leave the URL at
    ``?periods=1&offset=N``).  This helper computes a parallel data
    slice anchored at ``current_period`` and walking forward far enough to
    cover :data:`PLAN_WINDOW_MONTHS` months of the OWNER's paychecks.

    **No entry sums are computed** (pay-calendar plan step
    C4-a-3): Plan renders future periods read-only and envelope entries are
    by design a current / past concept.

    Args:
        balance_ctx: The request's read pass, for its own pay calendar -- the
            same memoized derivation the visible window was cut from, so Plan
            and This Period are two views of one schedule rather than two
            reads of the table.
        current_period: The paycheck the owner is in, the plan window's anchor.
        all_parts: What the items (rows and legs) already loaded by
            :func:`~app.routes._grid_items.load_grid_items` have in each
            paycheck.  Re-used here instead of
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
          - ``plan_boxes``: what each row holds in each paycheck of the
            plan window, a cancelled plan left out.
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
        [part for part in all_parts if not is_cancelled(part.item)],
        plan_periods, False, all_categories,
    )

    return {
        "plan_periods": plan_periods,
        "plan_income_row_keys": row_data.income_row_keys,
        "plan_expense_row_keys": row_data.expense_row_keys,
        "plan_boxes": row_data.boxes,
        "plan_columns": {
            p.period_id: grid_view.columns[p.period_id]
            for p in plan_periods if p.period_id in grid_view.columns
        },
        "plan_row_flags": grid_view.row_flags(plan_periods),
    }
