"""
Shekel Budget App -- Unified Spending Report Service (S-P1, rebuilt for D7)

The producer behind the analytics Spending surface (the S14 "months lead"
cockpit renders it).  It answers "where did the money actually go" for one
chosen window (pay-period / month / year) on a window-over-window change
basis (D7 ruling 2026-07-10: month-over-month for the exposed month picker):

* **Trailing series** -- the chosen window plus its eleven predecessors of
  the same type, each with what was spent in it (``None`` for a window
  before the user's pay-period history).  The route serializes it for the
  hero band's emphasis month chart, and the hero's vs-prior / vs-average
  comparisons are DERIVED from this same series, so the chart and the chips
  cannot disagree.
* **Where It Went** -- what was spent in the chosen window, grouped by
  category group with drill-down items, each carrying its dollar amount,
  its share of the window total, and its signed window-over-window dollar
  delta (producer-computed; templates do no math).
* **Changes** -- the flat By-change lens rows: every category with money
  recorded in the chosen window OR its prior window, with both totals and the
  signed delta, sorted by delta magnitude.  Categories with prior spend but
  none in the chosen window appear as zero-current rows (the D7
  zero-month-rows rider), so a bill that STOPPED is as visible as one that
  grew.
* **Estimate surprises** -- the CLOSED plans that came out at another figure
  than they were planned at (the retired Variance tab's one real signal), a
  capped ranked list plus the net.
* **Hero band** -- window spent total, versus the prior window, versus the
  trailing-window average, and payment timing (the year-end timeliness rule
  scoped to the window).

The former per-period trend enrichment (sparkline series, half-window delta
chips, top movers) retired with D7: the per-period trend basis misled on a
month-anchored page, so the surface's only change basis is now
window-over-window.

**The producer answers THREE window types and the surface exposes ONE**, which
is the S-P1 gate ruling deferring the pay-period and year pickers rather than
cancelling them -- so `/analytics/spending` builds only month windows and
:func:`app.routes.analytics_view.serialize_spending_chart` has only a month
branch.  A pay-period report is therefore computable and not renderable today.
The arm is maintained rather than deleted because plan step **C4-c** dropped the
``period_index`` column every "which paycheck precedes this one" answer used to
read, and an arm that reads it owes that conversion whichever surface reaches it
(developer ruling 2026-08-19, at plan step C2-f3d).

**It asks two questions of a window, and they are not about the same plans**
(step#6232).  Where the money went is asked of every plan money is recorded for,
whatever its state: an envelope still open counts what was bought from it so far
(ruling#6876), and a plan closed at ``$0.00`` is not listed (ruling#6879).  Which
plans missed their figure is asked of the closed ones alone, since a half-spent
envelope has missed nothing yet.

The surface is MEASURED, never projected.  It counts what left the primary grid
account and the owner's cards (ruling ``credit_card:R-CC16``, plan step CC-4-3;
the audit's target-IA row scoped it to the first active checking account before
that), **an archived card with the rest** (step#5116, a recorded Decision): a
month's spending is what was spent in it, whatever became of the card since.
Every other reader of the set shows what is planned, and an archived card plans
nothing.  An expense kept on another account counts for the part one of these
paid (:func:`~app.services.spending_analysis.counted_for`).  It carries the
balance account's name / id, and the names of the others its figures are of, so
the template can label the scope on screen.

Boundary discipline: no Flask import.  The route resolves the window from
query params and passes a :class:`SpendingWindow`; every figure is a
``Decimal`` (``float`` conversion is the route layer's Chart.js boundary).
DB reads live in the service layer, mirroring the sibling analytics
producers.

## Package layout

It was ONE module until plan step X-au-c2b, and it sat at exactly its
1000-line ``too-many-lines`` ceiling -- finding **N-270**, recorded three days
earlier as "the NEXT edit to this module, any edit, trips C0302".  Routing its
budget reader through the amount model was that edit.  The split follows the
section banners the module already carried, so each surface's rules live beside
the shapes they fill (the :mod:`app.services.ledger_report_service` precedent;
N-270 named ``year_end_summary_service``, which commit ``3aecceb0`` had already
DELETED):

* :mod:`._types` -- every frozen result shape, plus the three private records
  the helpers pass between them.  No behaviour.
* :mod:`._window` -- window resolution, the expense load, and the
  trailing series both the chart and the hero's baselines derive from.
* :mod:`._breakdown` -- Where It Went and the By-change lens, both reducing
  ONE pair of per-category totals.
* :mod:`._surprises` -- the estimate-surprises list and its net.
* :mod:`._hero` -- the hero band, reading its baselines off the series.

This module holds the ONE public entry point and re-exports the shapes a route
or a template names, so no consumer reaches into a submodule.
"""

