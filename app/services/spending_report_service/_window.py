"""Which window, which rows, and the trailing series the hero is derived from.

The Spending report's first act: turn a :class:`._types.SpendingWindow` into
period ids, a date span and a human label; load the expenses it holds money for;
and DERIVE the trailing same-type series the chart draws and the hero's
vs-prior / vs-average chips are read off -- so the chart and the chips cannot
disagree (:func:`_series_windows`).

:func:`_spent_total` lives here rather than with the hero because BOTH read it:
a window's total is what :func:`_load_window` answers for a prior window and
what the hero reports for the chosen one, and two spellings of "what did this
window spend" is the drift the shared series exists to prevent.

Boundary discipline: no Flask import; DB reads only, ``Decimal`` out.
"""

from decimal import Decimal

from app.services import spending_analysis
from app.services.cash_flow_set import AttributionSpan, CashFlowSet, PlanBand
from app.services.transfer_legs import PlanItem
from app.utils.money import ZERO

from ._types import (
    SeriesPoint,
    SpendingWindow,
    _ResolvedWindow,
    _ScopeIds,
)

# Bars on the hero chart: the chosen window plus its predecessors of the
# same type (D7: a trailing-12 month chart for the exposed month picker).
# **At least 2**, because the series' last two slots are named positions --
# ``[-1]`` is the chosen window and ``[-2]`` its prior -- which
# ``_series_windows``, ``_build_series``, ``_hero._build_hero`` and the
# chart's ``compare_index`` all index directly.  And it must EXCEED
# ``_hero._TRAILING_WINDOW_COUNT``, so the vs-average baseline derives from
# the same series the chart draws; neither bound is enforced, and both are
# stated at both ends rather than only at the one read first.
_CHART_WINDOW_COUNT = 12

_MONTHS_PER_YEAR = 12


def _resolve_window(ids: _ScopeIds, window: SpendingWindow) -> _ResolvedWindow:
    """Resolve a window to its days, its label and the paychecks it overlaps.

    Args:
        ids: The report's scope, whose read pass's calendar answers the overlap.
        window: The window to resolve.

    Returns:
        The :class:`_ResolvedWindow`.  ``period_ids`` is empty when the window
        overlaps no paycheck.  ``calendar_window_bounds`` never crosses its
        bounds (C2-f).
    """
    first_day, last_day = spending_analysis.calendar_window_bounds(
        window.window_type, window.year, window.month,
    )
    return _ResolvedWindow(
        [p.period_id for p in ids.ctx.calendar().overlapping(first_day, last_day)],
        first_day, last_day, spending_analysis.window_label(
            window.window_type, window.month, window.year, None,
        ),
    )


def _window_expenses(
    ids: _ScopeIds, resolved: _ResolvedWindow, band: PlanBand,
) -> list[PlanItem]:
    """Load the expense items of *band* attributed to a resolved window.

    It selects by the attribution rule itself -- COALESCE(due_date, pay period
    start) inside the window's days, across ALL the owner's periods
    (:class:`~app.services.cash_flow_set.AttributionSpan`) -- so a bill due
    in month M belongs to M even when its funding period does not overlap M
    (the former period-overlap pre-filter attributed such a row to NO month).

    Args:
        ids: The report's scope ids.
        resolved: The resolved window.
        band: Which of the window's plans: those holding money, for what was
            spent, or the closed ones, for the surprises.

    Returns:
        The window's expense rows, then its transfers' expense legs (leaf
        ``balance:X-bi-6-1b``): one list.
    """
    return spending_analysis.query_expenses(
        ids.cash_flow, ids.ctx,
        AttributionSpan(resolved.first_day, resolved.last_day), band,
    )


def _window_total(
    ids: _ScopeIds, resolved: _ResolvedWindow, txns: list[PlanItem],
) -> Decimal | None:
    """Return a loaded window's spend total, or ``None`` when untracked.

    ``None`` means the window overlaps no pay period AND holds no
    attributed rows (before the user's history) so callers exclude it from
    averages and the chart draws a tick.  A tracked window with no spend is
    ``Decimal("0")`` -- a real lean window that DOES count -- and a window
    that is untracked but still holds attributed rows (a due date outside
    every period's span) sums them rather than hiding real money.

    Args:
        ids: The report's scope ids.
        resolved: The resolved window (the tracked signal).
        txns: The window's loaded expense items, those holding money.

    Returns:
        What was spent in the window, or ``None``.
    """
    if not resolved.period_ids and not txns:
        return None
    return _spent_total(txns, ids.cash_flow)


