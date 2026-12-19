"""Investment dashboard -- the growth CHART.

Everything ``investment/_growth_chart.html`` draws: the forward projection over
the owner's own paychecks to the horizon, the modeled-history series behind
it, the Today and
retirement markers between them, and the optional what-if overlay.  Both
forward lines are the account's own balance read further on
(:func:`~app.services.balance_at.growth_line`, plan task plan#4846), the
what-if's with the typed contribution, so the two differ by it alone.  Split from
the cards at this package's module-size ceiling on plan step D1c's cohesion
line -- that half answers "what does this account look like right now", this one
answers "what does it look like from here on".

The initial dashboard chart and the HTMX fragment share ONE pay-period basis
at the slider default horizon, so they cannot disagree.  **That basis stopped
being SYNTHETIC at pay-calendar plan step C2-e**: it was a fabricated 14-day
axis whatever the owner's real cadence (ledger row P20), and it is now
:meth:`~app.services.pay_calendar.PayCalendar.projection_axis` over their own
paydays.

Boundary discipline (``CLAUDE.md``): no Flask symbol, all money is
:class:`~decimal.Decimal`; ``float`` appears only at the Chart.js
serialization boundary.
"""

from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from app.models.account import Account
from app.services import balance_at
from app.services.balance_at import (
    BalanceContext,
    GrowthPoint,
    ProjectionLevers,
)
from app.services.pay_calendar import PeriodWindow
from app.utils.money import round_money

from ._context import (
    _ChartContext,
    _load_chart_context,
    _load_investment_params,
)

_ONE_DAY = timedelta(days=1)


def _projection_start(balance_ctx: BalanceContext) -> date:
    """Return the day the forward axis opens (ruling R-AF).

    The day AFTER the history line's last valued point.
    :func:`_build_history_series` plots one point per saved pay period through
    the current one, each valued at its ``end_date``, so an axis that opens the
    next day CONTINUES that line.  It opened on today's date once, 10-13 days
    short of that point, and the chart carried a step at the Today marker
    nobody had chosen.

    **It reads the CALENDAR rather than the current period's** ``end_date``
    (plan step C2-e): :meth:`~app.services.pay_calendar.PayCalendar
    .span_containing` is TOTAL past the schedule, so the projected period
    covering the clock answers where the saved set has run out.

    Args:
        balance_ctx: The read pass; its ``as_of`` is the clock and its
            memoized calendar the paydays, so this issues no query.

    Returns:
        The day after the span covering ``as_of`` ends; the owner's first payday
        when ``as_of`` precedes their whole schedule (nothing is projected
        backwards, so that is the earliest day a projection can open); and
        ``as_of`` itself for an owner with no paydays at all, whose axis is
        empty and whose chart is the empty one.
    """
    calendar = balance_ctx.calendar()
    covering = calendar.span_containing(balance_ctx.as_of)
    if covering is not None:
        return covering.end_date + _ONE_DAY
    opening = calendar.opening_bound()
    return opening if opening is not None else balance_ctx.as_of


def _line(
    account: Account,
    ctx: _ChartContext,
    periods: PeriodWindow,
    levers: ProjectionLevers | None = None,
) -> list[GrowthPoint]:
    """Return *account*'s line over *periods*: one point at each period's end.

    Both lines of the chart are drawn here, so they open on one day and are
    read on the same dates.  The opening day is taken off the axis itself, the
    day before its first period, which is the history line's last point.

    Args:
        account: The account, holding investment parameters.
        ctx: The chart's inputs.
        periods: The forward axis; at least one period.
        levers: The what-if's typed contribution, or ``None`` for the plan.

    Returns:
        One :class:`~app.services.balance_at.GrowthPoint` per period.
    """
    return balance_at.growth_line(
        account, ctx.balance_ctx, periods[0].start_date - _ONE_DAY,
        [period.end_date for period in periods], levers,
    )


def _empty_chart_context() -> dict:
    """Return the empty-chart context (no projection to draw)."""
    return {
        "chart_labels": [],
        "chart_balances": [],
        "chart_contributions": [],
        "projection_end": None,
    }