from dataclasses import replace

from app.models.user import UserSettings
from app.services import spending_analysis
from app.services.account_projection import is_revolving
from app.services.account_resolver import resolve_cash_flow_set
from app.services.balance_at import BalanceContext
from app.services.cash_flow_set import CashFlowSet, PlanBand
from app.services.movement_account import OwnerAccounts, owner_accounts
from app.services.transfer_legs import PlanItem

from ._breakdown import _build_breakdown, _build_changes, _totals_by_category
from ._hero import _build_hero
from ._surprises import _build_surprises
from ._types import (
    ChangeRow,
    Comparison,
    HeroFigures,
    SeriesPoint,
    SpendingGroupRow,
    SpendingItemRow,
    SpendingReport,
    SpendingScope,
    SpendingWindow,
    Surprise,
    Surprises,
    _ScopeIds,
)
from ._window import (
    _build_series,
    _load_window,
    _resolve_window,
    _series_windows,
    _window_expenses,
    _window_total,
)

__all__ = [
    "ChangeRow",
    "Comparison",
    "HeroFigures",
    "SeriesPoint",
    "SpendingGroupRow",
    "SpendingItemRow",
    "SpendingReport",
    "SpendingScope",
    "SpendingWindow",
    "Surprise",
    "Surprises",
    "compute_spending_report",
]


def _with_archived_cards(cash_flow: CashFlowSet, owner: OwnerAccounts) -> CashFlowSet:
    """Return *cash_flow* with the cards its owner has archived: the set the report counts.

    Args:
        cash_flow: The owner's cash-flow set, whose cards are the active ones.
        owner: The same owner's accounts.

    Returns:
        The set, its own members first and in their order.
    """
    return replace(cash_flow, members=(
        *cash_flow.members,
        *(
            one for one in owner.by_id.values()
            if is_revolving(one) and one.id not in cash_flow.member_ids
        ),
    ))


def _scope(
    ids: _ScopeIds, owner: OwnerAccounts, spent: list[PlanItem], window_label: str,
) -> SpendingScope:
    """Return what the page says its figures are of: the set, and any account that paid beside it.

    An item the report reads can be paid from an account outside the set: a $920.00
    checking bill Savings paid read "Spending from Checking" (finding#5099,
    ruling#7096).  The accounts are read off the money each of *spent* counts for,
    the list every figure of the window adds up, so the names and the figures cannot
    part (:func:`~app.services.spending_analysis.accounts_counted`).  The active cards
    are named in every window; an archived card, and any account that is no card, only
    in one it paid something in.

    Args:
        ids: The report's scope ids.
        owner: The owner's accounts.
        spent: The window's items money is recorded for.
        window_label: The window's name.

    Returns:
        The :class:`SpendingScope`.
    """
    balance = ids.cash_flow.balance
    counted = {
        account_id for item in spent
        for account_id in spending_analysis.accounts_counted(item, ids.cash_flow)
    }
    beside = [
        one for one in owner.by_id.values()
        if one.id in counted and one.id not in ids.cash_flow.member_ids
    ]
    return SpendingScope(
        account_id=balance.id,
        account_name=balance.name,
        beside_names=tuple(one.name for one in beside),
        card_names=tuple(
            card.name for card in ids.cash_flow.members
            if card.id != balance.id and (card.is_active or card.id in counted)
        ),
        window_label=window_label,
    )


