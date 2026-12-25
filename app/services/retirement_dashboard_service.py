"""
Shekel Budget App -- Retirement Dashboard Inputs and Resolvers

The LOADER and the resolvers behind the retirement picture: what a render
reads from the database once (:func:`load_retirement_rows`), and the single
definitions of the questions that picture asks of the user's settings --
which retirement date is planned and who owns it, what safe-withdrawal rate
applies, what estimated retirement tax rate is stored, what the pension
benefit sums to, and what the last working year's take-home comes to.

**It stopped ORCHESTRATING at plan step C2-f2d-2.**  ``compute_gap_data``
lived here and was one of the two implementations of "the retirement picture
at a candidate plan"; :mod:`app.services.retirement_plan` is now the only
one, and it composes the resolvers below.  What is left here is what that
producer -- and the lever solver, and the readiness shaping -- all read
from, which is why it is one module and not three.

All functions accept plain data (the render's read pass, loaded inputs) and
return plain data.  No Flask imports.
"""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models.pension_profile import PensionProfile
from app.models.salary_profile import SalaryProfile
from app.models.salary_raise import SalaryRaise
from app.models.user import UserSettings
from app.services import pension_calculator
from app.services.pay_calendar import PayCalendar
from app.services.payroll_basis import PayrollBasis
from app.services.salary_raises import RaiseTerms
from app.utils.dates import MONTHS_PER_YEAR, add_months
from app.utils.money import ZERO, round_money


# Default safe-withdrawal-rate percentage when the user has no
# ``UserSettings`` row or has not customised ``safe_withdrawal_rate``.
# 4% is the Trinity Study baseline (Cooley, Hubbard, Walz, 1998) and
# the standard default for FIRE-style retirement planners.  Stored as
# a percentage Decimal (not the fractional decimal that the database
# column carries) because this constant is fed directly into the
# dashboard slider, whose ``min``/``max`` are expressed in percent.
_DEFAULT_SWR_PCT = Decimal("4.00")

# Percentage scaler.  ``safe_withdrawal_rate`` is stored as a fractional
# decimal (4% as ``Decimal("0.0400")``) while the default above is stated in
# percent.  Named so the conversion direction is explicit.
_PCT_SCALE = Decimal("100")


# ── Result and context bundles ───────────────────────────────────


@dataclass(frozen=True)
class PensionSummary:
    """Aggregated pension-benefit outputs for the gap analysis.

    Returned by :func:`compute_pension_summary` so the picture producer
    carries the pension-derived values it forwards downstream as one
    immutable result rather than parallel locals: the summed monthly
    pension income (the gap calculator's pension input) and the
    per-pension derivation entries (the P3c page's footer; the pre-P3b "last
    benefit only" field this superseded is gone -- audit finding D6).

    Attributes:
        monthly_income: The summed monthly benefit across all qualifying
            pensions (``Decimal("0")`` when none qualify).
        per_pension: One dict per qualifying pension (``name``,
            ``benefit_multiplier``, ``consecutive_high_years``,
            ``benefit``), in iteration order.  Retains the benefits the
            loop already computed so the page renders the derivation line
            PER PENSION (audit finding D6: the old "last benefit only"
            card silently disagreed with the summed gap row the moment a
            second pension existed).
    """

    monthly_income: Decimal
    per_pension: list = field(default_factory=list)


@dataclass(frozen=True)
class RetirementRows:
    """The owner's retirement rows: the settings row, the active pensions and
    the active salary profiles.

    What the ``/retirement`` page's assumptions rail renders from and what
    the picture is derived from
    (:attr:`~app.services.retirement_plan.RetirementInputs.gap`).  ONE loader,
    :func:`load_retirement_rows`, so the rail a refusal re-renders and the
    picture the page derives read the same three rows the same way (plan step
    salary:S3-f-4), and the retire-later solver's binary-search probes read
    one load of them, re-deriving only what depends on the date.

    It holds rows alone.  A subclass carried the owner's pay cadence beside
    them until step#1090, for a last-year figure converted at the latest
    rhythm; each paycheck of that year carries its own.

    Attributes:
        settings: The user's :class:`UserSettings`, or ``None``.
        pensions: The user's active :class:`PensionProfile` rows.
        salary_profiles: The user's active :class:`SalaryProfile` rows.
    """

    settings: UserSettings | None
    pensions: list[PensionProfile]
    salary_profiles: list[SalaryProfile]