def _assemble_chart_context(
    account: Account,
    ctx: _ChartContext,
    horizon_years: int,
    what_if_raw: str | None,
) -> dict:
    """Build the full chart context: projection + history + markers (C2).

    The single code path the dashboard first paint and the HTMX fragment both
    use (the owner's paychecks across ``horizon_years`` for the committed +
    optional what-if series, plus modeled history and Today/retirement
    markers), so they cannot disagree on basis.  Empty when the horizon yields
    no periods; callers guard that the account has investment parameters.

    Args:
        account: The account to draw.
        ctx: The chart's inputs.
        horizon_years: Years past the axis's opening; clamped to ``[1, 40]``.
        what_if_raw: The typed contribution as the request sent it, or
            ``None``.

    Returns:
        The chart fragment's context dict.
    """
    horizon_years = max(1, min(horizon_years, 40))
    opens_on = _projection_start(ctx.balance_ctx)
    # The owner's OWN paychecks from the window's opening day, projected past
    # their saved schedule at the cadence they recorded (plan step C2-e).  The
    # axis was fabricated and hardcoded to 14 days until then, so a monthly-paid
    # owner's chart applied 26 paycheck contributions a year (ledger row P20).
    periods = ctx.balance_ctx.calendar().projection_axis(
        opens_on, opens_on + timedelta(days=horizon_years * 365),
    )
    if not periods:
        return _empty_chart_context()
    history = _build_history_series(account, ctx)
    return {
        **_growth_chart_context(account, ctx, periods, what_if_raw),
        **history,
        **_build_chart_markers(
            ctx, len(history["history_balances"]), periods,
        ),
    }


def _build_history_series(account: Account, ctx: _ChartContext) -> dict:
    """Return the modeled-history chart series over real past periods (C2).

    Modeled balances up to and including the current period, read through the
    SAME :func:`app.services.balance_at.balance_map` the headline uses (so the
    tail meets the headline at the Today boundary).  Empty when there is no
    current period; values are stringified cent ``Decimal``.  The no-scenario
    arm went at plan step X-v2 (ruling R-BW) -- that state is answered above
    this route now, and the ``balances is None`` arm went at X-f1c3a: the map
    answered ``None`` only for an account with ``current_anchor_period_id IS
    NULL``, which the schema forbade and the column no longer exists to express
    (finding N-73).
    """
    bctx = ctx.balance_ctx
    if ctx.current_period is None:
        return {"history_labels": [], "history_balances": []}
    balances = balance_at.balance_map(account, bctx)
    labels: list[str] = []
    values: list[str] = []
    for period in bctx.reported_periods():
        if period.period_index > ctx.current_period.period_index:
            continue
        balance = balances.get(period.period_id)
        if balance is None:
            continue
        labels.append(period.start_date.strftime("%b %Y"))
        values.append(str(round_money(balance)))
    return {"history_labels": labels, "history_balances": values}


def _build_chart_markers(
    ctx: _ChartContext,
    history_len: int,
    projection_periods: PeriodWindow,
) -> dict:
    """Return the Today-boundary and retirement-year chart markers (C2).

    ``today_boundary_index`` (== history length) splits solid history from
    the dashed projection; ``retirement_marker_index`` / ``retirement_year``
    mark the projection period holding the planned retirement date, else
    ``None`` (unset or beyond the horizon).

    **The marker's position is the WINDOW's own containment answer** (plan step
    C2-f2c, ledger row **P48**).  This walked the window period by period
    testing ``start_date <= retirement_date <= end_date``, which is
    :meth:`~app.services.pay_calendar.PeriodWindow.containing`'s predicate
    written a second time -- the last HAND-ROLLED member of ledger row **P6**'s
    census of "which pay period contains this date" implementations.  *It was
    not the last MEMBER*: that census named one other survivor,
    ``pay_period_service.get_current_period``, which was SQL rather than a scan
    and which plan step **C2-f3a** DELETED, closing ledger row **P19** with
    it -- its ``.first()`` carried no ``ORDER BY``, so over two periods
    covering one day it answered whichever row the planner reached first.  Row
    **P6**'s CENSUS is now empty; the ROW is owned by the ``C2`` container and
    open until it ticks.  The two agree
    over a tiling window, so this retired a DUPLICATE rather than a
    divergence; what it buys is that the answer now comes from the same bisect
    the rest of the application places a date with, and cannot drift from it.

    The window's index is what the chart needs rather than the period itself:
    Chart.js marks a POSITION in the plotted series, which runs history first
    and then one point per projected period, so the marker sits at
    ``history_len`` plus the period's offset WITHIN this window.

    **``retirement_date`` comes off the shared feed** rather than from this
    module's own ``user_settings`` query, which was the second of two per
    dashboard render for one value.

    Args:
        ctx: The chart's inputs.
        history_len: How many points the solid history series holds.
        projection_periods: The axis the dashed projection is plotted over.

    Returns:
        The three marker keys.  ``retirement_marker_index`` is ``None`` when no
        retirement date is set, and when the one set falls outside this axis --
        before it opens or past its horizon.
    """
    retirement_date = ctx.planned_retirement_date
    offset = (
        None if retirement_date is None
        else projection_periods.containing_index(retirement_date)
    )
    return {
        "today_boundary_index": history_len,
        "retirement_year": (
            None if retirement_date is None else retirement_date.year
        ),
        # ``offset is None``, never falsiness: ZERO is the answer for a date in
        # the window's own FIRST period, and a truthiness test would drop that
        # marker to the Today boundary instead of one point past it.
        "retirement_marker_index": (
            None if offset is None else history_len + offset
        ),
    }