def compute_spending_report(
    ctx: BalanceContext,
    window: SpendingWindow,
    *,
    user_settings: UserSettings | None,
) -> SpendingReport | None:
    """Compute the Spending surface dataset for *ctx*'s owner over *window*.

    Resolves the owner's cash-flow set and adds the cards they have archived
    (:func:`_with_archived_cards`), reads the pass's scenario, then builds
    the trailing window series, the category breakdown with
    window-over-window deltas, the By-change rows, the estimate surprises,
    and the hero band over the chosen window's expenses.  The
    hero's vs-prior and vs-average baselines are derived from the series,
    so the chart and the chips agree by construction.

    **The scope starts from the owner's cash-flow set since plan step CC-4-3** --
    the primary grid account plus its active cards, resolved by
    :func:`~app.services.account_resolver.resolve_cash_flow_set`, the ONE
    call the grid and the dashboard make, with no override (the surface
    takes none).  It was ``resolve_analytics_account(user_id, None)``: the
    first active checking account with no settings layer, a second spelling
    of the primary that agreed with the grid's only while no
    ``default_grid_account_id`` was saved.  The report's default therefore
    follows the owner's saved default grid account now, and an owner with
    no checking account but another grid-eligible one gets a report on it
    where they got the empty state.

    Args:
        ctx: The route's read pass (task#2859).  Its owner scopes every query,
            and its scenario, its calendar and its basis are this report's.
        window: The chosen :class:`SpendingWindow`.
        user_settings: The owner's ``UserSettings`` row, or ``None`` when
            they have none -- the saved-default layer the primary reads.
            Keyword-only and REQUIRED, ``None`` being a value a caller states
            rather than a default it can fall into: an omitted row would
            resolve a different primary than the grid's for an owner with a
            saved default, silently, and a missing argument fails at the
            call instead.  The route passes the row it holds.

    Returns:
        The populated :class:`SpendingReport`, or ``None`` when the user has
        no grid-eligible account or no baseline scenario (the template
        renders an empty state).  A resolvable user whose window simply has
        no spending gets a populated report with an empty breakdown and
        a zero spent total (the documented empty shape), never ``None``.

    Raises:
        ValueError: An invalid window (``validate_window``), or -- as its
            ``PayCalendarError`` subclass, newly reachable at plan step C2-f1
            -- an owner whose paydays cannot define a calendar.  *Finding
            **P8** named the route that made that reachable from a page, and
            plan step C4-b-2 closed it: the inferred cadence is gone and the
            stored one is bounded to the range the derivation enforces.*
    """
    spending_analysis.validate_window(
        window.window_type, window.period_id, window.month, window.year,
    )

    cash_flow = resolve_cash_flow_set(ctx.user_id, user_settings)
    if cash_flow is None:
        return None
    if ctx.scenario is None:
        return None

    owner = owner_accounts(ctx.user_id)
    ids = _ScopeIds(
        cash_flow=_with_archived_cards(cash_flow, owner), ctx=ctx,
    )
    resolved = _resolve_window(ids, window)
    txns = _window_expenses(ids, resolved, PlanBand.HOLDS_MONEY)

    # The chart's twelve windows are DERIVED once, off the calendar the
    # scope already carries (plan step C2-f3d): the prior window is the
    # second-to-last slot rather than a separate backwards step, so the
    # figure the hero compares against and the bar beside it are one answer.
    windows = _series_windows(ids, window)
    prior_window = windows[-2]

    # The prior window loads once: its transactions feed the per-category
    # deltas AND its total feeds both the series' step-1 point and the
    # hero's vs-prior baseline (one load, three consumers that must agree).
    if prior_window is None:
        prior_txns: list[PlanItem] = []
        prior_total = None
    else:
        prior_txns, prior_total = _load_window(ids, prior_window)

    series = _build_series(
        ids, windows,
        viewed_total=_window_total(ids, resolved, txns),
        prior_total=prior_total,
    )

    current_by_cat = _totals_by_category(txns, ids.cash_flow)
    prior_by_cat = _totals_by_category(prior_txns, ids.cash_flow)

    return SpendingReport(
        scope=_scope(ids, owner, txns, resolved.label),
        hero=_build_hero(txns, ids.cash_flow, series, current_by_cat),
        series=series,
        breakdown=_build_breakdown(current_by_cat, prior_by_cat),
        changes=_build_changes(current_by_cat, prior_by_cat),
        # The closed plans, and ONE basis for the pass.  The surprises list
        # needs it to price a row whose plan the amount-source cutovers
        # declared derived; every other consumer here asks what was SPENT,
        # which never reaches the amount model, so this is the package's only
        # basis and costs no query (its derivations are lazy).
        #
        # It is read at the call rather than carried on ``_ScopeIds``
        # beside the calendar, which is where a SECOND consumer would want
        # it -- the calendar rides there for exactly that reason (C2-f1).
        # With one consumer there is nothing yet to keep in step; the day a
        # second appears in this package it belongs on the scope object.
        surprises=_build_surprises(
            _window_expenses(ids, resolved, PlanBand.SETTLED), ctx.amounts(),
        ),
    )
