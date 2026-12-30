"""
Shekel Budget App -- What a tax year's refund comes to.

**The one place a year's refund is worked out** (step#7648), below everything
that reads it: the Taxes tab shows it, and the plan counts it in checking's
later balances.  It stands under :mod:`app.services.cash_ledger`, which prices
the plan's rows, and so imports neither that package nor
:mod:`app.services.balance_at`.  It was built inside ``tax_report_service``
until then, whose Schedule A check reads the balances, so nothing that prices
a balance could ask it.

``refund = withheld - liability``, federal and state apart, the federal one
with the refundable Additional Child Tax Credit added (T-P5):

* what is withheld is :mod:`app.services.tax_withholding_service`'s, the pay
  stub's year to date and the paychecks after it, summed over the filer's jobs;
* the liability is :mod:`app.services.tax_liability_service`'s, on the same
  year's wages and pre-tax deductions.

Every ACTIVE salary profile in the scenario belongs to ONE filer (audit
ruling): their wages, pre-tax deductions and withholding are summed, and the
filing status, dependents and W-4 Step 4(a) are the PRIMARY profile's, the
first by ``(sort_order, name)``.

No Flask import, and no tax arithmetic of its own past the subtraction.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from app.services.projection_inputs import load_active_salary_profiles
from app.services.tax_liability_service import (
    AnnualLiability,
    compute_annual_liability,
)
from app.services.tax_withholding_service import (
    WithholdingComponents,
    added_components,
    compute_withholding_to_date,
)
from app.services.uncovered_tax_year import UncoveredTaxYear, uncovered_year

if TYPE_CHECKING:
    from app.models.pay_stub import PayStub
    from app.models.salary_profile import SalaryProfile
    from app.services.income_service import PaycheckPricing, ProfilePaychecks


@dataclass(frozen=True)
class WithholdingBasis:
    """What priced the taxes of ONE job's modeled paychecks (plan step salary:S11-c-2c).

    Ruling **R-SAL100**: the Taxes tab names the stubs that priced the
    year's estimated paychecks.  It is kept PER JOB because each job's
    paychecks are priced from that job's own stubs: a union across jobs
    would say "the tax formulas, then <stub>" of a filer whose second job
    the formulas priced all year (the leaf's review, MED-1).

    Attributes:
        job: The salary profile's name, which the tab shows only when more
            than one profile is active.
        stub_paydays: The paydays of the stubs that priced any of the job's
            modeled paychecks, ascending.
        formulas_priced: ``True`` when the tax formulas priced at least one
            of them alone -- no stub used for pricing dated on or before it.
            For one job those paychecks are always its earliest: every
            payday after a switched-on stub has that stub on or before it,
            so the formulas price none of them, and the tab can say "the
            tax formulas, then <stubs>".
    """

    job: str
    stub_paydays: tuple[date, ...]
    formulas_priced: bool


def _basis_of(job: str, priced_from: tuple[date | None, ...]) -> WithholdingBasis:
    """Read one job's :class:`WithholdingBasis` off what priced its modeled paychecks.

    Args:
        job: The salary profile's name.
        priced_from: :attr:`~app.services.tax_withholding_service
            .WithholdingToDate.priced_from` -- one entry per modeled
            paycheck: its pricing stub's payday, or ``None`` for the formulas.

    Returns:
        The job's basis: its distinct stub paydays ascending, and whether
        the formulas priced any paycheck alone.
    """
    return WithholdingBasis(
        job=job,
        stub_paydays=tuple(sorted({day for day in priced_from if day is not None})),
        formulas_priced=None in priced_from,
    )


@dataclass(frozen=True)
class MeasuredFrom:
    """What ONE job's measured side was read from (step#2637, ruling#5247).

    The Taxes tab's year-to-date card shows, per job, the figures its
    latest pay stub of the year prints in its year-to-date column, linked
    to that stub, or a link to enter one.  Per job for the reason
    :class:`WithholdingBasis` is: each job's year to date is its own stub's.

    Attributes:
        job: The salary profile's name, which the tab shows only when more
            than one profile is active.
        profile_id: The salary profile's id, for the link that enters a stub.
        stub: The pay stub the job's measured side is read from
            (:attr:`~app.services.tax_withholding_service.WithholdingToDate
            .measured_from`), or ``None`` when its year is fully modeled.
        figures: Its year-to-date figures, all ``$0.00`` with no stub.
    """

    job: str
    profile_id: int
    stub: "PayStub | None"
    figures: WithholdingComponents


@dataclass(frozen=True)
class WithholdingSummary:
    """Per-filer withholding-to-date summed across the active profiles.

    ``total`` (= ``measured + modeled`` component-wise) is what the refund
    subtracts liability from and what the W-2 boxes are built on;
    ``measured`` and ``modeled`` are kept apart so the W-2 preview labels
    its per-box mix ("measured through <stub date>, modeled after").
    ``measured_through`` is the LATEST stub date any profile is measured
    through (exact for the single-profile case; the representative date for
    the multi-profile combined preview), or ``None`` when every profile is
    fully modeled.
    ``measured_from`` is what each job's measured side was read from, one
    :class:`MeasuredFrom` per active profile, in the profiles' order.
    ``bases`` is what priced each job's modeled paychecks, one
    :class:`WithholdingBasis` per active profile with any paycheck modeled,
    in the profiles' order (empty when nothing is modeled).  It is read off
    the engine's breakdowns, never off the profiles' stubs: whether a stub is
    used for pricing is the engine picker's question, so a screen naming the
    stubs that priced a paycheck cannot name one the engine passed over.
    """

    total: WithholdingComponents
    measured: WithholdingComponents
    modeled: WithholdingComponents
    measured_through: date | None
    measured_from: tuple[MeasuredFrom, ...]
    bases: tuple[WithholdingBasis, ...]


@dataclass(frozen=True)
class RefundEstimate:
    """The refund producer's output: federal + state + total refund.

    State refund is ``withheld - liability``; federal refund is
    ``withheld - liability + refundable_actc`` (the refundable Additional
    Child Tax Credit, T-P5).  Positive = money back, negative = owed at
    filing.  The withheld, liability, and ACTC operands themselves live on
    the report's ``withholding`` / ``liability`` bundles, so only the three
    precomputed deltas the templates cannot compute are carried here.
    ``total_refund`` (federal + state) is the hero headline.
    """

    federal_refund: Decimal
    state_refund: Decimal
    total_refund: Decimal


@dataclass(frozen=True)
class EstimatedTaxYear:
    """One filer's tax year worked out: what is withheld, what is owed, and the refund.

    Attributes:
        profiles: The active salary profiles whose year it is, the primary
            first.
        primary_paychecks: The primary profile's pricer, whose law for the
            year the liability is priced on; the Taxes tab reads the W-2's
            Social Security cap and the marginal rate off the same one.
        withholding: What the year's paychecks withhold, summed over the jobs.
        liability: The tax the year's return comes to.
        refund: What comes back, or is owed when negative.
    """

    profiles: "tuple[SalaryProfile, ...]"
    primary_paychecks: "ProfilePaychecks"
    withholding: WithholdingSummary
    liability: AnnualLiability
    refund: RefundEstimate


def estimate_tax_year(
    paychecks: "PaycheckPricing", scenario_id: int, year: int,
) -> EstimatedTaxYear | UncoveredTaxYear | None:
    """Work out *year*'s withholding, tax and refund for the filer *paychecks* prices.

    **A year is whole or it is not answered** (step#7663, ruling#7705): with a
    paycheck of any job's year missing from both its stubs and the records,
    the answer is an :class:`~app.services.uncovered_tax_year.UncoveredTaxYear`,
    which says what is missing and holds no liability or refund.

    Args:
        paychecks: The read pass's paycheck pricer, or a pass-less producer's
            (:func:`~app.services.income_service.derived_paycheck_pricing`).
            Its owner is the filer, and its calendar says which paychecks the
            year holds.
        scenario_id: The scenario whose active salary profiles are the filer's
            jobs.
        year: The tax year.

    Returns:
        The :class:`EstimatedTaxYear`; an
        :class:`~app.services.uncovered_tax_year.UncoveredTaxYear` when a
        paycheck of the year is missing, a year wholly before the records
        included; or ``None`` when the filer has no active salary profile.
    """
    profiles = load_active_salary_profiles(paychecks.user_id, scenario_id)
    if not profiles:
        return None
    job_years = [
        (profile, compute_withholding_to_date(profile, year, paychecks))
        for profile in profiles
    ]
    if any(wtd is None for _, wtd in job_years):
        return uncovered_year(year, paychecks.calendar.opening_bound(), job_years)
    # The primary profile's law for the year is its PRICER's (plan step
    # salary:X-at-5, R-IZ: move the leaf): it resolves the year once, prices
    # the primary's paychecks on it, and hands the same set to the liability.
    # So the basis the liability carries, which year's rules priced each part
    # and the line the tab prints (ruling R-SAL75), is the law behind the
    # primary's paychecks too.
    primary_paychecks = paychecks.for_profile(profiles[0])
    withholding = _aggregate_withholding(job_years)
    liability = compute_annual_liability(
        primary_paychecks, year, withholding.total.wages, withholding.total.pre_tax,
    )
    return EstimatedTaxYear(
        profiles=tuple(profiles),
        primary_paychecks=primary_paychecks,
        withholding=withholding,
        liability=liability,
        refund=_build_refund(withholding, liability),
    )


def _aggregate_withholding(job_years: list) -> WithholdingSummary:
    """Sum withholding-to-date across the active profiles (one filer).

    Takes what :func:`tax_withholding_service.compute_withholding_to_date`
    answered per profile -- so the measured-year-to-date + modeled-remainder
    hybrid (and its full-year cumulative context) is owned by T-P2, not
    re-derived -- and sums the ``total`` / ``measured`` / ``modeled`` sides
    component-wise.
    ``measured_through`` is the LATEST stub date any profile is measured
    through (``None`` when all are fully modeled), ``measured_from`` what
    each profile's measured side was read from (:class:`MeasuredFrom`), and
    ``bases`` what priced each profile's modeled paychecks
    (:func:`_basis_of`).

    Args:
        job_years: ``(profile, its WithholdingToDate)`` for each active salary
            profile, none of them ``None``.

    Returns:
        The summed :class:`WithholdingSummary`.
    """
    totals: list[WithholdingComponents] = []
    measures: list[WithholdingComponents] = []
    models: list[WithholdingComponents] = []
    stub_dates: list[date] = []
    measured_from: list[MeasuredFrom] = []
    bases: list[WithholdingBasis] = []

    for profile, wtd in job_years:
        totals.append(wtd.total)
        measures.append(wtd.measured)
        models.append(wtd.projected)
        measured_from.append(MeasuredFrom(
            job=profile.name, profile_id=profile.id,
            stub=wtd.measured_from, figures=wtd.measured,
        ))
        if wtd.measured_through is not None:
            stub_dates.append(wtd.measured_through)
        if wtd.priced_from:
            bases.append(_basis_of(profile.name, wtd.priced_from))

    return WithholdingSummary(
        total=added_components(totals),
        measured=added_components(measures),
        modeled=added_components(models),
        measured_through=max(stub_dates) if stub_dates else None,
        measured_from=tuple(measured_from),
        bases=tuple(bases),
    )


def _build_refund(
    withholding: WithholdingSummary, liability: AnnualLiability,
) -> RefundEstimate:
    """Build the federal + state refund from withheld minus liability.

    Args:
        withholding: The summed withholding-to-date.
        liability: The filing-time liability (federal + state layers).

    Returns:
        The :class:`RefundEstimate` (positive = refund, negative = owed).
    """
    # Federal refund adds the refundable ACTC: withheld minus the
    # nonrefundable liability PLUS the refundable Additional Child Tax Credit
    # (T-P5).  For a household whose CTC exceeds its tax, the ACTC IS the
    # refund (the liability floors at zero).
    federal_refund = (
        withholding.total.federal
        - liability.federal.liability
        + liability.federal.refundable_actc
    )
    state_refund = withholding.total.state - liability.state.liability
    return RefundEstimate(
        federal_refund=federal_refund,
        state_refund=state_refund,
        total_refund=federal_refund + state_refund,
    )