def _growth_chart_context(
    account: Account,
    ctx: _ChartContext,
    periods: PeriodWindow,
    what_if_raw: str | None,
) -> dict:
    """Return the two forward lines, what was put in, and how they compare.

    ``chart_contributions`` is the committed line with its growth taken out
    (:attr:`~app.services.balance_at.GrowthPoint.invested`): the balance the
    line opens on, plus the owner's and the employer's money and the transfers
    in, less what is withdrawn.  A planned withdrawal lowers it, as it lowers
    the balance.

    Args:
        account: The account to draw.
        ctx: The chart's inputs.
        periods: The forward axis; at least one period.
        what_if_raw: The typed contribution as the request sent it.

    Returns:
        The series, the parsed what-if amount, the comparison, and the
        committed balance at the horizon.
    """
    committed = _line(account, ctx, periods)
    what_if_amount = _parse_what_if(what_if_raw)
    what_if = (
        [] if what_if_amount is None
        else _line(
            account, ctx, periods, ProjectionLevers(contribution=what_if_amount),
        )
    )
    committed_end = committed[-1].balance
    return {
        "chart_labels": [
            period.start_date.strftime("%b %Y") for period in periods
        ],
        "chart_balances": [str(point.balance) for point in committed],
        "chart_contributions": [str(point.invested) for point in committed],
        "what_if_balances": [str(point.balance) for point in what_if],
        "what_if_amount": what_if_amount,
        "comparison": (
            _compare(committed_end, what_if[-1].balance) if what_if else None
        ),
        # Committed end balance at the horizon: the verdict strip's current-plan
        # figure when no what-if is entered.
        "projection_end": committed_end,
    }


def _parse_what_if(what_if_raw: str | None) -> Decimal | None:
    """Parse the what-if string, returning ``None`` for invalid / negative input.

    Zero is a valid input ("growth-only scenario: what if I stop
    contributing?").  Anything that fails :class:`Decimal` parsing
    or is strictly negative degrades to ``None`` -- the caller
    interprets ``None`` as "no what-if overlay" and renders the
    single-line chart.
    """
    if not what_if_raw:
        return None
    try:
        value = Decimal(what_if_raw)
    except (InvalidOperation, ValueError):
        return None
    if value < Decimal("0"):
        return None
    return value


def _compare(committed_end: Decimal, whatif_end: Decimal) -> dict:
    """Return the verdict strip's comparison of the two lines at the horizon.

    Args:
        committed_end: The stored plan's balance at the horizon.
        whatif_end: The what-if's.

    Returns:
        Both figures, their signed difference, and its sign as two flags.
    """
    difference = whatif_end - committed_end
    return {
        "committed_end": committed_end,
        "whatif_end": whatif_end,
        "difference": difference,
        "is_positive": difference > Decimal("0"),
        "is_zero": difference == Decimal("0"),
    }


def compute_growth_chart_data(
    user_id: int,
    account: Account,
    horizon_years: int,
    what_if_raw: str | None,
) -> dict:
    """Build the context for the ``investment/_growth_chart.html`` fragment.

    Routes through the SAME :func:`_assemble_chart_context` the dashboard's
    first paint uses (C2), so both agree on the pay-period basis and
    carry the history series + markers.  Empty-chart shape when no params row
    exists or the horizon yields no periods.

    Args:
        user_id: ID of the authenticated user.
        account: The pre-ownership-checked account instance.
        horizon_years: Slider value; clamped to ``[1, 40]`` defensively.
        what_if_raw: Optional ``what_if_contribution``; invalid / negative
            degrade to the single-line chart, ``Decimal("0")`` is valid.

    Returns:
        The chart fragment's context dict.
    """
    if _load_investment_params(account) is None:
        return _empty_chart_context()
    return _assemble_chart_context(
        account, _load_chart_context(user_id), horizon_years, what_if_raw,
    )
