"""Investment dashboard -- what the page resolves once per request.

The loaders and the two bundles every surface of this package reads: what the
growth chart needs (:class:`_ChartContext`), and that plus what the cards show
(:class:`_ProjectionContext`).  Commit 28 (S6-01 / MED-01) collapsed the route
bodies' parallel loading into one shared feed; plan task plan#4846 split the
chart's half off it, because the chart fragment is re-read on every slider step
and reads none of the cards' figures.

Boundary discipline (``CLAUDE.md``): no Flask symbol, all money is
:class:`~decimal.Decimal`.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models.account import Account
from app.models.investment_params import InvestmentParams
from app.models.paycheck_line import PaycheckLine
from app.models.salary_profile import SalaryProfile
from app.models.user import UserSettings
from app.services import (
    balance_at,
    cash_ledger,
)
from app.services.balance_at import BalanceContext
from app.services.investment_projection import AccountPayrollFeed
from app.services.pay_calendar import DerivedPeriod
from app.services.paycheck_contributions import (
    PaycheckContribution,
    contributions_per_paycheck,
)
from app.services.projection_inputs import (
    load_active_deductions_for_account,
    load_investment_params_for_accounts,
    load_payroll_feeds,
)


@dataclass(frozen=True)
class _ChartContext:
    """What the growth chart reads beside the account itself.

    **The owner's period SET is deliberately NOT a field** (plan step C2-f2c).
    It is :meth:`~app.services.balance_at.BalanceContext.reported_periods` off
    :attr:`balance_ctx`, which is memoized on the calendar
    (:meth:`~app.services.pay_calendar.PayCalendar.saved`), so a field here
    would be a memo of a memo -- the shape an adversarial review of plan step
    C2-c already refused one tier down.  ``current_period`` IS a field because
    nothing memoizes it: it is a bisect over that window at
    ``balance_ctx.as_of``, and holding one answer for the render is what stops
    two of this package's readers pairing one clock with another's calendar.

    Attributes:
        balance_ctx: The read pass.  The chart's two lines, its history and
            every card read it, so one clock and one calendar serve the
            render.
        current_period: The SAVED pay period covering ``balance_ctx.as_of``, or
            ``None`` when the pass's clock falls outside the owner's schedule
            -- before their first payday or past their horizon.  ``None`` is a
            real answer FOUR readers here branch on, so it is preserved rather
            than clamped: the headline falls back to a date-precise seam read,
            the history series is empty, the growth chip is hidden, and the
            suggested contribution spreads from the pass's clock instead.  The
            fourth is the one that matters most for this attribute: unlike the
            other three it changes a DOLLAR figure -- the amount the
            contribution-transfer form arrives pre-filled with.
        planned_retirement_date: The owner's planned retirement date, or
            ``None`` when unset.  Resolved ONCE here because two consumers read
            it -- the horizon slider's default (:func:`._cards
            ._compute_default_horizon`) and the chart's retirement marker
            (:func:`._chart._build_chart_markers`) -- and each loading it
            privately meant two ``user_settings`` queries per dashboard render
            for one value.
    """

    balance_ctx: BalanceContext
    current_period: DerivedPeriod | None
    planned_retirement_date: date | None


@dataclass(frozen=True)
class _ProjectionContext(_ChartContext):
    """What the dashboard page reads: the chart's inputs and the cards'.

    Every field is resolved once per request by
    :func:`_load_projection_context` and fanned out to a different card.

    Attributes:
        params: The account's :class:`InvestmentParams` row, or ``None``
            when the user has not configured the account.  ``None`` is a
            valid dashboard state: the chart degrades to its empty container
            and the chips are hidden.
        current_balance: The model-from-anchor END-of-current-period
            balance from the :mod:`app.services.balance_at` seam -- the
            displayed "current balance" tile, which agrees to the cent with
            the /savings net-worth tile, the year-end asset aggregate, and
            the net-worth trend (an anchor-in-past investment shows its
            modeled market value, not the flat cash-basis contribution
            total).  It is read at the CURRENT PERIOD's end, which is the
            convention every net-worth surface uses, and it is the history
            line's last point.
        contribution: What goes in per paycheck, from the owner and the
            employer, and how much of the year's limit is used so far
            (:func:`~app.services.paycheck_contributions
            .contributions_per_paycheck`, the producer /retirement reads too).
            The contribution chip, the employer chip, the limit card and the
            suggested contribution are this one answer.
        feed: The account's :class:`AccountPayrollFeed`, read for one fact:
            whether a known job funds the employer's half
            (:attr:`~app.services.investment_projection.AccountPayrollFeed
            .funds_employer`).
        deductions: The raw :class:`PaycheckLine` rows targeting
            this account; drives the contribution-prompt decision.
        salary_profiles: The user's active :class:`SalaryProfile` rows,
            primary first.  Two readers: the funding-job selector on the
            parameters form (**R-SAL5** -- which job's paycheck funds this
            account's employer contribution) and the deduction-path
            salary-profile link, which reads the first.
        anchor_as_of: The day the account's latest balance entry was true for
            (C1 hero caption).
    """

    params: InvestmentParams | None
    current_balance: Decimal
    contribution: PaycheckContribution
    feed: AccountPayrollFeed
    deductions: list[PaycheckLine]
    salary_profiles: list[SalaryProfile]
    anchor_as_of: date | None


def _load_active_salary_profiles(user_id: int) -> list[SalaryProfile]:
    """Return the user's active salary profiles, PRIMARY first.

    Two consumers, which is why the list replaced a ``.first()`` at plan step
    **salary:R14-b**: the funding-job selector on the parameters form, which
    needs every profile the owner could name (**R-SAL5**), and the
    contribution prompt's salary-profile link, which needs one.

    Ordered ``(sort_order, name)`` -- the same ORDER
    :func:`app.services.projection_inputs.load_active_salary_profiles` uses,
    where "primary" is defined.  **Not the same FILTER**: that sibling is
    scoped to one scenario and this is not, so the funding-job selector offers
    every active profile the owner holds.  That is deliberate and matches the
    two sites the selector feeds -- ``projection_inputs._load_funding_profiles``
    reads the named profile without a scenario filter, and ``salary:R14-a``'s
    backfill resolved one the same way -- but the two functions are not
    interchangeable and a reader should not infer that they are.

    The single-profile read it replaced was an
    UNORDERED ``.first()``, so a two-job owner's prompt could link to either
    job across two renders.  That link moves no money, which is why it is
    noted rather than claimed as this step's subject; the money half of the
    same shape is what **R-SAL5** rules.

    Args:
        user_id: The owner.

    Returns:
        The active profiles, possibly empty.
    """
    return (
        db.session.query(SalaryProfile)
        .filter_by(user_id=user_id, is_active=True)
        .order_by(SalaryProfile.sort_order, SalaryProfile.name)
        .all()
    )


def _load_investment_params(account: Account) -> InvestmentParams | None:
    """Return *account*'s :class:`InvestmentParams`, or ``None``.

    Through the shared loader, which answers for an INVESTMENT account alone
    (:func:`~app.services.projection_inputs
    .load_investment_params_for_accounts`), so the page and the balance seam
    cannot disagree on whether this account models a return.
    """
    return load_investment_params_for_accounts([account]).get(account.id)


def _current_period(balance_ctx: BalanceContext) -> "DerivedPeriod | None":
    """Return the SAVED pay period covering this pass's clock, or ``None``.

    **The one place this package asks "which paycheck is it"** (plan step
    C2-f2c).  It was ``pay_period_service.get_current_period(user_id)`` at three
    sites -- the dashboard, the growth-chart fragment and the balance hero cell
    -- each of which issued its own SQL against its own ``date.today()``, so one
    render could hold two answers and neither was the one the balance seam
    beside it was reporting over.  The calendar is memoized on the pass and the
    clock is pinned on it, so both halves of the question come off the same
    object and this issues no query.

    ``period_containing`` rather than ``span_containing``: ``None`` outside the
    schedule is a real answer three readers here branch on (see
    :attr:`_ProjectionContext.current_period`), and the TOTAL search would
    hand them a projected period whose ``period_id`` is ``None`` -- which
    :func:`_resolve_current_balance` would then use to index a map keyed by
    ``budget.pay_periods.id``.  That is ledger row **P19**'s warning, taken
    here: preserve the ``None``.

    Args:
        balance_ctx: The read pass's ``BalanceContext``.

    Returns:
        The covering :class:`~app.services.pay_calendar.DerivedPeriod`, whose
        ``period_id`` is never ``None``, or ``None`` when the clock precedes
        the owner's first payday or lies past their horizon.
    """
    return balance_ctx.calendar().period_containing(balance_ctx.as_of)


def _resolve_anchor_as_of(account: Account) -> date | None:
    """Return the day the account's latest balance ASSERTION was true for (C1).

    Dates the hero's "anchored <date>" caption against the dated anchor SoT
    (the latest :class:`AccountAnchorHistory` row via
    :func:`~app.services.cash_ledger.resolve_anchor`, the same accessor
    the cockpit "as of" uses), NOT the anchor period's ``start_date`` and not
    the recording instant.

    The ``return None`` for a user with no baseline went at plan step X-v2
    (ruling R-BW): a missing baseline raises and one application-level handler
    answers, so a hidden caption is no longer this function's way of saying
    "the app cannot compute anything for you".  **It takes no
    ``BalanceContext``** since plan step X-f1c3a: the resolver reads a stored
    fact about the account and never scoped anything by scenario.
    """
    anchor = cash_ledger.resolve_anchor(account)
    # The day the balance was TRUE, not the day it was typed (ruling R-DH,
    # plan step 2).  This caption sits beside a "growth since" figure whose
    # accrual window ``balance_at._asset_fold`` opens on exactly this day, so
    # reading ``created_at`` would put the caption and the figure on different
    # days for any back-dated opening.
    return anchor.observed_on


def _resolve_current_balance(
    account: Account,
    balance_ctx: BalanceContext,
    current_period,
) -> Decimal:
    """Return the model-from-anchor "current balance" headline for *account*.

    The displayed tile, read from the :mod:`app.services.balance_at` seam's
    :func:`~app.services.balance_at.balance_map` at the current period so it
    agrees to the cent with /savings and the net-worth trend (an investment
    anchored in the past shows its modeled market value, not the flat cash
    basis).  The projection is the SAME curve read further on
    (:func:`~app.services.balance_at.growth_line`) -- it used to seed an engine
    of its own from a flat cash basis, which discarded every cent earned since
    the last assertion (finding N-80).

    **Every fallback to a stored balance is now GONE**, in two passes.  Plan
    step X-v2 (ruling R-CA) deleted the no-baseline arm: it presented the raw
    ``current_anchor_balance`` CACHE COLUMN as this account's *current balance*
    -- a figure the app cannot know in that state, which is finding N-103's
    complaint one screen over and the same class as the ``$0.00`` net-worth hero
    deleted in the same pass.  Plan step X-f1c3a (ruling R-EM) deleted the other
    two: the no-current-period arm now reads the seam at ``ctx.as_of`` (the seam
    takes a DATE and never needed a period to answer one), and the ``balances is
    None`` arm went with the column that made it reachable (finding N-73).  The
    map is TOTAL over the pass's reported periods, so the current period's
    column is INDEXED rather than defaulted -- ruling R-CA's own argument.
    **It stopped taking the period list at plan step C2-c**: the seam reads the
    owner's whole calendar off ``balance_ctx`` now, so there is no set for a
    caller to get wrong.  **The period it DOES take became a
    :class:`~app.services.pay_calendar.DerivedPeriod` at plan step C2-f2c**,
    which is the same value the map below is keyed by: ``balance_map`` reports
    over ``balance_ctx.reported_periods()``, so indexing it with a period taken
    off that same calendar cannot miss, where the ORM row this used to take
    came from a separate query on a separate clock.

    Args:
        account: The investment account.
        balance_ctx: The read pass's ``BalanceContext``.
        current_period: The saved period covering the pass's clock
            (:func:`_current_period`), or ``None``.

    Returns:
        The headline balance -- read at the current period's END, or at the
        pass's own ``as_of`` when no saved period covers it.
    """
    if current_period is None:
        return balance_at.balance_at(account, balance_ctx, balance_ctx.as_of)
    return balance_at.balance_map(account, balance_ctx)[current_period.period_id]


def _load_chart_context(user_id: int) -> _ChartContext:
    """Open the read pass and resolve what the growth chart reads off it.

    Args:
        user_id: ID of the authenticated user.

    Returns:
        The :class:`_ChartContext`.
    """
    balance_ctx = BalanceContext.build(user_id)
    return _ChartContext(
        balance_ctx=balance_ctx,
        current_period=_current_period(balance_ctx),
        planned_retirement_date=_load_planned_retirement_date(user_id),
    )


def _load_projection_context(
    user_id: int,
    account: Account,
    params: InvestmentParams | None,
) -> _ProjectionContext:
    """Load every per-account input the dashboard page shows.

    *params* is supplied by the caller (loaded once for its own guard)
    rather than re-queried here.

    **The owner's PERIODS stopped being arguments at plan step C2-f2c.**  They
    come off the read pass (:meth:`~app.services.balance_at
    .BalanceContext.reported_periods` and :func:`_current_period`), so there is
    one calendar and one clock per render by construction and no entry can
    fill an argument wrongly.

    Args:
        user_id: ID of the authenticated user.
        account: The pre-ownership-checked account instance.
        params: The account's :class:`InvestmentParams`, or ``None``.

    Returns:
        The :class:`_ProjectionContext`.
    """
    chart = _load_chart_context(user_id)
    params_by_account = {} if params is None else {account.id: params}
    return _ProjectionContext(
        balance_ctx=chart.balance_ctx,
        current_period=chart.current_period,
        planned_retirement_date=chart.planned_retirement_date,
        params=params,
        current_balance=_resolve_current_balance(
            account, chart.balance_ctx, chart.current_period,
        ),
        contribution=contributions_per_paycheck(
            [account], chart.balance_ctx, params_by_account,
        )[account.id],
        feed=load_payroll_feeds(
            chart.balance_ctx.paychecks(), [account.id], params_by_account,
        )[account.id],
        deductions=load_active_deductions_for_account(user_id, account.id),
        salary_profiles=_load_active_salary_profiles(user_id),
        anchor_as_of=_resolve_anchor_as_of(account),
    )


def _load_planned_retirement_date(user_id: int) -> date | None:
    """Return the user's planned retirement date, or ``None`` if unset (C2).

    **One caller since plan step C2-f2c**, which puts the answer on the shared
    feed (:func:`_load_chart_context`).  It was called directly by both
    :func:`._cards._compute_default_horizon` and
    :func:`._chart._build_chart_markers`, so rendering the dashboard queried
    ``user_settings`` twice for one value -- the redundant-producer shape a
    read pass exists to remove.
    """
    settings = (
        db.session.query(UserSettings)
        .filter_by(user_id=user_id)
        .first()
    )
    return settings.planned_retirement_date if settings else None
