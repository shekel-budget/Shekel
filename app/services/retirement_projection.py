"""
Shekel Budget App -- Retirement Account Projection

The per-account forward projection machinery for the retirement
dashboard, split out of :mod:`app.services.retirement_dashboard_service`
when the readiness rebuild (P1) pushed that module past the 1000-line
ceiling.  Mirrors the :mod:`app.services.year_end_summary_service`
package precedent: a large service surface decomposes into cohesive
single-responsibility modules.

Given a projection context (accounts + period / horizon inputs) this reads
each retirement / investment account forward to the retirement date through
the balance seam (:func:`app.services.balance_at.forward_balances`), at the
assumptions the plan point makes, returning per-account dicts carrying the
displayed balance, the projected balance, the balance at each paycheck's end
(summed into the readiness "your path" chart), the per-account contribution
facts, and the traditional/return metadata the gap calculator and templates
read.

**The projection IS the balance every other page reads, run further** (plan
task plan#4844, ruling plan#4198).  It ran ``growth_engine.project_balance``
from a balance read the day before the current paycheck until then, a second
model of one account: a planned withdrawal never reached it, and nor did
money that settled or a balance entered during the current paycheck (finding
plan#4203).

All functions accept plain data / ORM instances and return plain data.
No Flask imports.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models.account import Account
from app.models.investment_params import InvestmentParams
from app.services import account_service, balance_at, cash_ledger
from app.services.investment_projection import AccountPayrollFeed
from app.services.paycheck_contributions import (
    PaycheckContribution,
    contributions_per_paycheck,
)
from app.services.projection_inputs import PayrollWiring, load_payroll
from app.services.recorded_contributions import transfer_linked_account_ids
from app.services.balance_at import BalanceContext, ProjectionLevers
from app.services.pay_calendar import DerivedPeriod, PeriodWindow


@dataclass(frozen=True)
class RetirementProjectionContext:
    """Read-only inputs shared by the per-account projection helpers.

    Built by :func:`build_projection_context` and threaded through
    :func:`load_projection_batch`, :func:`_resolve_displayed_balances`,
    and :func:`project_accounts_with_batch` so the projection takes one
    parameter instead of eight.  All fields are inputs (no derived
    state); the once-loaded batch data lives in :class:`ProjectionBatch`.

    **The read pass is the FIRST of those inputs, and it replaced the bare
    ``user_id`` this bundle used to carry** (plan step C2-f2d-1, ledger row
    **P43**; what the two-pass render cost is stated once, in
    ``tests/test_arch/test_one_read_pass_per_render/``).  A producer holding
    an id could build its own
    :class:`~app.services.balance_at.BalanceContext`, and this module did.
    Carrying the pass rather than the id also removes the id as a second
    spelling of the owner: it is ``balance_ctx.user_id`` everywhere, so a caller
    cannot hand this bundle a pass for one owner while its queries scope to
    another.

    **The owner's PERIODS are no longer fields** (pay-calendar plan step
    C2-f2d-3).  This bundle carried ``all_periods`` and ``current_period``
    beside the read pass that already derives both -- the pass memoizes the
    calendar, ``saved()`` is memoized on the calendar in turn, and
    ``period_containing`` is a bisect over it -- so two callers threaded values
    a third could have re-derived and nothing reconciled the two.  That is the
    shape ruling **R-PC11** ("How the seam learns WHICH periods to report")
    deleted at plan step C2-c one tier down, and the same measurement applies:
    BOTH callers filled the pair from the same pass, so the only thing the
    arguments could express was a mismatch.  :func:`_periods` and
    :func:`_current_period` read them off :attr:`balance_ctx` at the two places
    that ask.

    Attributes:
        balance_ctx: The read pass this projection runs in -- the owner, the
            baseline scenario, the pinned ``as_of``, the owner's pay CALENDAR,
            and the memos that resolve each loan exactly ONCE for the whole
            render.  Supplied by the caller (ultimately by the route); this
            module builds none, which is what keeps a render to one pass.
        accounts: The active retirement / investment accounts to project.
        planned_retirement_date: The horizon the projection axis runs to, or
            ``None`` -- in which case it runs to the last day the owner's saved
            schedule reaches (:func:`resolve_projection_axis`).
        traditional_type_ids: Account-type IDs that are pre-tax (drives
            each projection's ``is_traditional`` flag).
        return_rate_override: Optional slider-supplied annual return that
            overrides each account's stored ``assumed_annual_return``.

    **The ``employer_salary_basis`` field is GONE** (plan step
    **salary:S3-e-2**, ruling **R-SAL15**).  It carried this page's own
    salary path -- ``pension_calculator.project_profile_salaries`` divided
    by the owner's paycheck count, evaluated at December of each year -- as
    the ``beyond=`` arm the payroll feed fell back to past the owner's saved
    calendar, so ``/retirement`` had a second producer of a projected
    paycheck's gross beside the engine's, differing on AS-OF.  The feed
    prices any period through the engine now, so the arm has nothing to
    answer and the field, ``build_employer_salary_basis`` and
    :func:`build_projection_context`'s fourth parameter all went with it.
    """

    balance_ctx: BalanceContext
    accounts: list[Account]
    planned_retirement_date: date | None
    traditional_type_ids: frozenset[int]
    return_rate_override: Decimal | None


@dataclass(frozen=True)
class ProjectionBatch:
    """Per-request data loaded once and reused across every account.

    Built by :func:`load_projection_batch` so the shared payroll / linkage /
    params / balance queries run a single time rather than once per account.
    Every field is date-independent -- the projection's period axis is a
    separate argument to :func:`project_accounts_with_batch` -- so the P2b
    retire-later probes load ONE batch and re-project it against many
    candidate horizons.

    Attributes:
        payroll: The :class:`~app.services.projection_inputs.PayrollWiring`
            -- WHICH payroll funds WHICH account, every query of it issued
            once (plan step salary:S3-f-2b).  Point-independent like every
            field here, and the reason :attr:`feeds` below is not the whole
            story: the ``/retirement`` picture prices this wiring PER PLAN
            POINT under the raise set the point believes
            (:func:`~app.services.projection_inputs.price_payroll_feeds`:
            no query at the stored set, nor at a probed one since plan step
            salary:X-at-1 -- one tax-series load per profile the first time a
            probed set named it before that) and replaces the feeds on a
            copy of this batch.
        feeds: ``{account_id: AccountPayrollFeed}`` -- what each account's
            payroll puts in per payday and what gross funds its employer
            contribution, both priced by the PAYCHECK ENGINE (plan step
            **salary:R14-b**, ruling **R-SAL2**) under the profiles' STORED
            raises.  It replaced
            ``deductions_by_account``, whose rows the consumer re-priced
            RAISE-BLIND (finding **D45**), and one ``salary_gross_biweekly``
            scalar sizing every match at today's paycheck.  Date-independent
            like every field here: keyed by PAYDAY, so one feed answers every
            candidate horizon a retire-later probe asks.  The retirement
            picture reads its own per-point build over :attr:`payroll` and
            never this one, which had its one page reader in the ``/savings``
            Horizon until plan task plan#4845.
        linked_account_ids: The accounts a transfer pays into, in any status
            (:func:`~app.services.recorded_contributions
            .transfer_linked_account_ids`): half of "is anything linked to
            fund this account", which no amount can answer.
        per_paycheck: ``{account_id: PaycheckContribution}`` -- what the owner
            and the employer put in per paycheck
            (:func:`~app.services.paycheck_contributions
            .contributions_per_paycheck`), total over the projected accounts.
            The current paycheck's, so no plan point moves it.
        params_by_account: :class:`InvestmentParams` keyed by account ID
            (accounts with no params row are absent) -- one ``IN`` query
            replacing the pre-P2 per-account ``first()`` lookups.
        balance_map: The model-from-anchor END-of-current-period balance
            keyed by account ID, total over the projected accounts -- the
            DISPLAYED current balance (and the
            weight in the blended-return average
            :attr:`app.services.retirement_plan.RetirementPicture.blended_return`
            forms), read from the :mod:`app.services.balance_at` seam so it agrees
            with the /savings net-worth tile and the /investment dashboard
            (an account anchored in the past shows its modeled market
            value, not the flat cash-basis contribution total).

    **The READ PASS is deliberately not here, since plan step C2-f2d-1.**  It
    was, on the ground that rebuilding it per probe would throw the
    loan-resolution memos away -- which is true, and which needs no field here
    to satisfy: the pass is an INPUT, so it rides on the input bundle
    (:class:`RetirementProjectionContext`) that every function taking this one
    already takes beside it.  **The P2b probes do NOT reuse ``ctx`` by identity
    -- they ``dataclasses.replace`` it per candidate horizon -- and the pass
    rides through that replace untouched**, which is the whole reason moving it
    off this batch is safe.  Holding it in both places would be one fact under
    two keys, and the two could not even be checked against each other: a batch
    built for one pass is indistinguishable from a batch built for another.
    (Ruling R-AZ is about a PUBLISHED key with no consumer, which this is not;
    the rule here is the plainer one that a fact has one home.)
    """

    payroll: PayrollWiring
    feeds: dict[int, AccountPayrollFeed]
    linked_account_ids: frozenset[int]
    per_paycheck: dict[int, PaycheckContribution]
    params_by_account: dict[int, InvestmentParams]
    balance_map: dict[int, Decimal]


def build_projection_context(
    balance_ctx: BalanceContext,
    planned_retirement_date: date | None,
    return_rate_override: Decimal | None,
) -> RetirementProjectionContext:
    """Load the retirement accounts and assemble the projection context.

    Queries the pass owner's active retirement / investment accounts and the
    pre-tax (traditional) account-type IDs, then bundles them with the
    pay-period and horizon inputs into the read-only context the
    projection helpers consume.

    **The owner comes off the read pass** (plan step C2-f2d-1).  This took a
    bare ``user_id`` and the module then built its own pass from it, which is
    how ``/retirement`` came to hold two; taking the pass instead means the
    owner is stated once for the whole projection and a caller cannot pair one
    owner's pass with another's account query.

    **The two PERIOD arguments are gone** (pay-calendar plan step C2-f2d-3),
    and with them the ``too-many-arguments`` / ``too-many-positional-arguments``
    suppression this signature carried at 6/5.  Both callers filled them off
    the very pass they also passed here, so the pair could express nothing but
    a mismatch; the context reads them off ``balance_ctx`` now, where the
    calendar is memoized for the whole render.  A fence deleted by removing its
    subject rather than by raising a threshold.

    Args:
        balance_ctx: The read pass this projection runs in -- its ``user_id``
            scopes the account query, its ``calendar()`` is the owner's whole
            schedule, its ``as_of`` decides which paycheck is current, and
            every producer below shares its scenario and its memos.
        planned_retirement_date: The projection horizon, or ``None``.
        return_rate_override: Optional slider-supplied annual return.

    Returns:
        A :class:`RetirementProjectionContext` ready for
        :func:`load_projection_batch` and :func:`project_accounts_with_batch`.
    """
    retirement_types = (
        account_service.list_retirement_investment_account_types()
    )
    retirement_type_ids = {rt.id for rt in retirement_types}
    traditional_type_ids = frozenset(
        rt.id for rt in retirement_types if rt.is_pretax
    )
    accounts = (
        db.session.query(Account)
        .filter(
            Account.user_id == balance_ctx.user_id,
            Account.account_type_id.in_(retirement_type_ids),
            Account.is_active.is_(True),
        )
        .all()
    )
    return RetirementProjectionContext(
        balance_ctx=balance_ctx,
        accounts=accounts,
        planned_retirement_date=planned_retirement_date,
        traditional_type_ids=traditional_type_ids,
        return_rate_override=return_rate_override,
    )


def _periods(ctx: RetirementProjectionContext) -> PeriodWindow:
    """Return the owner's whole saved schedule for this projection.

    **Off the read pass, not a field** (pay-calendar plan step C2-f2d-3).  The
    window is memoized on the calendar and the calendar on the pass, so asking
    here costs a dict lookup and cannot answer a different set from the one the
    balance seam reports over in the same render.

    Args:
        ctx: The read-only projection context.

    Returns:
        The :class:`~app.services.pay_calendar.PeriodWindow` over every saved
        period.  Empty for an owner with no pay periods, which the two callers
        branch on.
    """
    return ctx.balance_ctx.reported_periods()


def _current_period(
    ctx: RetirementProjectionContext,
) -> DerivedPeriod | None:
    """Return the SAVED period covering this pass's clock, else ``None``.

    ``period_containing`` rather than ``span_containing``, for the reason
    ``investment_dashboard_service._context._current_period`` gives one package
    over: ``None`` outside the schedule is a real answer both readers branch
    on, and the TOTAL search would hand them a projected period whose
    ``period_id`` is ``None`` -- which :func:`_pick_current_period_balances`
    would then use to index a map keyed by ``budget.pay_periods.id``.

    Args:
        ctx: The read-only projection context.

    **A DERIVATION, where `savings_dashboard_service` holds the same value in a
    FIELD, and the difference is the bundle rather than the value** (an
    adversarial review of pay-calendar plan step C2-f2d-3 asked, correctly, why
    one commit ruled it both ways).  ``_DashboardCoreData`` is built ONCE by a
    loader and read by a dozen producers, so holding one answer is what stops
    two of them pairing one clock with another's calendar.  This context is
    built once and REPLACED per plan point (``dataclasses.replace`` in
    ``retirement_plan._derive_picture``), so a field would be copied forward
    across every retire-later probe and would have to be proven still correct
    at each -- while the pass it derives from is pinned and cannot move.  The
    bisect is over a memoized window and costs no query.

    Returns:
        The covering :class:`~app.services.pay_calendar.DerivedPeriod`, whose
        ``period_id`` is never ``None``, or ``None`` when the pass's clock
        precedes the owner's first payday or lies past their horizon.
    """
    return ctx.balance_ctx.calendar().period_containing(ctx.balance_ctx.as_of)


def project_accounts_with_batch(
    ctx: RetirementProjectionContext,
    batch: ProjectionBatch,
    projection_periods: PeriodWindow,
) -> list[dict]:
    """Project every account over an explicit period axis.

    **The one entry that projects.**  It takes the axis EXPLICITLY rather than
    resolving one, because its plan points differ on exactly that: the retirement
    picture (:func:`app.services.retirement_plan.picture_at`) hands it
    :func:`resolve_projection_axis` of a horizon-shifted context, once per
    candidate retirement date and never re-querying.  The /savings Horizon was
    a second caller, with its own sampling axis, until plan task plan#4845 read
    these accounts through the balance seam directly.  A convenience entry that
    resolved the axis itself lived here until plan step C2-f2d-2 and had no
    ``app/`` caller left once the picture became the one producer.

    Args:
        ctx: The read-only projection context.
        batch: The date-independent per-request inputs from
            :func:`load_projection_batch`.
        projection_periods: The ordered period axis to project over (an
            empty window leaves every account non-projecting).

    Returns:
        One dict per account in ``ctx.accounts``, its keys stated by
        :func:`_projection_of`.
    """
    paths = _balances_along(ctx, batch, projection_periods)
    return [
        _projection_of(acct, ctx, batch, paths[acct.id])
        for acct in ctx.accounts
    ]


def _balances_along(
    ctx: RetirementProjectionContext,
    batch: ProjectionBatch,
    projection_periods: PeriodWindow,
) -> dict[int, list[Decimal]]:
    """Return what each account holds at the END of each axis period.

    ONE forward read of the balance seam for the set, at the assumptions this
    plan point makes: its return override as the annual return, and the
    payroll feeds it believes as the payroll.  Both govern the days after the
    pass's own (:class:`~app.services.balance_at.ProjectionLevers`), so every
    plan starts from one balance today.  Handed the STORED feeds, the payroll
    lever is the stored plan, which is why no case asks whether a probe is on.

    An account with no :class:`InvestmentParams` is read too: it has no return
    to model, and a planned transfer still moves it.

    Args:
        ctx: The read-only projection context.
        batch: The per-request inputs; its ``feeds`` are the plan point's.
        projection_periods: The axis.  Its first period holds the pass's
            ``as_of``, or opens on the owner's first payday when that is still
            ahead, so no end date is in the past.

    Returns:
        ``{account_id: [balance, ...]}``, total over ``ctx.accounts``, each
        list aligned with *projection_periods*.
    """
    return balance_at.forward_balances(
        {acct: batch.balance_map[acct.id] for acct in ctx.accounts},
        ctx.balance_ctx,
        [period.end_date for period in projection_periods],
        {
            acct.id: ProjectionLevers(
                annual_return=ctx.return_rate_override,
                payroll=batch.feeds.get(acct.id),
            )
            for acct in ctx.accounts
        },
    )


def resolve_projection_axis(
    ctx: RetirementProjectionContext,
) -> PeriodWindow:
    """Resolve the period axis this context's projection runs over.

    The owner's OWN paychecks, from the read pass's ``as_of`` to the planned
    retirement date -- or, with no retirement date set, to the last day their
    saved schedule reaches.  Past the saved horizon the calendar projects
    forward at the cadence the owner recorded.

    **Both arms are the same expression since plan step C2-e**, and collapsing
    them is the point.  The horizon arm used to build a SYNTHETIC axis at a
    hardcoded 14-day cadence (``growth_engine.generate_projection_periods``,
    now deleted), which credited an owner ``365/14`` paycheck contributions a
    year whatever their real cadence -- ``$1,300,344.92`` shown against a true
    ``$711,385.70`` for a monthly-paid owner over 20 years (ledger row
    **P20**) -- while the no-horizon arm walked the REAL pay periods.  Two arms
    meant two answers to "when is this owner's next paycheck", and only one of
    them read the schedule.  Now the cadence lives in the calendar, so there is
    no second value to get wrong and no branch to keep in step.

    **The clock is the read pass's, not the process's.**  It used to be
    ``date.today()`` called here, while every balance the projection reads is
    folded at the pass's own -- so a pass that crossed midnight between the two
    reads projected over a window that had moved.
    ``ctx.balance_ctx.as_of`` is the one clock for the whole pass, and since
    plan step C2-f2d-1 the pass arrives on ``ctx`` rather than as a second
    parameter this function could be handed a different one through.

    Args:
        ctx: The read-only projection context.  Its ``balance_ctx`` is the
            read pass: that pass's ``as_of`` opens the window and its memoized
            calendar supplies the paydays, so no query is issued here.

    Returns:
        The :class:`~app.services.pay_calendar.PeriodWindow` to project over.
        **Empty** when the owner has no paydays, and when the horizon is
        already behind ``as_of`` -- a stored retirement date that has aged into
        the past, which the lever page reports as its ``past_horizon`` state
        rather than solving for.
    """
    calendar = ctx.balance_ctx.calendar()
    last_day = (
        ctx.planned_retirement_date
        if ctx.planned_retirement_date
        else calendar.horizon()
    )
    # A horizon already BEHIND the pass's clock is the /retirement lever page's
    # ``past_horizon`` state -- a stored plan date that has aged into the past,
    # which the settings schema refuses to accept anew but cannot un-store.
    # Tested HERE rather than left to the calendar, because this is where that
    # state is known: ``projection_axis`` REFUSES a crossed range (an adversarial
    # code review, 2026-08-14, caught it being folded into the empty answer),
    # and folding a caller's defect into a legitimate empty answer is the hole
    # ``overlapping`` refuses to leave open one level down.
    if last_day is None or last_day < ctx.balance_ctx.as_of:
        return PeriodWindow(periods=())
    return calendar.projection_axis(ctx.balance_ctx.as_of, last_day)


def load_projection_batch(
    ctx: RetirementProjectionContext,
) -> ProjectionBatch:
    """Load the per-request data shared across all account projections.

    Runs the payroll, transfer-linkage, investment-params and entries-aware
    balance queries a single time (F-22 / Commit 18 for the shared batch
    loaders) so the per-account loop does no repeated I/O.  Everything loaded
    here is date-independent, so the P2b probes reuse one batch across every
    candidate retirement date.

    **It opens no read pass, since plan step C2-f2d-1** (ledger row **P43**).
    This function called ``BalanceContext.build`` -- a LEAF manufacturing the
    object that is supposed to be pinned once at the door -- which is what put
    a second pass, with a second reading of the clock, inside every
    ``/retirement`` and ``/savings`` render.  The pass now arrives on ``ctx``
    and there is no default to fall through to, so a second one cannot be
    opened here by omission.

    Args:
        ctx: The read-only projection context, carrying the read pass whose
            scenario scopes the linkage query and whose memos every balance
            and contribution read here shares.

    Returns:
        A :class:`ProjectionBatch` with all shared inputs.
    """
    account_ids = [a.id for a in ctx.accounts]
    period_ids = [p.period_id for p in _periods(ctx)]

    # One IN query for the params rows (P2: replaces the per-account
    # ``first()`` inside the loop so probes never re-query).  Guarded so an
    # account-less user issues no ``IN ()`` against PostgreSQL.
    params_by_account: dict[int, InvestmentParams] = {}
    if account_ids:
        for params in (
            db.session.query(InvestmentParams)
            .filter(InvestmentParams.account_id.in_(account_ids))
            .all()
        ):
            params_by_account[params.account_id] = params

    # **The paycheck ENGINE prices each account's payroll feed** (plan step
    # salary:R14-b, ruling R-SAL2), replacing the deduction rows the consumer
    # re-priced raise-blind (D45) and one
    # ``income_service.get_current_gross_biweekly`` scalar.  That resolver
    # defaulted to ``date.today()``, so C2-f2d-1 had to thread the pass's
    # ``as_of`` to stop it reading a clock of its own twice per render; the
    # feed reads no clock at all, because the PERIOD is the clock.
    # The PASS's paycheck pricer -- shared with every balance-seam read this
    # render makes, so a payday is priced once per profile rather than once
    # per reader.  The P2b retire-later probes reuse this batch across
    # candidate horizons, so it is read many times per render.
    # The WIRING is kept beside the feeds it prices (plan step salary:S3-f-2b)
    # so the retirement picture can price the same accounts under another
    # raise set without re-issuing a query -- through the composed door's own
    # body, so the owner is read off the pricer's calendar here as there.
    payroll, feeds = load_payroll(
        ctx.balance_ctx.paychecks(), account_ids, params_by_account,
    )

    return ProjectionBatch(
        payroll=payroll,
        feeds=feeds,
        linked_account_ids=transfer_linked_account_ids(
            ctx.balance_ctx.scenario_id, account_ids, period_ids,
        ),
        per_paycheck=contributions_per_paycheck(
            ctx.accounts, ctx.balance_ctx, params_by_account,
        ),
        params_by_account=params_by_account,
        # The balance at the current period's end, so it agrees with /savings
        # and the /investment dashboard.  It is also the projection's first
        # point: the forward read runs on from it.
        balance_map=_resolve_displayed_balances(ctx),
    )


def _resolve_displayed_balances(
    ctx: RetirementProjectionContext,
) -> dict[int, Decimal]:
    """Resolve each account's DISPLAYED current balance.

    The model-from-anchor balance from the :mod:`app.services.balance_at` seam
    (:func:`~app.services.balance_at.build_maps`) read at the current period, so
    the per-account "current balance" (and the weight in the blended-return
    average the retirement picture forms) matches the /savings
    net-worth tile and the /investment dashboard (the cross-page invariant: an
    account anchored in the past shows its modeled market value, not the flat
    cash-basis contribution total).

    With no pay periods the seam has nothing to project over, so the honest
    figure is the last balance the user asserted, read from the assertion
    itself.

    Args:
        ctx: The read-only projection context, carrying the read pass this
            reads the seam through.

    Returns:
        ``{account_id: displayed balance}``, total over ``ctx.accounts``.
    """
    # The no-baseline arm of this guard went at plan step X-v2 (ruling R-BW):
    # the seam raises and one application-level handler answers, so this
    # producer decides only what it models -- a user with no pay periods.
    if not _periods(ctx):
        return {
            acct.id: cash_ledger.resolve_anchor(acct).balance
            for acct in ctx.accounts
        }
    return _pick_current_period_balances(
        ctx,
        balance_at.build_maps(ctx.accounts, ctx.balance_ctx),
    )


def _pick_current_period_balances(
    ctx: RetirementProjectionContext,
    maps_by_account: dict[int, dict[int, Decimal]],
) -> dict[int, Decimal]:
    """Pick each account's current-period balance from its per-period map.

    The current-period extractor for the model-from-anchor map
    :func:`_resolve_displayed_balances` builds: a per-account
    ``period_id -> balance`` map read at the current period.

    **Both of its fallbacks to a stored balance are gone** (plan step X-f1c3a).
    The "account absent from *maps_by_account*" arm covered an account with no
    anchor period, a state the schema forbade and the column no longer exists to
    express (finding N-73) -- ``build_maps`` is TOTAL, so the account and its
    period column are both INDEXED, and a missing key is a loader defect rather
    than a display state.  The "no current period" arm returned the last balance
    the user ASSERTED under a heading that says what the account holds now, and
    now reads the seam at ``as_of`` instead (ruling R-EM): the seam takes a DATE,
    and the period was only ever a way of supplying one.

    Args:
        ctx: The read-only projection context -- its ``balance_ctx.as_of`` is
            the valuation date when no period contains today.
        maps_by_account: ``{account_id: period_id -> Decimal}``, total over
            ``ctx.accounts``.

    Returns:
        A mapping of account ID to its current-period balance.
    """
    current_period = _current_period(ctx)
    if current_period is None:
        return {
            acct.id: balance_at.balance_at(
                acct, ctx.balance_ctx, ctx.balance_ctx.as_of,
            )
            for acct in ctx.accounts
        }
    return {
        acct.id: maps_by_account[acct.id][current_period.period_id]
        for acct in ctx.accounts
    }


def _projection_of(
    acct: Account,
    ctx: RetirementProjectionContext,
    batch: ProjectionBatch,
    path: list[Decimal],
) -> dict:
    """Assemble one account's projection dict from its balances along the axis.

    Contribution linkage and the per-paycheck figures are facts about the
    account today, so they are stated whether or not there is an axis to
    project over, and an account with no :class:`InvestmentParams` still
    reports "none linked" when no deduction and no transfer feed it (finding
    D2's design half).

    Args:
        acct: The account.
        ctx: The read-only projection context.
        batch: The shared per-request projection inputs.
        path: The account's balance at each axis period's end
            (:func:`_balances_along`); empty when there is nothing to project
            over, and the projected balance is then today's.

    Returns:
        A projection dict with keys ``account``, ``current_balance``,
        ``projected_balance`` (the last of *path*), ``is_traditional``,
        ``annual_return_rate`` (the return the projection ran at, or ``None``
        when nothing was projected or the account states no return),
        ``path`` (*path* itself), ``employee_per_period`` /
        ``employer_per_period`` (the contribution facts for the accounts
        table), ``none_linked``, and ``annual_contribution_limit`` (the
        account's stored annual cap, or ``None`` for no-params / uncapped
        accounts -- the P2a headroom input).
    """
    params = batch.params_by_account.get(acct.id)
    balance = batch.balance_map[acct.id]
    per_paycheck = batch.per_paycheck[acct.id]
    if params is None or not path:
        annual_return = None
    elif ctx.return_rate_override is not None:
        annual_return = ctx.return_rate_override
    else:
        annual_return = params.assumed_annual_return
    # PRESENCE, not contribution -- on BOTH halves.  An account whose every
    # contribution is Cancelled still HAS one linked, and so does one whose
    # payroll deduction currently prices at $0.00; telling either owner to
    # link a feed would be wrong, and an amount cannot say which it is.
    feed = batch.feeds.get(acct.id, AccountPayrollFeed.absent())
    none_linked = (
        not feed.is_payroll_linked
        and acct.id not in batch.linked_account_ids
    )
    return {
        "account": acct,
        "current_balance": balance,
        "projected_balance": path[-1] if path else balance,
        "is_traditional": acct.account_type_id in ctx.traditional_type_ids,
        "annual_return_rate": annual_return,
        "path": path,
        "employee_per_period": per_paycheck.employee,
        "employer_per_period": per_paycheck.employer,
        "none_linked": none_linked,
        "annual_contribution_limit": (
            params.annual_contribution_limit if params is not None else None
        ),
    }