#: What a plan point believes a profile's raises to be: the profile's rows'
#: terms with each recurring raise's end year read off the point.  The
#: :class:`~app.services.retirement_plan.PlanPoint` is the one producer of it
#: (its ``terms_for``); every salary-path reader below TAKES one rather than
#: reading ``profile.raises``, so a probe over one raise's end year reaches the
#: pension, the income target and the payroll feeds through one input (plan
#: step salary:S3-f-2b, rulings **R-SAL20**, **R-SAL21**).
TermsFor = Callable[[SalaryProfile], tuple[RaiseTerms, ...]]


def load_retirement_rows(balance_ctx) -> RetirementRows:
    """Load the owner's retirement rows -- the settings, pensions and profiles.

    The one spelling of the three queries, and it runs once per picture
    render: :func:`app.services.retirement_plan.load_retirement_inputs` reads
    them through here for the picture.  The ``/retirement`` routes read them
    through here for the assumptions rail's own renders -- a Save's answer and
    the readiness what-if's refusal -- which derive no picture (plan step
    salary:S3-f-4).  The owner comes off the READ PASS the route built, as for
    every producer below a route.

    Args:
        balance_ctx: The request's
            :class:`~app.services.balance_at.BalanceContext`.

    Returns:
        The :class:`RetirementRows`.
    """
    user_id = balance_ctx.user_id
    settings = (
        db.session.query(UserSettings).filter_by(user_id=user_id).first()
    )
    pensions = (
        db.session.query(PensionProfile)
        .filter_by(user_id=user_id, is_active=True)
        .all()
    )
    salary_profiles = (
        db.session.query(SalaryProfile)
        .filter_by(user_id=user_id, is_active=True)
        .all()
    )
    return RetirementRows(
        settings=settings, pensions=pensions, salary_profiles=salary_profiles,
    )


def resolve_swr_fraction(settings):
    """Resolve the active safe-withdrawal rate as a fractional Decimal.

    **The ONE definition**, and since plan step C2-f2d-2 it also has ONE
    caller: :func:`app.services.retirement_plan._derive_picture` resolves the
    rate for the picture, and every consumer reads it back off that picture's
    own analysis rather than resolving a second one.  Two call sites is how
    the CRIT-04 / F-042 / PA-04 / PA-05 phantom-income defect happened -- they
    resolved the same column under two different rules (truthiness
    ``or "0.04"`` vs. ``is None``), so an explicit ``Decimal("0.0000")``
    safe-withdrawal rate rendered as 0.00% on the slider but drove the
    projection at 4%: a phantom $4,000/mo of retirement income on a $1.2M
    balance the slider says is zero.  E-12 / coding-standard "do not rely on
    truthiness for business logic": a stored zero rate is a real zero; only
    ``settings is None`` or ``safe_withdrawal_rate is None`` means "unset, use
    the default."

    Args:
        settings: the user's :class:`~app.models.user.UserSettings`
            row, or ``None`` when the user has not yet created one.

    Returns:
        The fractional-decimal SWR (the form
        :func:`app.services.retirement_gap_calculator.calculate_gap`
        expects: ``0.04`` for the 4% rule, not ``4.0``).  Falls back
        to ``_DEFAULT_SWR_PCT / _PCT_SCALE`` when ``settings`` is
        ``None`` or the stored column is ``None``; an explicit zero
        stored value is preserved as :class:`~decimal.Decimal` zero.
    """
    if settings is None or settings.safe_withdrawal_rate is None:
        return _DEFAULT_SWR_PCT / _PCT_SCALE
    return Decimal(str(settings.safe_withdrawal_rate))


# ── The picture's per-point derivations ──────────────────────────