def _load_window(
    ids: _ScopeIds, window: SpendingWindow,
) -> tuple[list[PlanItem], Decimal | None]:
    """Resolve and load the expense items a window holds money for, and their total.

    Args:
        ids: The report's scope ids.
        window: The window to load.

    Returns:
        ``(items, total)``; ``total`` per :func:`_window_total`.
    """
    resolved = _resolve_window(ids, window)
    items = _window_expenses(ids, resolved, PlanBand.HOLDS_MONEY)
    return items, _window_total(ids, resolved, items)


# ── Trailing series ─────────────────────────────────────────────────


def _series_windows(window: SpendingWindow) -> list[SpendingWindow]:
    """Return the chart's :data:`_CHART_WINDOW_COUNT` windows, chosen last.

    The chosen window is always ``[-1]`` and its prior always ``[-2]``, which is
    what :mod:`._hero` reads its two baselines off and what the chart's
    ``viewed_index`` / ``compare_index`` name.  Whether a window has any DATA is
    :func:`_window_total`'s answer, not this one's.

    Args:
        window: The chosen window, which is the last slot.

    Returns:
        The windows, oldest first: consecutive months, or consecutive years.
    """
    back = range(_CHART_WINDOW_COUNT - 1, 0, -1)
    if window.window_type == "month":
        earlier = [
            SpendingWindow(window_type="month", month=month, year=year)
            for year, month in (
                _shift_month(window.year, window.month, step) for step in back
            )
        ]
    else:
        earlier = [
            SpendingWindow(window_type="year", year=window.year - step)
            for step in back
        ]
    return [*earlier, window]


def _build_series(
    ids: _ScopeIds,
    windows: list[SpendingWindow],
    *,
    viewed_total: Decimal | None,
    prior_total: Decimal | None,
) -> list[SeriesPoint]:
    """Load each of *windows* into the :class:`SeriesPoint` the chart draws.

    The chosen and prior windows' totals are passed in rather than re-loaded:
    the caller already loaded both windows' transactions for the breakdown and
    change rows, and reusing the totals keeps the chart bar, the hero figure,
    and the ledger summing one dataset.

    Args:
        ids: The report's scope ids.
        windows: The chart's windows from :func:`_series_windows`, oldest
            first and the chosen window last.
        viewed_total: What was spent in the chosen window (``None`` when the
            window overlaps no pay period).
        prior_total: What was spent in the ``windows[-2]`` window, or ``None``.

    Returns:
        The :class:`SeriesPoint` list, oldest first, one per window.
    """
    return [
        *(
            SeriesPoint(window=earlier, total=_load_window(ids, earlier)[1])
            for earlier in windows[:-2]
        ),
        SeriesPoint(window=windows[-2], total=prior_total),
        SeriesPoint(window=windows[-1], total=viewed_total),
    ]


def _shift_month(year: int, month: int, steps: int) -> tuple[int, int]:
    """Return ``(year, month)`` shifted ``steps`` calendar months back.

    Args:
        year: The reference year.
        month: The reference month (1-12).
        steps: Months to step back (>= 1).

    Returns:
        The ``(year, month)`` pair, rolling the year over correctly (e.g.
        one month before January 2026 is December 2025).
    """
    absolute = year * _MONTHS_PER_YEAR + (month - 1) - steps
    return absolute // _MONTHS_PER_YEAR, absolute % _MONTHS_PER_YEAR + 1


def _spent_total(txns: list[PlanItem], cash_flow: CashFlowSet) -> Decimal:
    """Return what was spent on *txns*, SIGNED.

    A refund is a negative purchase (ruling **bank_import:R-II**), so a window
    whose refunds exceeded its purchases has a negative total.  That is the
    honest figure, and it is deliberately NOT the breakdown's share
    denominator: dividing by a net that refunds have pulled toward zero
    printed **600%** on a `$600.00` category, so
    :func:`~._breakdown._share_base` divides by what the window MOVED
    (developer ruling **bank_import:R-IL**, 2026-09-01).  The two are the same
    figure wherever no category went negative.

    Args:
        txns: The window's expense items: rows, and transfer legs since leaf
            ``balance:X-bi-6-1b``.
        cash_flow: The set they were loaded for.

    Returns:
        The sum over *txns* of what each counts for
        (:func:`~app.services.spending_analysis.counted_for`), a purchase the
        bank has not shown yet included.
    """
    return sum(
        (spending_analysis.counted_for(txn, cash_flow) for txn in txns), ZERO,
    )
