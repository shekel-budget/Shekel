"""
Shekel Budget App -- Savings Cockpit: long-horizon net-worth producer.

The server-side data producer for the Accounts / Net-Worth cockpit's
``Horizon`` range (P-AC1 Loop B P1): an ANNUAL net-worth composition +
net-trajectory series that runs from today out to the horizon domain end
(the last loan payoff plus one year, rounded to year end; a loan-free user
gets a fixed :data:`_LOAN_FREE_HORIZON_YEARS`-year window), plus the
milestone flags a long chart raises (loan payoffs, debt-free, and every
``$500k`` net-worth crossing).

Where the ``2 years`` range (:func:`.._net_worth.compute_net_worth_series`)
sums the engine-real biweekly period balances, this range models a distance
the real pay-period calendar does not reach.  Each account is valued by ONE of
two producers, chosen by its category (:data:`_ENGINE_CATEGORIES`):

* **Retirement and Investment accounts REUSE the /retirement engine** verbatim
  (:func:`app.services.retirement_projection.build_projection_context` plus
  the ``project_accounts_with_batch`` probe seam over the OWNER'S OWN pay
  periods to the horizon end), sampled annually -- so each account's series is
  the engine's own projection, never a parallel model (ruling R-U, plan#39).
  The employer base is the paycheck engine's own gross for every period of the
  axis since plan step **salary:S3-e-2** -- the engine's inside the saved
  calendar and a HELD paycheck past it from **salary:R14-b** until then, and a
  constant before that.  See :func:`_engine_held` for what each change moved
  and for the P-AC1 oracle figure the first retired.
* **Every other account -- cash, interest savings, a Property, every debt --
  reads the balance seam's forward view** (ruling plan#4134):
  :func:`app.services.balance_at.forward_balances`, one call for the set,
  answers what each account HOLDS at every sample by the seam's own
  kind-correct rule.  A configured loan follows its forward plan fold; every
  other account its event replay: its planned rows, then, past the owner's
  last saved paycheck, the rows its recurring items would write (plan#1097's
  estimated tier), plus whatever modelled tier its parameters put on it (an
  interest account's interest, a Property's appreciation).  So a planned move
  between two of these accounts is read on both, and a card payment funded
  from checking no longer reads as a net-worth gain (finding BAL-520).  The
  two legs of a loan payment can still land on different days: checking pays
  it in the pay period it is filed in, while the loan's principal drops on
  the installment's due date, so a sample valued between the two reads the
  payment as a loss (finding plan#4268, owned by plan#1081).  See
  :func:`_seam_held`.

  **The Horizon held a growth model of its own until plan task plan#4147**:
  each asset's today balance compounded to the sample at its ``apy`` or
  ``annual_appreciation_rate``, with plain cash flat.  It read no planned row,
  so only the liability side of a move between two accounts counted, and it
  was a second interest formula beside the seam's.

  **The loan asymmetry the Horizon always had (a loan amortizes, checking holds
  flat) ends wherever a recurring transfer pays the loan.**  Inside the saved
  calendar checking pays each loan payment the plan records, the two legs of
  one transfer.  Past the owner's last saved paycheck checking's estimated
  tier pays each payment the loan's own forward plan walks from that
  transfer, read off that plan (:mod:`app.services.balance_at._cash_estimate`),
  so the loan and the account paying it read one figure and the payments stop
  at the payoff.  A loan no recurring transfer pays still amortizes by its
  contract's own installments, with no account paying them.  Until plan#1097
  merged, checking held its last balance past the saved calendar while the
  loans it paid kept amortizing.

Both ranges sum their bands and ``net`` through ONE reduction,
:func:`.._net_worth._composition_series` (ruling plan#4135): a liability's band
is what it OWES (:func:`app.services.liability_sign.owed` of what it holds) on
both, and the composition reconciles to ``net`` by construction.

The today point (index 0) is each account's real today balance, so the horizon
net at index 0 equals the net-worth hero and the ``2 years`` series' current
point by construction.  Every later sample is labelled with its year end and
valued, on every band, at the end of the pay period holding that year end, or
on the year end itself where no pay period holds it (ruling plan#4139,
:func:`_build_frame`), so both producers value one sample on one day.

No Flask imports; every function takes plain data (the loaded core data, the
per-account :class:`~.._types.AccountProjection` values, each carrying its own
resolved category) and returns plain ``Decimal`` / ``dict`` data the route
serializes at the presentation boundary.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from app.enums import AcctCategoryEnum
from app.services import balance_at, retirement_projection
from app.services.pay_calendar import DerivedPeriod, PeriodWindow
from app.services.savings_dashboard_service._debt_line import (
    debt_line_loans,
    loan_payoff_outlook,
)
from app.services.savings_dashboard_service._net_worth import (
    _composition_series,
)
from app.services.savings_dashboard_service._types import AccountProjection

if TYPE_CHECKING:
    from app.services.savings_dashboard_service._types import _DashboardCoreData

# The horizon window for a user with no active amortizing loans: with no
# payoff to anchor the "last payoff + 1 year" domain, the chart shows a fixed
# forward decade so it still reads as a long-term view.
_LOAN_FREE_HORIZON_YEARS = 10

# Net-worth milestone flags fire at each whole multiple of this step the net
# trajectory crosses inside the domain (D11 structural markers).
_MILESTONE_NET_STEP = Decimal("500000")
_ONE_MILLION = Decimal("1000000")
_ONE_THOUSAND = Decimal("1000")

# The debt-free flag's label, named here because a milestone's label is now its
# only handle (plan step X-s1, ruling R-BC).  The per-loan payoff label is
# interpolated inline at its one site rather than given a constant of its own:
# it has no second reader to keep in step, and a named constant with one use is
# the speculative shape this step exists to remove.  A milestone dict carried a
# machine ``kind`` until X-s1; nothing in ``app/`` read it -- the serializer
# copied it into the payload and the client's flag plugin never looked at it --
# so it was a published key with no consumer, which is finding N-100's own
# defect one level down.  Deleting it leaves the label as the identity, and a
# label a test matches on must come from HERE rather than be re-typed at the
# assertion: plan step X-q3 renamed the debt-free flag ("Debt-free" -> the
# string below) and a hand-typed copy in a test would have gone silently stale.
#
# **The two labels CAN collide, and that is ruled acceptable** (developer,
# 2026-07-28, finding N-110): "<name> paid off" equals this string exactly for
# an account a user names "All loans".  Two flags at two dates are two true
# statements and the chart draws both; DROPPING one to keep labels unique would
# hide a real payoff, which is the worse failure.  What a collision breaks is a
# consumer that identifies a flag by its label ALONE -- so identify one by the
# ``(label, date)`` PAIR, which is unique by construction because a per-loan
# flag fires only strictly before the debt-free date.  Pinned by
# ``TestAMilestoneLabelCanCollide``; re-adding a machine ``kind`` was rejected
# on the same ground X-s3 deleted ``DtiMetrics.gross_monthly_income``: a field
# whose only consumer is a test is a field with no consumer.
_DEBT_FREE_MILESTONE_LABEL = "All loans paid off"

# The most milestone flags the chart's two staggered lanes stay readable
# with (P-AC1 ruling: "flag count capped for lane readability").  The cap
# bounds the net-worth crossings -- the only unbounded set, since a very
# wealthy trajectory crosses many $500k levels; the structural flags (loan
# payoffs + debt-free) are naturally bounded by the user's loan count and
# are always shown in full, filled first.
_MILESTONE_CAP = 8

# The account categories the /retirement engine projects: the two its own
# account query selects (``account_service.list_retirement_investment_account_types``).
# Every account of any other category reads the balance seam's forward view
# (:func:`_seam_held`), so the two producers are one predicate and its
# complement, and every account on the page is valued by exactly one of them.
#
# **The category ENUM, not the band key** (plan task plan#4147).  This was
# ``_ENGINE_BANDS = ("retirement", "investment")``, two display keys spelled a
# second time, with ``_PARAM_GROWTH_BANDS`` derived from it so the three band
# producers of that design would exhaust the composition (plan step X-t5).  The
# producers route ACCOUNTS now and the one reduction both ranges share sums
# every account into its own band, so no band list is left here to fall out of
# step with the vocabulary, and a mistyped member is an ``AttributeError`` at
# import rather than a 401(k) moved silently off the engine.  A member LEFT
# OUT still moves its accounts silently, to the seam's own model of their
# growth; ``test_horizon.py`` grades each member against the engine, a
# Retirement and an Investment account that grow, and each fails with its
# member removed (plan#1112's adversarial review, finding M1).
_ENGINE_CATEGORIES = frozenset({
    AcctCategoryEnum.RETIREMENT,
    AcctCategoryEnum.INVESTMENT,
})


@dataclass(frozen=True)
class _HorizonFrame:
    """The horizon's shared time frame, threaded through the band builders.

    A cohesive value object bundling the axis-related inputs every band
    builder reads, so each helper takes one ``frame`` argument rather than
    parallel ones.  Built once per render by :func:`_build_frame`; every field
    derives from ``today`` and the resolved ``horizon_end``.

    Attributes:
        today: The producer's as-of date (the index-0 "Today" sample and the
            projection axis start); equals ``sample_dates[0]``.
        horizon_end: The domain end (a year end); equals ``sample_dates[-1]``.
        sample_dates: The annual sample dates -- ``today`` followed by each
            calendar year end through ``horizon_end`` -- the output columns
            and the chart's labels.  A band is valued ON a year end only where
            no pay period holds it; see :attr:`valuation_periods`.
        axis: The OWNER'S OWN paychecks from :attr:`today` to
            :attr:`horizon_end`, projected past their saved schedule at the
            cadence they recorded
            (:meth:`~app.services.balance_at.BalanceContext.projection_axis`).
            The /retirement engine projects over it.  **It was a SYNTHETIC
            14-day axis until plan step C2-e** -- so a monthly-paid owner's
            retirement band was credited ``365/14`` paycheck contributions a
            year, ledger row **P20**.
        valuation_periods: Parallel to :attr:`sample_dates`: the
            :attr:`axis` period whose END values each sample on every band
            (ruling plan#4139), or ``None`` where the sample is valued on its
            own date.  The engine reads the period's own row
            (:func:`_sample_projection`) and the seam reads its end date
            (:attr:`valuation_dates`), so the two producers value one sample
            on one day.  See :func:`_build_frame` for each ``None``.
    """

    today: date
    horizon_end: date
    sample_dates: list[date]
    axis: PeriodWindow
    valuation_periods: list[DerivedPeriod | None]

    @property
    def valuation_dates(self) -> list[date]:
        """Return the day each sample is valued on, parallel to :attr:`sample_dates`.

        The end date of each sample's :attr:`valuation_periods` entry, and the
        sample's own date where that entry is ``None``.  It is the date list
        the seam's forward view reads (:func:`_seam_held`), whose splice
        answers :attr:`today` with each account's own today figure.

        Returns:
            One date per sample, each on or after :attr:`today`.
        """
        return [
            sample_date if period is None else period.end_date
            for sample_date, period in zip(
                self.sample_dates, self.valuation_periods, strict=True,
            )
        ]


def _build_frame(
    ctx: balance_at.BalanceContext, horizon_end: date,
) -> _HorizonFrame:
    """Build the horizon's time frame: its samples, its axis and each sample's valuation day.

    **Every band values a sample at the end of the pay period holding it**
    (ruling plan#4139), and this is the one place that period is found.  The
    /retirement engine's rows are per pay period, so it can answer only at a
    period's end; the seam answers any day.  Until plan task plan#4149 the
    seam read the year end itself while the engine read the end of the period
    holding it, a few days apart, so a planned transfer into a 401(k) due in
    that gap read as a gain at that one sample: the 401(k) held it and checking
    had not paid it yet.

    Two samples are valued on their own date instead, each marked ``None``:

    * **Index 0**, today itself: each account's own today balance, the figure
      the net-worth hero sums (:func:`.._tile.tile_balance_on`).  For every
      account but a configured loan that is the current pay period's end when
      a saved period holds today, and the seam's figure at today itself when
      none does; a configured loan's is today's balance.
    * **A year end before the owner's first payday**, which no axis period
      holds: the axis opens on that payday
      (:meth:`~app.services.pay_calendar.PayCalendar.projection_axis`'s
      clamp), so a new owner whose first paycheck is still ahead can have a
      Dec 31 under no period.  The seam answers that Dec 31 exactly, an
      in-flight purchase landing before it included (it lands on the day
      after today at the earliest, ruling R-BAL77, in no pay period).  The
      engine holds nothing before its axis and carries its seed flat to it
      (:func:`_sample_projection`).  The two cannot split a transfer there:
      a transfer lands inside the pay period it is filed in
      (:meth:`~app.services.pay_calendar.DerivedPeriod.attribution_day`), and
      every period opens on or after the first payday.

    A year end inside the CURRENT period is valued at that period's end.  For
    an account the seam values, other than a configured loan, that equals
    index 0 when a saved period holds today; when none does, index 0 is the
    seam's figure at today itself, and the two differ by whatever lands
    between today and that period's end.  An engine account's year end reads
    the engine's own row for that period (:func:`_sample_projection`), a
    different producer from the one index 0 reads.

    Args:
        ctx: The render's one read pass: its ``as_of`` is the frame's today
            and its memoized calendar the axis's source (plan step C2-e), so
            this render derives the calendar once.
        horizon_end: The resolved domain end, a year end
            (:func:`_resolve_horizon_domain`).

    Returns:
        The :class:`_HorizonFrame`.
    """
    today = ctx.as_of
    sample_dates = _build_sample_dates(today, horizon_end)
    axis = ctx.calendar().projection_axis(today, horizon_end)
    return _HorizonFrame(
        today=today,
        horizon_end=horizon_end,
        sample_dates=sample_dates,
        axis=axis,
        valuation_periods=[
            None if sample_date <= today else axis.containing(sample_date)
            for sample_date in sample_dates
        ],
    )


def _resolve_horizon_domain(
    account_data: list[AccountProjection], today: date,
) -> tuple[date, date | None]:
    """Resolve the horizon domain end and the debt-free flag's date.

    The domain runs to the payoff of the user's last debt-line loan plus one
    year, rounded up to that year's end (so the final sample lands on a year
    end).  The payoff is NOT derived here: it is
    :func:`~.._debt_line.loan_payoff_outlook`, the ONE derivation the cockpit
    caption and the dashboard debt track read as well (plan step X-q), so the
    flag this chart plants and the caption beside it cannot come from two
    membership rules -- which is exactly how they came to be 19 years apart on
    the developer's own data (finding N-98).

    **This producer applies one rule of its own, and it is a RENDERING
    constraint rather than a second opinion**: the axis is today-forward, so a
    payoff that is not in the future cannot size a domain and cannot carry a
    flag -- :func:`app.routes.savings._milestone_axis_x` clamps a target at or
    before ``dates[0]`` to index ``0.0``, so the flag would be planted on the
    "Today" sample rather than on the month the loan actually cleared.  The
    outlook legitimately reports such a date -- an overdue-but-still-projected
    installment that clears the loan folds at a past DUE date, developer ruling
    at plan step X-q -- and this falls back to the fixed
    :data:`_LOAN_FREE_HORIZON_YEARS`-year window for it, exactly as it does
    when there is no date at all.  The caption on the same page reports the
    date either way, which is the ruling's other half.

    **This answers what the AXIS needs and nothing else** (plan step X-q2,
    finding N-100).  The three states the ``None`` date covers -- no loans at
    all, a loan that never clears, and a payoff already behind us -- belong to
    :class:`~.._debt_line.LoanPayoffOutlook`, which is where they are derived;
    the cockpit footer beside this chart renders the same distinction off the
    :class:`~.._debt_line.LoanPayoffOutlook` the debt summary carries WHOLE
    (plan step X-s3 closed finding N-104's field-by-field copy this sentence
    used to describe; corrected at X-t5).  This returned a
    third ``is_loan_free`` element until X-q2; nothing ever read it, and a
    producer republishing another module's derived property is the copy ruling
    R-AW deleted from the projection dict one layer down.

    Args:
        account_data: The per-account projections (a configured loan carries a
            :class:`~.._types.LoanDetail`).
        today: The producer's as-of date.

    Returns:
        ``(horizon_end, debt_free_date)`` -- the year-end domain end, and the
        last FUTURE payoff date (``None`` when loan-free, when a debt-line loan
        never clears, and when the only payoff is already past; a caller that
        must tell those apart reads the outlook, not this).
    """
    outlook = loan_payoff_outlook(account_data)
    if outlook.all_clear_on is None or outlook.all_clear_on <= today:
        return date(today.year + _LOAN_FREE_HORIZON_YEARS, 12, 31), None
    return date(outlook.all_clear_on.year + 1, 12, 31), outlook.all_clear_on


def _build_sample_dates(today: date, horizon_end: date) -> list[date]:
    """Build the annual sample dates: today, then each year end to the domain.

    ``today`` anchors the series at the real current net worth (the hero);
    the subsequent points are the December 31 of each year through
    ``horizon_end``, so the final point coincides with the domain end (a year
    end) and, for the retirement bands, the /retirement projection horizon.
    A year end that is not strictly after ``today`` is dropped, so a run
    exactly on December 31 does not duplicate the anchor.

    Args:
        today: The anchor date (index 0).
        horizon_end: The domain end (a December 31).

    Returns:
        The chronological sample dates, ``today`` first and ``horizon_end``
        last.
    """
    year_ends = [
        date(year, 12, 31)
        for year in range(today.year, horizon_end.year + 1)
    ]
    return [today] + [d for d in year_ends if d > today]


def _sample_projection(
    balance_by_index: dict[int, Decimal],
    today_value: Decimal,
    frame: _HorizonFrame,
) -> list[Decimal]:
    """Sample a per-axis-period balance map at the frame's valuation periods.

    The sampler for the /retirement engine band: each sample reads the
    projected end balance of its valuation period, the axis period holding
    that year end (:attr:`_HorizonFrame.valuation_periods`), and a sample with
    none reads the account's real *today_value*: index 0, so the series starts
    at the hero, and a year end before the owner's first payday.  An axis
    period absent from *balance_by_index* (a non-projecting account, whose
    engine rows are empty) falls back to *today_value* -- a flat carry.

    **Keyed on ``period_index``, and that is not interchangeable with the id**
    (plan step C2-e, ledger row **P21**).  Every period past the owner's saved
    horizon is a PROJECTION and carries ``period_id = None`` -- over a 20-year
    axis that is 471 of 523 periods sharing one key, so an id-keyed map
    collapses the whole projected tail onto its last entry.  The ordinal is
    unique across a mixed saved/projected window because the projection
    continues the sequence.

    **The containment search is the window's own** since the same step, and
    since plan task plan#4149 it runs once per sample in :func:`_build_frame`,
    whose answer the seam's forward view reads as well.  This module carried a
    local scan-with-forward-clamp (``_period_id_at``) -- the SEVENTH
    implementation of "which pay period contains this date" that ledger row
    **P6** counts, and the one an AST census structurally could not see
    because it keyed on the containment predicate.  It existed because the
    synthetic axis periods carried no ordinal to search by; they do now.

    These series are period-granular: a year-end sample reads the pay period's
    END balance, a few days past December 31, and so does every other band
    (ruling plan#4139).  The seam's forward view (:func:`_seam_held`) read the
    exact December 31 until plan task plan#4149, so a planned transfer into a
    401(k) due inside that gap read as a gain at that one sample.

    Args:
        balance_by_index: ``{period_index: Decimal end balance}`` for one
            account's projection over ``frame.axis``.
        today_value: The account's real balance today (the index-0 point and
            the flat-carry fallback).
        frame: The horizon time frame.

    Returns:
        The account's balance at each of ``frame.sample_dates``, valued at
        its valuation period's end.
    """
    return [
        today_value if period is None
        else balance_by_index.get(period.period_index, today_value)
        for period in frame.valuation_periods
    ]


def _engine_held(
    core: "_DashboardCoreData",
    account_data: list[AccountProjection],
    frame: _HorizonFrame,
) -> dict[int, list[Decimal]]:
    """Project each retirement and investment account via the /retirement engine.

    Reuses the retirement dashboard's own context builder and the
    ``project_accounts_with_batch`` probe seam over the horizon axis, so each
    account's series is the engine's projection, never a parallel model.  *Its
    band EQUALLED the ret_probe oracle the P-AC1 ruling anchored on --
    $1,187,745.83 at 2049-12-31 -- and plan step salary:R14-b made that
    unreproducible through this path; see the paragraph on the employer base
    below.*  Each account's per-period rows are sampled annually.

    **The today point is the account's ``current_balance`` from
    *account_data***, the figure the hero sums, threaded in as
    :func:`_seam_held` threads its own, so the band starts at the hero's
    retirement / investment subtotal by construction.  It was the engine's own
    ``projection["current_balance"]`` until plan#1112's adversarial review
    (finding L3): a second read of the same rule, the current pay period's
    column or the seam at today where no saved period holds today, which agreed
    with the hero's by reading alone.

    **It answers per ACCOUNT, not per band** (plan task plan#4147, ruling
    plan#4135).  It was ``_retirement_investment_bands`` and summed each
    account into its category band itself; the bands are summed now by the one
    reduction both ranges share (:func:`.._net_worth._composition_series`),
    beside every account :func:`_seam_held` values.

    **The employer-contribution base stopped being CONSTANT at plan step
    salary:R14-b, and this paragraph asserted the opposite until then.**  It
    read "held CONSTANT (``employer_salary_basis`` is ``None``), which is what
    the ruled oracle used and what every net-worth consumer does".  From
    R14-b to salary:S3-e-1 the engine's own per-payday gross priced the
    saved calendar and a HELD paycheck priced the tail past it; since plan
    step **salary:S3-e-2** the engine prices every period of this axis and
    the ``employer_salary_basis`` argument no longer exists (ruling
    **R-SAL15**).  The P-AC1 oracle figure this paragraph quoted
    ($1,187,745.83 at 2049-12-31) was measured against the constant base and
    is not reproducible through this path any more.  It is stated as HISTORY
    where it appears above rather than restated at a number nobody has
    re-measured.  *An earlier draft of this sentence said the figure was
    "removed" while it was still asserted as a live equality four paragraphs
    up -- a fix describing itself, which is the class round three caught.*

    **The two bands no longer share a growth MODEL**
    (plan step X-g2b): the ``2 years`` band is the per-period balance map, which
    is now the daily event replay, while this Horizon band still projects
    forward through ``growth_engine`` -- ruling R-U keeps the engine for the
    forward what-if and moves only the balance-at-T half.  What they share is
    their TODAY point (both read the seam's modelled value there) and, since
    salary:R14-b, the ENGINE-PRICED employer base rather than a constant one
    -- so the two ranges of one chart still meet where they touch, and they
    now meet by pricing the same paycheck rather than by both being flat.
    **And this band and /retirement's readiness page price the same employer
    base on every payday since plan step salary:S3-e-2.**  Between R14-b
    and then the two differed past the saved calendar -- /retirement
    supplied its own December-of-year salary path (fork F3) where this band
    held the last real paycheck -- after salary:S3-c (ruling **R-SAL11**)
    had already given both the same raise-termination rule.  The payroll
    feed prices any period through the paycheck engine now, so the
    difference in REACH and the AS-OF difference both went with that page's
    own path.

    The engine is skipped entirely (returning nothing) when the user has no
    retirement or investment account, so a loan- or cash-only user pays for
    none of its queries.

    **It reuses the page's OWN read pass** (plan step C2-f2d-1, ledger row
    **P43**).  The engine used to build a second
    :class:`~app.services.balance_at.BalanceContext` from a ``user_id`` this
    function was handed beside ``core``, so a ``/savings`` render held two
    passes and derived the owner's pay calendar three times.  The owner is
    ``core.balance_ctx.user_id``, so the id parameter went with the second pass.

    **The second pass reached the DOLLARS here by two channels**, and an earlier
    report of this leaf said it reached none (adversarial design review,
    2026-08-16).  The AXIS was never one of them -- ``frame.axis`` is built from
    the page's pass and handed to ``project_accounts_with_batch`` directly, so
    ``resolve_projection_axis`` never ran.  But the second pass's ``as_of`` was
    the VALUATION date behind ``projection["current_balance"]`` whenever no
    period contains today (``_pick_current_period_balances``), and that figure
    was this band's index-0 point (finding L3, above) while ``frame.today``
    came from the other pass -- against the module's own "index 0 equals the
    net-worth hero" invariant.
    And ruling R-G's forward clamp (``_cash_fold._assemble``) dates every still
    -projected row from ``as_of``, so the balance map is a function of it too.
    Both priced ``$0.00`` on the developer's data only because the three
    investment accounts hold zero transaction rows (ruling R-R's measurement),
    which is conventions rule 8's case rather than an argument.

    Args:
        core: The loaded dashboard core data (periods + current period), whose
            ``balance_ctx`` is the render's one read pass -- it names the owner
            whose retirement / investment accounts the engine loads.
        account_data: The per-account projections; each carries its own
            resolved :attr:`~.._types.AccountProjection.category`, which this
            reconciles the ENGINE's account set against (see below), and the
            ``current_balance`` its index 0 reads.
        frame: The horizon time frame (its ``horizon_end`` is the projection
            horizon, its ``axis`` the explicit period axis).

    Returns:
        ``{account_id: [Decimal held at each of frame.sample_dates]}`` for each
        account the engine projects whose category is one of
        :data:`_ENGINE_CATEGORIES`; empty when the owner has none.
    """
    # Each engine account's today figure, the one the hero sums, keyed by id:
    # its keys are the accounts the page routes here, and its values are what
    # index 0 reads, threaded as :func:`_seam_held` threads its own.
    today_held = {
        ad.account.id: ad.current_balance for ad in account_data
        if ad.category in _ENGINE_CATEGORIES
    }
    if not today_held:
        return {}

    # The last arg is return_rate_override, None: no slider override.  The
    # employer base is the paycheck engine's own gross for every period of
    # this axis, past the owner's saved calendar included (plan step
    # salary:S3-e-2; see the docstring for what stood here before).
    ctx = retirement_projection.build_projection_context(
        core.balance_ctx, frame.horizon_end, None,
    )
    batch = retirement_projection.load_projection_batch(ctx)
    projections = retirement_projection.project_accounts_with_batch(
        ctx, batch, frame.axis,
    )
    held: dict[int, list[Decimal]] = {}
    for projection in projections:
        account = projection["account"]
        if account.id not in today_held:
            # The engine selects its own accounts by a category filter in
            # ``account_service``, the same two categories as
            # :data:`_ENGINE_CATEGORIES` by reading, so this does not fire.  It
            # keeps an account the page routes to :func:`_seam_held` from being
            # valued by two producers.
            continue
        balance_by_index = {
            row.period.period_index: row.end_balance
            for row in projection["projection_rows"]
        }
        held[account.id] = _sample_projection(
            balance_by_index, today_held[account.id], frame,
        )
    return held


def _seam_held(
    core: "_DashboardCoreData",
    account_data: list[AccountProjection],
    frame: _HorizonFrame,
) -> dict[int, list[Decimal]]:
    """Read every account the engine does not project through the seam's forward view.

    Cash, interest savings, a Property and every debt (ruling plan#4134): ONE
    :func:`app.services.balance_at.forward_balances` call for the set answers
    what each account HOLDS at every sample date, by the seam's own
    kind-correct rule, so this module holds no growth model and no balance-at-T
    boundary rule of its own.  A planned row between two of these accounts is
    read on both, because both are folds of the same rows.

    The today point is each account's ``current_balance``, the figure the hero
    sums, threaded into the view's splice rather than re-read, so index 0
    reconciles to the hero by construction.  Every later point is the seam's
    figure at the sample's valuation date
    (:attr:`_HorizonFrame.valuation_dates`), the end of the pay period holding
    that year end, which is the day the /retirement engine values it on
    (ruling plan#4139), or the year end itself where no pay period holds it.

    **It replaced two producers** (plan task plan#4147).  The liability band
    already read this view, and crossed each figure to what it owed itself (the
    crossing is :func:`.._net_worth._sum_composition_at`'s now, as it is for the
    ``2 years`` range).  The asset band compounded each account's today balance
    at its own rate and read no planned row, which is finding BAL-520: a card
    payment funded from checking moved the card and not checking.

    Args:
        core: The loaded dashboard core data, whose ``balance_ctx`` is the
            render's one read pass.  A pass with no baseline is refused by the
            seam (``BaselineMissingError``, ruling plan#4136), as every other
            balance read on the page refuses it first.
        account_data: The per-account projections (each carrying its
            ``account``, its resolved ``category`` and its HELD
            ``current_balance``).
        frame: The horizon time frame.  Its ``valuation_dates`` are all on or
            after today, the seam's domain, and its ``today`` is the pass's
            ``as_of``, so the valuation axis and the seam's present/future
            boundary share ONE clock read rather than racing across a midnight
            boundary.

    Returns:
        ``{account_id: [Decimal held at each of frame.sample_dates]}`` for every
        account whose category is not one of :data:`_ENGINE_CATEGORIES`.
    """
    seam_ads = [
        ad for ad in account_data if ad.category not in _ENGINE_CATEGORIES
    ]
    return balance_at.forward_balances(
        [ad.account for ad in seam_ads],
        core.balance_ctx,
        frame.valuation_dates,
        {ad.account.id: ad.current_balance for ad in seam_ads},
    )


def _format_net_milestone(amount: Decimal) -> str:
    """Format a net-worth crossing amount as a compact milestone label.

    ``$500k`` under a million; ``$1M`` / ``$1.5M`` / ``$10M`` at or above
    (a whole-million multiple drops its ``.0``), matching the horizon mock's
    flag labels.  The integral case is formatted through ``int`` rather than
    ``Decimal.normalize`` so a round ten-million reads ``$10M`` and not
    ``Decimal.normalize``'s scientific ``1E+1``.

    Args:
        amount: The whole ``$500k`` multiple the net crossed.

    Returns:
        A label such as ``"Net $500k"``, ``"Net $1.5M"``, or ``"Net $10M"``.
    """
    if amount >= _ONE_MILLION:
        millions = amount / _ONE_MILLION
        if millions == millions.to_integral_value():
            return f"Net ${int(millions)}M"
        # A $500k step gives only half-million residues (1.5, 2.5, ...); the
        # fractional Decimal formats without an exponent.
        return f"Net ${millions.normalize()}M"
    thousands = int(amount / _ONE_THOUSAND)
    return f"Net ${thousands}k"


def _structural_milestones(
    account_data: list[AccountProjection],
    debt_free_date: date | None,
    frame: _HorizonFrame,
) -> list[dict]:
    """Build the loan-payoff and debt-free milestone flags.

    One "paid off" flag per debt-line loan that retires BEFORE the final one
    (its payoff strictly precedes ``debt_free_date``), then one "Debt-free"
    flag at ``debt_free_date`` -- so the last loan's payoff is not
    double-flagged as both its own payoff and the debt-free moment.  Empty
    for a loan-free user (``debt_free_date`` is ``None``).

    The loan selection is :func:`~.._debt_line.debt_line_loans`, the SAME one
    the domain resolver's outlook folds, so a loan cannot size the axis while
    being skipped by the flags on it -- or the reverse.  A loan that selection
    drops is already retired, and a retired loan's ``payoff_date`` is ``None``
    (there is no forward crossing left to date), so the flag loop's own
    ``payoff is not None`` test would have excluded it too; sharing the
    selection makes that a property of the construction rather than of two
    rules agreeing.

    Args:
        account_data: The per-account projections.
        debt_free_date: The last future loan payoff, or ``None``.
        frame: The horizon time frame (its ``today`` bounds the payoffs).

    Returns:
        The structural milestone dicts (unsorted, unbounded -- the caller
        caps and orders them).
    """
    if debt_free_date is None:
        return []
    result: list[dict] = []
    for ad in debt_line_loans(account_data):
        payoff = ad.loan.figures.payoff_date
        if payoff is not None and frame.today < payoff < debt_free_date:
            result.append({
                "date": payoff,
                "label": f"{ad.account.name} paid off",
            })
    # The label says what the date MEASURES (plan step X-q3, finding N-99):
    # the derivation behind it covers amortizing loans, the only debts with a
    # payoff MODEL; a revolving balance on the same chart's liability band
    # follows its fold (plan step credit_card:CC-1) but no schedule names the
    # day it reaches zero.
    result.append({
        "date": debt_free_date,
        "label": _DEBT_FREE_MILESTONE_LABEL,
    })
    return result


def _net_crossing_milestones(
    net: list[Decimal], frame: _HorizonFrame,
) -> list[dict]:
    """Build a milestone flag at each ``$500k`` net-worth crossing.

    For every whole :data:`_MILESTONE_NET_STEP` multiple the net trajectory
    reaches inside the domain, flags the first sample date it reaches it --
    but only for a level the net STARTS below (a level already exceeded today
    is not a future crossing).

    Args:
        net: The net-worth series over ``frame.sample_dates``.
        frame: The horizon time frame.

    Returns:
        The net-crossing milestone dicts, ascending by threshold.
    """
    result: list[dict] = []
    if not net:
        return result
    peak = max(net)
    multiple = _MILESTONE_NET_STEP
    while multiple <= peak:
        if net[0] < multiple:
            for k in range(1, len(net)):
                if net[k] >= multiple:
                    result.append({
                        "date": frame.sample_dates[k],
                        "label": _format_net_milestone(multiple),
                    })
                    break
        multiple += _MILESTONE_NET_STEP
    return result


def _build_milestones(
    account_data: list[AccountProjection],
    net: list[Decimal],
    debt_free_date: date | None,
    frame: _HorizonFrame,
) -> list[dict]:
    """Assemble the capped, date-ordered milestone flags.

    Structural flags (loan payoffs + debt-free) are kept first; net-worth
    crossings fill the remaining slots up to :data:`_MILESTONE_CAP` so the
    two staggered flag lanes stay readable.  The combined list is ordered by
    date for the chart's left-to-right layout.

    Args:
        account_data: The per-account projections.
        net: The net-worth series over ``frame.sample_dates``.
        debt_free_date: The last future loan payoff, or ``None``.
        frame: The horizon time frame.

    Returns:
        The milestone dicts (``{date, label}``), ascending by date.

    Note:
        **Both keys are CONSUMED by the presentation boundary** (plan step
        X-s1, finding N-104): ``date`` positions the flag on the annual axis
        (:func:`app.routes.savings._milestone_axis_x`) and ``label`` is the
        chip's text.  There was a third, a machine ``kind``, which the
        serializer copied into the payload and the client's flag plugin never
        read -- so the same remove-a-key-and-require-a-crash guard that pins
        the horizon dict now reaches these dicts too, rather than stopping one
        level above them.
    """
    structural = _structural_milestones(account_data, debt_free_date, frame)
    crossings = _net_crossing_milestones(net, frame)
    remaining = max(_MILESTONE_CAP - len(structural), 0)
    combined = structural + crossings[:remaining]
    combined.sort(key=lambda milestone: milestone["date"])
    return combined


def _assemble_composition(
    core: "_DashboardCoreData",
    account_data: list[AccountProjection],
    frame: _HorizonFrame,
) -> tuple[dict[str, list[Decimal]], list[Decimal]]:
    """Assemble the per-band composition and the net line over the horizon frame.

    Values each account by its one producer -- the /retirement engine for a
    retirement or investment account (:func:`_engine_held`), the balance seam's
    forward view for every other (:func:`_seam_held`) -- and sums what they hold
    at each sample through the reduction the ``2 years`` range uses
    (:func:`.._net_worth._composition_series`, ruling plan#4135).

    **The producers partition the account set by construction.**  They are one
    predicate on the projection's own resolved category,
    :data:`_ENGINE_CATEGORIES`, and its complement, so no account is valued
    twice, and the reduction indexes every account in ``account_data`` rather
    than defaulting, so none is valued zero.  Until plan task plan#4147 there
    were three producers keyed by BAND (the engine's, a param-growth model's,
    the liability band's), whose bands a static gate in
    ``test_net_worth_band_vocabulary`` had to hold disjoint and exhaustive.

    **The engine selects its own accounts, and that is named rather than
    claimed away** (plan step X-z8, ruling R-CV).  :func:`_engine_held` iterates
    the /retirement ENGINE's account set, chosen by a SQL category filter in
    ``account_service``, and keeps the ones the page routes to it.  The two
    selections agree by reading, not by construction.  An account the page
    routes to the engine and the engine does not return is a ``KeyError`` in
    the reduction (it vanished from the composition silently until this task);
    one the engine returns and the page routes to the seam is valued by the
    seam alone.

    Args:
        core: The loaded dashboard core data (its ``balance_ctx`` is the
            render's one read pass, which both producers read through).
        account_data: The per-account projections.
        frame: The horizon time frame.

    Returns:
        ``(composition, net)``: the ``{band: [Decimal, ...]}`` map over the
        composition bands and the net worth at each sample, each parallel to
        ``frame.sample_dates``.
    """
    held = {
        **_engine_held(core, account_data, frame),
        **_seam_held(core, account_data, frame),
    }
    return _composition_series(account_data, [
        {account_id: series[index] for account_id, series in held.items()}
        for index in range(len(frame.sample_dates))
    ])


def build_horizon(
    core: "_DashboardCoreData",
    account_data: list[AccountProjection],
) -> dict | None:
    """Build the long-horizon annual net-worth composition + milestones.

    The reusable core of the ``Horizon`` range producer: it takes the loaded
    core data and the already-projected accounts, each carrying its own
    resolved category (so a caller that has already run the dashboard build
    threads them in rather than re-projecting), resolves the domain, and
    assembles every band on one annual sample axis.  The bands reconcile to
    ``net`` by construction (:func:`.._net_worth._composition_series`), and
    index 0 is each account's real today balance (so the horizon starts at the
    net-worth hero).

    **Every key here is one the presentation boundary reads** (plan step X-q2,
    finding N-100): :func:`app.routes.savings._serialize_horizon` consumes all
    five and the client's chart renders them.  It published ``horizon_end`` and
    ``is_loan_free`` as well until X-q2, and no serializer, template or script
    named either -- ``horizon_end`` because it is ``dates[-1]`` by construction
    (the domain end is always the last annual sample, so it was one fact under
    two keys), and ``is_loan_free`` because it is
    :attr:`~.._debt_line.LoanPayoffOutlook.is_loan_free`, whose three-state
    distinction the cockpit footer on this same page renders from the same
    derivation.  A key added here that no consumer reads is the defect this
    step closed; the contract is pinned by ``TestHorizonSerialization``, which
    removes each key in turn and requires the serializer to break.

    **The contract now reaches one level DOWN as well** (plan step X-s1,
    finding N-104): the milestone dicts inside ``milestones`` carried a machine
    ``kind`` the client read no more than it read the two keys X-q2 deleted, so
    a dead key rode inside a live one where the guard could not see it.  X-s1
    deleted it at both ends and the guard now removes each MILESTONE key in
    turn as well, which is why this producer's contract is "every key, at every
    level, is subscripted by the serializer" rather than "every top-level key
    is".

    Args:
        core: The loaded dashboard core data, whose ``balance_ctx`` is the
            render's one read pass -- the clock this frame opens at, the
            calendar its axis comes from, and the pass the /retirement engine
            reuse runs in (plan step C2-f2d-1).
        account_data: The per-account projections from
            ``_compute_account_projections``, each carrying its own resolved
            :attr:`~.._types.AccountProjection.category` -- which decides the
            producer that values the account (:data:`_ENGINE_CATEGORIES`) and,
            in the reduction both ranges share, the band it is summed into.

    Returns:
        A dict with ``dates`` (the sample dates, whose last element is the
        domain end), ``current_index`` (always ``0`` -- the whole horizon is
        forward from today), ``composition`` (the ``{band: [Decimal, ...]}``
        map over :data:`.._net_worth._COMPOSITION_BANDS`), ``net`` (the
        trajectory), and ``milestones`` (the ``{date, label}`` flags).
        ``None`` when the user has no pay periods (no axis to project over).
    """
    if not core.balance_ctx.reported_periods():
        return None

    horizon_end, debt_free_date = _resolve_horizon_domain(
        account_data, core.balance_ctx.as_of,
    )
    frame = _build_frame(core.balance_ctx, horizon_end)

    composition, net = _assemble_composition(core, account_data, frame)
    milestones = _build_milestones(account_data, net, debt_free_date, frame)

    return {
        "dates": frame.sample_dates,
        "current_index": 0,
        "composition": composition,
        "net": net,
        "milestones": milestones,
    }