def compute_pension_summary(
    pensions: list[PensionProfile],
    as_of: date,
    terms_for: TermsFor,
    calendar: PayCalendar,
    month_offset: int = 0,
) -> PensionSummary:
    """Aggregate the pension benefit across the user's active pensions.

    Iterates the active pensions, projecting each one that carries both a
    planned retirement date and a linked salary profile, and sums their
    monthly benefit, retaining each qualifying pension's derivation.

    Args:
        pensions: The user's active :class:`PensionProfile` rows.
        as_of: The read pass's pinned day, whose YEAR opens the salary path.
            It was ``date.today()`` here until pay-calendar plan step C2-f2e
            (ledger row **P55**): one of the last three producers on
            ``/retirement`` to resolve the clock for itself, on a render that
            already held a pass with a pinned day.  The three are asked once
            per plan point and the retire-later lever probes about ten, so one
            render read the clock about thirteen times -- and the reads are
            ``.year``, so they diverge across a NEW YEAR: the verdict card
            projecting its salary path from year N while the lever card beside
            it projects from N+1, which is the two-cards-two-clocks shape plan
            step C2-f2d-1 measured at ``$4.18`` for the read pass itself.
        terms_for: The raise set each pension's profile is believed under at
            this plan point (plan step salary:S3-f-2b) -- the point's own
            :meth:`~app.services.retirement_plan.PlanPoint.terms_for`.  The
            salary path read the profile's ROWS here until then, so a probe
            over one raise's end year could reach the income target and the
            payroll feed but not the pension that the same salary funds -- two
            beliefs on one verdict, the shape ruling **R-SAL20** rejected.  A
            pension linked to a profile the rail does not list (an archived
            one) is projected from that profile's stored rows, which is what
            the point's fallback answers for it.
        calendar: The owner's :class:`~app.services.pay_calendar.PayCalendar`
            (the read pass's): the rhythms each profile's pay list is walked
            at, since plan step salary:X-av-3a projects the salary path
            through the engine's walk (ruling **R-SAL59**), its pay rate
            (:meth:`~app.services.payroll_basis.PayrollBasis.pay_rate_on`)
            since task#3100.
        month_offset: Whole months added to EACH qualifying pension's
            planned retirement date before projecting (the P2b retire-later
            probes: a later retirement extends the salary path, the years
            of service, and the high-salary window together).  ``0`` (the
            default) evaluates the stored plan unchanged --
            :func:`app.utils.dates.add_months` with 0 months is the
            identity.

    Returns:
        A :class:`PensionSummary` bundling the summed monthly pension
        income (``Decimal("0")`` when no pension qualifies) and the
        per-pension derivation entries.
    """
    monthly_income = Decimal("0")
    per_pension = []
    for pension in pensions:
        if pension.planned_retirement_date and pension.salary_profile:
            profile = pension.salary_profile
            planned = add_months(
                pension.planned_retirement_date, month_offset,
            )
            salary_by_year = pension_calculator.project_profile_salaries(
                PayrollBasis(profile, calendar, terms_for(profile)),
                as_of.year,
                planned.year,
            )
            benefit = pension_calculator.calculate_benefit(
                benefit_multiplier=pension.benefit_multiplier,
                consecutive_high_years=pension.consecutive_high_years,
                hire_date=pension.hire_date,
                planned_retirement_date=planned,
                salary_by_year=salary_by_year,
            )
            monthly_income += benefit.monthly_benefit
            # Retain every pension's derivation inputs (D6): the loop
            # already computed the benefit; keeping only the last one is
            # what made the old details card lie for multi-pension users.
            per_pension.append({
                "name": pension.name,
                "benefit_multiplier": pension.benefit_multiplier,
                "consecutive_high_years": pension.consecutive_high_years,
                "benefit": benefit,
            })
    return PensionSummary(monthly_income, per_pension)


def recurring_raises(salary_profiles: list[SalaryProfile]) -> list[SalaryRaise]:
    """Every RECURRING raise on the owner's active profiles, in rail order.

    **The one membership walk** for the set the ``/retirement`` rail states,
    the plan point believes and a probe may name (plan step salary:S3-f-2b).
    Recurring only, and that is the whole rule: an end year answers how long
    a FORECAST is believed, and a one-time raise is a recorded fact that
    happens once, which is why
    ``ck_salary_raises_terminal_year_only_on_a_recurring_raise`` forbids the
    column a value there at all (developer ruling 2026-09-05, plan step
    salary:S3-b).  It was spelled inline in
    :func:`resolve_recurring_raise_assumptions` alone until the point needed
    the same set; two inline spellings of one membership are rule 14's shape.

    Args:
        salary_profiles: The owner's active
            :class:`~app.models.salary_profile.SalaryProfile` rows.

    Returns:
        The recurring :class:`~app.models.salary_raise.SalaryRaise` rows, in
        profile then row order (the relationship's order: start date,
        then id).
    """
    return [
        raise_obj
        for profile in salary_profiles
        for raise_obj in profile.raises
        if raise_obj.is_recurring
    ]


