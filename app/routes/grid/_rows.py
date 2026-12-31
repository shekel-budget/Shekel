"""
Shekel Budget App -- Grid route package: the rows of a window, and the Plan tab's.

What turns what each loaded item has in each paycheck (:func:`~app.services.plan_parts
.plan_parts`) into what a template lists: the row keys and matched parts of a window
(:func:`_build_grid_row_data`), the envelope cards' purchase lists
(:func:`_build_entry_lists`) and the phone's Plan tab (:func:`_build_plan_view`).

Moved out of :mod:`~app.routes.grid.page` at step#4866, whose read of a phone's figures
(:mod:`~app.routes.grid.partials`) draws from the builders the page draws from.
"""

from typing import NamedTuple

from flask_login import current_user

from app.services import grid_view_service
from app.services.entry_service import (
    ListViewer,
    PurchaseList,
    build_entry_lists_dict,
)
from app.services.grid_view_service import RowKey
from app.services.plan_parts import PartKey, PlanPart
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

    **No purchase list is among them** (pay-calendar plan step C4-a-3):
    :func:`_build_entry_lists` builds those for the page alone.

    Attributes:
        income_row_keys: Ordered income-section row keys for the row
            window (the visible window, or the full projection when
            ``show_all``).
        expense_row_keys: Ordered expense-section row keys.
        matched_by_row_period: ``(category_id, template_id, txn_name,
            period_id) -> matched parts`` index read by the cell
            template.
    """

    income_row_keys: list[RowKey]
    expense_row_keys: list[RowKey]
    matched_by_row_period: dict[tuple[int, int | None, str, int], list[PlanPart]]


def _build_grid_row_data(parts, periods, show_all, all_categories):
    """Build row keys and the (row_key, period) match index.

    Row keys + the (row_key, period) -> matched-parts dict are
    produced by the pure :mod:`app.services.grid_view_service`.  The
    service is also called from :func:`app.routes.companion.index` so
    the owner mobile grid and the companion view share one definition
    of the row-key dedup, sort order, and cell-matching predicate
    (mobile-first v3 plan Commit 13 / D-B).

    Row generation is scoped to the visible window by default so the
    grid stays uncluttered when planning far in advance.  ``show_all``
    opts back in to the full forward projection for full-picture
    review.  Cell matching works off the un-filtered ``parts`` list --
    an item hidden from row-key generation has nothing in the visible
    window, so its cells were never going to render.

    **It builds no ENTRY maps** since pay-calendar plan step C4-a-3, and
    :class:`_GridRowData` carries why: this runs twice per render and only one
    of the two runs draws a purchase list.

    Returns a :class:`_GridRowData` carrying ``income_row_keys``,
    ``expense_row_keys`` and ``matched_by_row_period``.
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
        matched_by_row_period=grid_view_service.build_matched_by_row_period(
            income_row_keys, expense_row_keys, periods, parts,
        ),
    )


def _drawn_items(
    matched_by_row_period: dict[tuple[int, int | None, str, int], list[PlanPart]],
) -> list[PlanItem]:
    """Return every item the page draws a cell for: the match index's values.

    The row set what the C key does (task#3114) is asked of, rather than every
    loaded item, which carries rows outside the visible window: a map built over
    the cells drawn covers each one the template indexes, and asks nothing of
    a row it never draws.

    Args:
        matched_by_row_period: ``_GridRowData.matched_by_row_period``.

    Returns:
        The items, rows and transfer sides, in the index's order.
    """
    return [part.item for cell in matched_by_row_period.values() for part in cell]


def _build_entry_lists(
    parts, money, calendar, owner,
) -> dict[PartKey, PurchaseList]:
    """Build the purchase list each ENVELOPE card opens onto, for the page.

    Called once, by :func:`~app.routes.grid.page.index`: the phone's read draws no purchase
    list, since each is redrawn by the purchase saved in it and may hold what the owner is
    typing (step#4866).

    Drawn on the server rather than by each card asking for its own
    (``hx-trigger="load"``): with 6 paychecks and about 10 envelopes in each, one page sent
    some 60 requests, past the ``RATELIMIT_DEFAULT`` ceiling of "30 per minute", and the
    cards over it stuck on the loading spinner.

    Args:
        parts: What every item the page loaded has in each paycheck, rows and transfer
            sides alike (finding#2050) -- NOT the visible-window slice.  A
            side holds no purchase and tracks none, so the map holds none.
            The mobile card macro indexes it by ``part.key``
            for any row it draws, and narrowing it to the rendered window
            is a behaviour question plan step C4-a-3 did not open (R-PC35's own
            rejected list).
        money: The page's ONE ``{cell_key: PlannedAndSpent}`` map.
        calendar: The owner's pay calendar, whose spans the out-of-period purchase
            warning is judged against.
        owner: The owner's accounts, from which
            each envelope's add-purchase picker and CC tick are derived (plan
            step ``credit_card:CC-5-2``, task#3232), and which say what is on
            a card.

    Returns:
        ``{part.key -> its PurchaseList}``.
    """
    return build_entry_lists_dict(
        parts, money, calendar, owner,
        # The OWNER is looking: the grid is owner-only, so its purchase
        # lists name the owner's bank lines (plan step
        # ``credit_card:CC-5-4a-5``).
        ListViewer(current_user.id),
    )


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

    **No entry sums or entry lists are computed** (pay-calendar plan step
    C4-a-3): Plan renders future periods read-only and envelope entries are
    by design a current / past concept.

    Args:
        balance_ctx: The request's read pass, for its own pay calendar -- the
            same memoized derivation the visible window was cut from, so Plan
            and This Period are two views of one schedule rather than two
            reads of the table.
        current_period: The paycheck the owner is in, the plan window's anchor.
        all_parts: What the items (rows and legs) already loaded by
            :func:`~app.routes.grid._items.load_grid_items` have in each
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
        [part for part in all_parts if not is_cancelled(part.item)],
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