def resolve_recurring_raise_assumptions(
    salary_profiles: list[SalaryProfile],
) -> list[dict]:
    """The end-year assumption every recurring raise contributes to the page.

    The assumptions rail's counterpart to
    :func:`resolve_retirement_date_provenance`, and it exists for the same
    reason: the rail has TWO render sites -- the dashboard's include and
    ``retirement.update_settings``'s re-render after a save -- so a list
    assembled in the template would be assembled twice, in Jinja, which is
    where this project does not compute.

    **Recurring raises only**, which is :func:`recurring_raises`'s membership
    rule and is stated there; a one-time raise has no assumption to state and
    contributes no row.  **Each row is a PROBE since plan step salary:S3-f-2b**:
    the rail renders the salary form's own end-year pair (a mode and a year,
    ruling **R-SAL13**) pre-filled from the row, and every readiness refresh
    carries them, so the start's year here is the floor the year input
    states and the ``raise_id`` is what names the probe's parameters.

    Args:
        salary_profiles: The owner's active
            :class:`~app.models.salary_profile.SalaryProfile` rows.

    **It lists every ACTIVE profile's recurring raises, which is not the
    same set as the raises the page PROJECTS**, and an adversarial review of
    plan step salary:S3-c is why that is said here rather than implied.  The
    projections read ``salary_profiles[0]``, each pension's own
    ``salary_profile`` and the profiles that FUND an account; an owner with
    two active profiles therefore sees rows for raises that feed no figure,
    and a probe on one of those moves nothing.  Listing what the owner has
    RECORDED is the honest claim and the useful one -- the rail links each
    row to the page that edits it -- but it is a weaker claim than "what this
    page projects from", and only the first is true.

    Returns:
        One dict per recurring raise, in profile then row order, carrying
        ``raise_id``, ``profile_id``, ``profile_name``, ``raise_type`` (the
        type's DISPLAY name, off the row's own property), ``percentage``,
        ``flat_amount``, ``effective_date`` (the day it starts) and
        ``terminal_year`` (the last year it is believed, ``None`` for
        indefinitely).
    """
    return [
        {
            "raise_id": raise_obj.id,
            "profile_id": raise_obj.salary_profile.id,
            "profile_name": raise_obj.salary_profile.name,
            # The row's ONE spelling of its type's name (plan step
            # salary:S3-f-1 made it a property over the FK through the ref
            # cache; this site kept reading the relationship until S3-f-2b).
            "raise_type": raise_obj.raise_type_name,
            "percentage": raise_obj.percentage,
            "flat_amount": raise_obj.flat_amount,
            "effective_date": raise_obj.effective_date,
            "terminal_year": raise_obj.terminal_year,
        }
        for raise_obj in recurring_raises(salary_profiles)
    ]


def resolve_retirement_date_provenance(
    pensions: list[PensionProfile], settings: UserSettings | None,
) -> dict:
    """Resolve the planned retirement date WITH its provenance.

    The single owner of the precedence rule (a pension's planned date
    beats the settings date; the latest pension wins), returned with the
    facts the assumptions rail needs to render the date row honestly
    (acceptance-drive fix 1): when a pension owns the date, a settings
    save cannot change the resolved horizon, so the row must show the
    resolved date read-only with a link to the owning pension instead of
    an input whose Save silently loses.

    Args:
        pensions: The user's active pensions.
        settings: The user's :class:`UserSettings`, or ``None``.

    Returns:
        dict with ``date`` (the resolved date, or ``None``), ``source``
        (``"pension"`` / ``"settings"`` / ``"none"`` -- producer-computed
        state strings, compared literally like the lever states), and
        ``pension_id`` / ``pension_name`` (the MAX-date owning pension
        when ``source == "pension"``, else ``None``).
    """
    dated_pensions = [
        p for p in pensions if p.planned_retirement_date is not None
    ]
    if dated_pensions:
        owner = max(dated_pensions, key=lambda p: p.planned_retirement_date)
        return {
            "date": owner.planned_retirement_date,
            "source": "pension",
            "pension_id": owner.id,
            "pension_name": owner.name,
        }
    if settings is not None and settings.planned_retirement_date is not None:
        return {
            "date": settings.planned_retirement_date,
            "source": "settings",
            "pension_id": None,
            "pension_name": None,
        }
    return {
        "date": None,
        "source": "none",
        "pension_id": None,
        "pension_name": None,
    }


def resolve_planned_retirement_date(
    pensions: list[PensionProfile], settings: UserSettings | None,
) -> date | None:
    """Derive the planned retirement date from pensions, else settings.

    Prefers the latest planned retirement date across the user's
    pensions; falls back to the retirement date stored on the user's
    settings.  Delegates to
    :func:`resolve_retirement_date_provenance` so the precedence rule
    has exactly one definition.

    Args:
        pensions: The user's active pensions.
        settings: The user's :class:`UserSettings`, or ``None``.

    Returns:
        The resolved planned retirement date, or ``None`` when neither a
        pension nor the settings supply one.
    """
    return resolve_retirement_date_provenance(pensions, settings)["date"]


def compute_final_year_net_monthly(
    balance_ctx,
    salary_profiles: list[SalaryProfile],
    terms_for: TermsFor,
    planned_retirement_date: date | None,
) -> Decimal:
    """The owner's take-home a month in the last year before they retire.

    The income the retirement gap measures savings and pension against, and
    the page's "Income to replace": the net of every paycheck of the twelve
    months ending on the retirement date, each priced by the read pass's one
    pricer, over the months those paychecks stand for::

        sum(net pay) / sum(12 / the paycheck's own paychecks a year)

    **Priced from that year's own paychecks since step#1090.**  It was the pay
    rate of December 1 of the retirement year times TODAY's paycheck's net
    over gross until then: a second formula for net pay beside the engine,
    reading one paycheck of the wrong year.  A paycheck's ratio is its own --
    a third paycheck of a month skips the lines taken twice a month -- so the
    figure moved with the day the page was opened (finding#1483).  No day the
    page is opened reaches this function.

    **A year of them, because no one paycheck is a year's take-home.**  Over
    twelve months a line taken twice a month, a raise that lands inside the
    year and a yearly limit each count for what they come to.  A payday ON the
    retirement date is in, as it is in the page's own projection
    (:func:`~app.services.retirement_projection.resolve_projection_axis`), and
    the one a year before it is out.

    **Each paycheck counts for its own share of a year** (ruling#622:
    a priced paycheck is converted at the rhythm it was priced at), so a
    27-payday year is no richer a month than a 26-payday one, and a change of
    rhythm inside the year weighs each side by the months it paid.  Made-up:
    six monthly paychecks of $6,000.00 and then 13 every two weeks of
    $3,000.00 are $75,000.00 over 6 + 6 months, $6,250.00 a month.

    Args:
        balance_ctx: The render's read pass
            (:class:`~app.services.balance_at.BalanceContext`): its calendar
            answers which paydays the year holds, projected past the saved
            schedule, and its pricer prices them -- the paychecks the payroll
            feeds of the same picture read, so the two cannot price one payday
            two ways.
        salary_profiles: The owner's active salary profiles; the FIRST is the
            job whose pay is the target.
        terms_for: The raise set that profile is believed under at this plan
            point (see :data:`TermsFor`).
        planned_retirement_date: The day the year ends on, at this plan point,
            or ``None`` when the owner has set none.  One already past is
            answered the same way, from the year before it.

    Returns:
        The monthly figure, rounded once to the cent.  ``Decimal("0")`` with
        no retirement date or no active profile, where the page says what is
        missing and shows no target, and with no payday in that year (a date
        before the owner's first, or past the last day the calendar reaches).
    """
    if planned_retirement_date is None or not salary_profiles:
        return ZERO
    year_before = add_months(planned_retirement_date, -MONTHS_PER_YEAR)
    profile = salary_profiles[0]
    paychecks = balance_ctx.paychecks().for_profile(
        profile, terms_for(profile),
    ).over(
        period
        for period in balance_ctx.calendar().projection_axis(
            year_before, planned_retirement_date,
        )
        if period.start_date > year_before
    )
    if not paychecks:
        return ZERO
    # Counted by rhythm and converted once each, never a paycheck's share
    # added up (``PayCadence.paychecks_to_months`` says what that misses).
    counts = Counter(paycheck.period.cadence for paycheck in paychecks)
    months = sum(
        (cadence.paychecks_to_months(Decimal(count))
         for cadence, count in counts.items()),
        ZERO,
    )
    total = sum((paycheck.earnings.net_pay for paycheck in paychecks), ZERO)
    return round_money(total / months)


def resolve_estimated_tax_rate(
    settings: UserSettings | None,
) -> Decimal | None:
    """Resolve the estimated retirement tax rate from user settings.

    Zero is a real value (E-12): an explicitly saved 0% rate returns
    ``Decimal("0")`` -- the user has SET their estimate -- and only NULL
    (settings absent or the column unset) returns ``None``, which is what
    drives the F1 ``tax_rate_missing`` flag.  This closes the display
    half of the LOW-05 / CRIT-04 carry-open (L1): pre-fix the truthiness
    here made a saved 0% render "Not set -- 0% assumed" forever in the
    three places F1 surfaced the flag.  Whether a bracket-based fallback
    should ever be built for the unset case remains the carried product
    question and is unaffected.

    Args:
        settings: The user's :class:`UserSettings`, or ``None``.

    Returns:
        The stored estimated retirement tax rate as a Decimal (an
        explicit zero preserved), or ``None`` only when settings are
        absent or the column is NULL.
    """
    if (settings is not None
            and settings.estimated_retirement_tax_rate is not None):
        return Decimal(str(settings.estimated_retirement_tax_rate))
    return None
