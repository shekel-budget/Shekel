"""
Shekel Budget App -- Analytics Taxes Report Service (T-P3)

The producer behind the analytics Taxes tab (T-P4 renders it).  It builds
the four surfaces the locked Taxes anatomy shows -- the refund estimate, the
hero chips, the hybrid W-2 preview, and the Schedule A check -- around one
tax year as :mod:`app.services.tax_refund` works it out:

* **Refund** = that module's, withheld minus the filing-time liability,
  federal and NC state apart; positive = refund, negative = owed.  It was
  worked out here until step#7648, when the plan came to need it from below
  the balances this module reads.
* **Hybrid W-2 preview** = per-filer W-2 boxes built from the hybrid wages
  and the four hybrid withholding lines, labelled "measured through <stub
  date>, modeled after" via the carried measured / modeled split.
* **Schedule A check** = itemized estimate (mortgage interest from the
  balance seam's one loan-interest producer
  :func:`app.services.balance_at.loan_interest_in_year` -- the loan's own
  fold for the settled past, its schedule for the future -- plus the hybrid
  state income tax withheld) versus the standard deduction.  Informational
  only: the v1 LIABILITY stays standard-deduction based; the itemize
  election is out of scope and disclosed.

Single-filer identity (audit ruling): every ACTIVE salary profile in the
baseline scenario belongs to ONE filer (multiple jobs, one 1040), whose
filing inputs are the PRIMARY profile's (:mod:`app.services.tax_refund`).

Liability basis (T-P1 ruling + T-P5 extension): 4(a) in, 4(b) out,
nonrefundable CTC/ODC clamp on the liability with the unused child credit
paid out as the refundable ACTC, and the NC filing-status standard deduction
plus AGI-tiered per-child deduction -- all owned by
:func:`tax_liability_service.compute_annual_liability`.

The year's pay is split as its withholding is (step#7663, ruling#7701): the
wages and the pre-tax deductions that come off them are measured from the same
stub and modeled over the same paychecks after it
(:attr:`~app.services.tax_withholding_service.WithholdingComponents.pay`), so
no paycheck of the year is in one and missing from the other.  The deductions
were every SAVED paycheck's until then, beside wages measured from the stub.
The filer's year is added up by the paycheck's own arithmetic (task#5450), so
each W-2 wage box reads its column of the kind table as each paycheck's wage
does.

No duplicated data: the liability's own outputs (standard deduction,
dependent counts + credit amounts, state rate + state standard deduction,
and the basis -- the tax year and which year's rules priced each part, plan
step salary:X-at-5) live on the carried
:class:`~app.services.tax_liability_service.AnnualLiability`;
the T-P4 assumptions card reads them from ``report.liability`` rather than
having them copied onto :class:`TaxAssumptions` (which carries only the
non-liability disclosures).

Boundary discipline: no Flask import (``today`` and the query results are
plain data).  DB reads (baseline scenario, the year's pay periods, and the
mortgage accounts the Schedule A figure needs) live in the service layer.
No tax arithmetic is re-implemented: the refund, the bracket ladder and the
mortgage-interest figure are all reused from their owning modules (the last
from the balance seam,
:func:`app.services.balance_at.loan_interest_in_year`).
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from app import ref_cache
from app.enums import AcctTypeEnum
from app.services import (
    balance_at,
    tax_calculator,
)
from app.services.projection_inputs import load_active_accounts_with_types
from app.services.balance_at import BalanceContext
from app.services.tax_liability_service import AnnualLiability
from app.services.tax_refund import (
    EstimatedTaxYear,
    RefundEstimate,
    WithholdingSummary,
    estimate_tax_year,
)
from app.services.tax_withholding_service import WithholdingComponents, year_paydays
from app.services.uncovered_tax_year import UncoveredTaxYear

ZERO = Decimal("0")

# Effective-rate resolution: four decimal places (0.01%), matching the four
# places the tax law's bracket rates (and therefore the marginal-rate chip) are
# held to (``app.tax_law._types``, which refuses a finer rate), so the two rate
# chips render at one precision.
_RATE_QUANTUM = Decimal("0.0001")


@dataclass(frozen=True)
class W2Wages:
    """The four per-filer W-2 wage boxes.

    Each is the year's wage by the engine's own arithmetic
    (:class:`~app.services.paycheck_calculator.PayTotals`, task#5450): the
    hybrid wages, with each kind counted as its column of the kind table
    says.  ``box1_wages`` (and
    ``box16_state_wages``, equal to it) is the year's income-tax wage, the
    hybrid wages less both pre-tax kinds, floored at $0.00 (finding#2660: it
    was spelled here by hand without the floor); ``box5_medicare_wages`` is
    its Social Security and Medicare wage, the hybrid wages less the
    all-payroll-taxes lines alone (a Section 125 premium, a flexible spending
    account), the wage the engine charges those taxes on; and
    ``box3_ss_wages`` caps that same figure at the year's SS wage base.  An
    income-tax-only line (a retirement deferral) leaves box 1 and stays in
    boxes 3 and 5, as on the employer's W-2.  Until plan step salary:S11-e
    boxes 3 and 5 were built on the raw gross, which counted the
    all-payroll-taxes lines the employer's W-2 leaves out.  Box 3 caps the
    COMBINED figure at one wage base -- an estimate for a multi-job filer
    whose real per-W-2 caps apply per employer.  The hybrid wages
    (:attr:`~app.services.tax_withholding_service.WithholdingComponents.wages`)
    hold every amount taxed and never paid to you, as the employer's W-2
    boxes do (step#2638, task#5279): until then the modeled paychecks'
    part of the year counted only the money paid.

    **Boxes 3 and 5 are WAGES, so they are not read off the engine's count of
    the year** (judged at step#2637).  That count
    (``paycheck_calculator._stubs.YearToDate``) holds Social Security in tax
    withheld, and Medicare in the wages each paycheck's Medicare stands for
    -- its wages plus what its pay stub's Medicare difference stands for at
    the base rate -- so a stub printing a cent over the rule would add wages
    no W-2 reports.  The employer's box 5 is the wages less the
    all-payroll-taxes lines, so the kind table's Social Security and Medicare
    column is read once, over the hybrid pay: the latest stub's printed
    year-to-date Gross Pay and pre-tax deductions, each under the kind the
    stub prints it, plus the modeled remainder's (step#7663; the deductions
    were the whole year's modeled lines until then).  The TAX boxes 4 and 6
    (:class:`W2Withheld`) are the hybrid withholding: the stub's printed year
    to date plus the engine's charge on the modeled remainder.
    """

    box1_wages: Decimal
    box3_ss_wages: Decimal
    box5_medicare_wages: Decimal
    box16_state_wages: Decimal


@dataclass(frozen=True)
class W2Withheld:
    """The four per-filer W-2 withholding boxes (the hybrid lines).

    Each is the summed hybrid withholding line (measured year to date +
    modeled remainder) for its tax: federal, Social Security, Medicare, and
    state.
    """

    box2_federal: Decimal
    box4_ss_withheld: Decimal
    box6_medicare_withheld: Decimal
    box17_state_withheld: Decimal


@dataclass(frozen=True)
class W2Preview:
    """A per-filer, filing-time W-2 estimate (measured + modeled hybrid).

    ``wages`` / ``withheld`` carry the eight W-2 boxes; ``measured`` /
    ``modeled`` are the summed withholding-to-date sides so T-P4 labels the
    mix, and ``measured_through``
    is the stub date the "measured through <date>, modeled after" label
    reads (``None`` when fully modeled).
    """

    wages: W2Wages
    withheld: W2Withheld
    measured: WithholdingComponents
    modeled: WithholdingComponents
    measured_through: date | None


@dataclass(frozen=True)
class ItemizedComponents:
    """The itemizable Schedule A components the app can source.

    ``mortgage_interest`` is the fold-actual + schedule-projected figure from
    :func:`app.services.balance_at.loan_interest_in_year`; ``state_income_tax``
    is the hybrid state income tax withheld.  ``property_tax`` is ``None`` -- there
    is no
    unambiguous property-tax source to query (escrow line items are
    free-text named, with no ref-table kind separating a tax line from
    insurance), so it is OMITTED.
    """

    mortgage_interest: Decimal
    state_income_tax: Decimal
    property_tax: Decimal | None


@dataclass(frozen=True)
class ScheduleACheck:
    """Informational itemize-vs-standard check (the liability stays standard).

    ``itemized_estimate`` sums the sourced ``components``;
    ``margin = itemized_estimate - standard_deduction`` (a POSITIVE margin
    means itemizing could lower taxable income -- the card copy is T-P4's
    job).  ``property_tax_included`` is ``False`` (no property-tax source);
    ``salt_cap_not_applied`` is ``True`` (no SALT cap constant is seeded, so
    none is applied).  The itemized election does NOT feed the v1 liability.
    """

    components: ItemizedComponents
    itemized_estimate: Decimal
    standard_deduction: Decimal
    margin: Decimal
    property_tax_included: bool
    salt_cap_not_applied: bool


@dataclass(frozen=True)
class TaxChips:
    """The hero band's rate + timing chips.

    ``effective_rate`` is ``(federal_liability + state_liability) /
    box1_wages`` quantised to four places, or ``None`` when box 1 wages are
    non-positive (zero-safe).  ``marginal_rate`` is the bracket rate
    containing federal taxable.  ``next_stub`` is the next payday strictly
    after ``today`` within the year, or ``None``.  The federal / NC refund
    chips of the same hero band read from the report's ``refund`` bundle
    (not duplicated here).
    """

    effective_rate: Decimal | None
    marginal_rate: Decimal
    next_stub: date | None


@dataclass(frozen=True)
class FilingInputs:
    """The primary profile's filing identity (IDs for logic, names to show).

    ``filing_status_id`` drives logic; ``filing_status_name`` is the raw ref
    name for display (the T-P4 card formats it the way the settings screen
    does, ``name|replace('_', ' ')|title``).  ``state_code`` is the primary
    profile's state.
    """

    filing_status_id: int
    filing_status_name: str
    state_code: str


@dataclass(frozen=True)
class ModellingDisclosures:
    """The modelling caveats the assumptions card surfaces.

    The withholding basis -- what priced the modeled paychecks -- is not
    here: it is :attr:`~app.services.tax_refund.WithholdingSummary.bases`,
    per job, read off the engine's breakdowns (plan step salary:S11-c-2c,
    ruling **R-SAL100**, which deleted the primary profile's calibration
    state this carried).
    The measured stub date is not here either: it is
    :attr:`~app.services.tax_refund.WithholdingSummary.measured_through`.
    ``actc_modeled`` is always ``True``
    (T-P5: the refundable Additional Child Tax Credit IS now modeled, so the
    liability's zero clamp no longer swallows a CTC-heavy household's refund);
    ``phase_out_not_modeled`` is always ``True`` (the CTC/ACTC MAGI phase-outs
    -- $400k MFJ / $200k other -- are not applied; the developer's AGI is far
    below them).
    """

    actc_modeled: bool
    phase_out_not_modeled: bool


@dataclass(frozen=True)
class TaxAssumptions:
    """The non-liability disclosures the T-P4 assumptions card renders.

    Carries only what is NOT already on ``report.liability`` (which owns the
    standard deduction, dependent counts + credit amounts, state rate +
    state standard deduction, and tax year the card also shows): the primary
    profile's ``filing`` identity, the ``disclosures`` caveats, and the
    multi-profile note.  ``filing_inputs_from`` names the primary profile
    ONLY when more than one profile is active (``None`` for the
    single-profile case).
    """

    filing: FilingInputs
    disclosures: ModellingDisclosures
    active_profile_count: int
    filing_inputs_from: str | None


@dataclass(frozen=True)
class TaxReport:
    """The complete analytics Taxes tab dataset for one filer and year.

    One bundle per T-P4 card: ``refund`` + ``chips`` (hero band),
    ``liability`` (derivation ledger; also the SSOT for the basis -- the tax
    year and which year's rules priced it -- standard deduction, credits,
    and state rate the assumptions card shows),
    ``w2_preview`` (hybrid W-2), ``schedule_a`` (Schedule A check),
    ``assumptions`` (assumptions card).  ``withholding`` carries the shared
    measured/modeled split the hero and W-2 both read, and what each job's
    measured side was read from, which the year-to-date card shows.
    """

    refund: RefundEstimate
    withholding: WithholdingSummary
    liability: AnnualLiability
    w2_preview: W2Preview
    schedule_a: ScheduleACheck
    chips: TaxChips
    assumptions: TaxAssumptions


def compute_tax_report(
    user_id: int, year: int, today: date,
) -> TaxReport | UncoveredTaxYear | None:
    """Compute the analytics Taxes tab dataset for *user_id* and *year*.

    **A year is whole or it is not answered** (step#7663, ruling#7705): with a
    paycheck of any job's year missing from both its stubs and the records,
    the answer is an :class:`UncoveredTaxYear`, which says what is missing and
    holds no liability, refund or W-2.

    Has the year worked out in the baseline scenario
    (:func:`~app.services.tax_refund.estimate_tax_year`) and builds the chips,
    W-2 preview, and Schedule A surfaces around it.

    Args:
        user_id: The owning user (scopes every query below).
        year: The tax year to report on.
        today: The display-timezone "today" the caller resolves (the
            producer stays Flask-free); drives the next-payday chip only.

    Returns:
        The populated :class:`TaxReport`; an :class:`UncoveredTaxYear` when a
        paycheck of the year is missing, a year wholly before the records
        included; or ``None`` when the user has no active salary profile (T-P4
        renders an empty state).
    """
    # The report's civil window is the DISPLAY-timezone year, so the loan
    # schedules behind Schedule A must be resolved against that same ``today``.
    # The context pins it; ``generate_debt_schedules`` used to take no date at
    # all and re-derive its own ``date.today()``, silently discarding the one
    # this producer was handed (the New-Year UTC/display seam).
    balance_ctx = BalanceContext.build(user_id, as_of=today)
    # ``scenario_id`` RAISES for a user with no baseline (plan step X-v2,
    # ruling R-BX) and one application-level handler answers that state, so
    # the ``None`` passed on below means exactly one thing.
    estimate = estimate_tax_year(
        balance_ctx.paychecks(), balance_ctx.scenario_id, year,
    )
    if not isinstance(estimate, EstimatedTaxYear):
        return estimate

    # The primary's law is remembered by its pricer, so the W-2's Social
    # Security cap and the marginal-rate chip read the very set the liability
    # and the primary's paychecks were priced on (plan step salary:X-at-5).
    law = estimate.primary_paychecks.law(year)
    w2_preview = _build_w2_preview(estimate.withholding, law["fica_config"])
    next_stub = _next_stub(year_paydays(balance_ctx.calendar(), year), today)

    return TaxReport(
        refund=estimate.refund,
        withholding=estimate.withholding,
        liability=estimate.liability,
        w2_preview=w2_preview,
        schedule_a=_build_schedule_a(
            user_id, year, balance_ctx, estimate.withholding, estimate.liability,
        ),
        chips=_build_chips(
            estimate.liability, w2_preview.wages.box1_wages, law["bracket_set"],
            next_stub,
        ),
        assumptions=_build_assumptions(estimate.profiles),
    )


# ── Surface builders ──────────────────────────────────────────────


def _build_w2_preview(
    withholding: WithholdingSummary,
    fica_config,
) -> W2Preview:
    """Build the per-filer hybrid W-2 preview from the summed withholding.

    Box 5 (Medicare wages) is the year's Social Security and Medicare wage
    (:attr:`~app.services.paycheck_calculator.PayTotals.fica_wages`); box 3
    (SS wages) caps that figure at the year's ``ss_wage_base``, the lines
    leaving it before the cap is applied, and with no FICA config the cap is
    unknown and box 3 equals box 5.  Box 1 / 16 are the year's income-tax
    wage (:attr:`~app.services.paycheck_calculator.PayTotals.taxable_wages`);
    the withholding boxes are the hybrid lines.

    Args:
        withholding: The summed withholding-to-date, whose total holds the
            year's pay added up.
        fica_config: The year's :class:`app.tax_law.FicaRules` (or ``None``)
            for the SS cap.

    Returns:
        The populated :class:`W2Preview`.
    """
    year_pay = withholding.total.pay
    box1_wages = year_pay.taxable_wages
    fica_wages = year_pay.fica_wages
    if fica_config is not None:
        ss_wages = min(fica_wages, Decimal(str(fica_config.ss_wage_base)))
    else:
        ss_wages = fica_wages
    return W2Preview(
        wages=W2Wages(
            box1_wages=box1_wages,
            box3_ss_wages=ss_wages,
            box5_medicare_wages=fica_wages,
            box16_state_wages=box1_wages,
        ),
        withheld=W2Withheld(
            box2_federal=withholding.total.federal,
            box4_ss_withheld=withholding.total.social_security,
            box6_medicare_withheld=withholding.total.medicare,
            box17_state_withheld=withholding.total.state,
        ),
        measured=withholding.measured,
        modeled=withholding.modeled,
        measured_through=withholding.measured_through,
    )


def _build_schedule_a(
    user_id: int,
    year: int,
    balance_ctx: BalanceContext,
    withholding: WithholdingSummary,
    liability: AnnualLiability,
) -> ScheduleACheck:
    """Build the informational Schedule A itemize-vs-standard check.

    Mortgage interest comes from the balance seam's ONE loan-interest producer
    (:func:`app.services.balance_at.loan_interest_in_year`): it loads the user's
    MORTGAGE accounts (:func:`_load_mortgage_accounts` -- NOT every amortizing
    account; a car loan's interest is not deductible) and sums each loan's interest
    PAID in the year, folded from the loan's own events for the settled past and
    projected from its schedule for the future -- the same total producer the
    balance derives from, so the deduction and the balance can no longer disagree
    (plan step C3c, closing B-6).  The state income-tax component is the hybrid
    state withholding.  Property tax is omitted (no unambiguous source).

    Args:
        user_id: The owning user (scopes the debt-account load).
        year: The tax year (interest is summed in the year PAID).
        balance_ctx: The read pass's
            :class:`~app.services.balance_at.BalanceContext` (scopes the
            fold + schedule read, and pins the display-tz ``as_of``).
        withholding: The summed withholding-to-date (state component).
        liability: The liability (its federal standard deduction).

    Returns:
        The populated :class:`ScheduleACheck`.
    """
    mortgage_accounts = _load_mortgage_accounts(user_id)
    mortgage_interest = sum(
        (
            balance_at.loan_interest_in_year(account, balance_ctx, year)
            for account in mortgage_accounts
        ),
        ZERO,
    )
    state_income_tax = withholding.total.state
    itemized_estimate = mortgage_interest + state_income_tax
    standard_deduction = liability.federal.standard_deduction
    return ScheduleACheck(
        components=ItemizedComponents(
            mortgage_interest=mortgage_interest,
            state_income_tax=state_income_tax,
            property_tax=None,
        ),
        itemized_estimate=itemized_estimate,
        standard_deduction=standard_deduction,
        margin=itemized_estimate - standard_deduction,
        property_tax_included=False,
        salt_cap_not_applied=True,
    )


def _load_mortgage_accounts(user_id: int) -> list:
    """Return the user's active MORTGAGE accounts -- Schedule A line 8's domain.

    Deliberately NOT ``_load_common_data``'s ``debt_accounts`` selection, which
    this used to mirror, and the divergence IS the fix.  The two answer different
    questions: that one asks "what do I owe on?" and rightly takes every
    amortizing account; this one asks "whose interest is deductible as home
    mortgage interest?", and only a mortgage's is.

    Mirroring the debt selection put a CAR LOAN's interest into the home-mortgage
    deduction.  ``has_amortization`` is set on ``AUTO_LOAN``, ``STUDENT_LOAN``,
    ``PERSONAL_LOAN`` and ``HELOC`` as well as ``MORTGAGE``, so every one of them
    was summed into ``schedule_a.components.mortgage_interest``.  Personal
    interest (car, personal loan) is not deductible at all, and student-loan
    interest is an above-the-line adjustment, never Schedule A -- so a user with
    a car loan had their itemize-vs-standard comparison inflated by its full
    annual interest, and could be told to itemize when the standard deduction
    wins.

    Selected by account_type ID (the project's ref-table rule: IDs for logic),
    not by a collateral link: the TYPE is the user's own declaration that the
    account is a mortgage, whereas ``collateral_account_id`` is optional and a
    real mortgage may simply not have it filled in.

    **Known omission, deliberate.**  A HELOC's interest IS deductible when the
    proceeds bought, built, or substantially improved the residence, and is not
    otherwise -- a use-of-proceeds fact the app does not record.  This Schedule A
    is an informational itemize-vs-standard check that already omits what it
    cannot source unambiguously (property tax, ``property_tax_included=False``);
    excluding the HELOC follows that stance rather than guessing at the
    taxpayer's intent.  Revisit if the app ever records use of proceeds.

    Args:
        user_id: The owning user.

    Returns:
        The active mortgage account list (possibly empty).
    """
    mortgage_type_id = ref_cache.acct_type_id(AcctTypeEnum.MORTGAGE)
    return [
        a for a in load_active_accounts_with_types(user_id)
        if a.account_type_id == mortgage_type_id
    ]


def _build_chips(
    liability: AnnualLiability,
    box1_wages: Decimal,
    bracket_set,
    next_stub: date | None,
) -> TaxChips:
    """Build the hero-band rate + timing chips.

    ``effective_rate`` = ``(federal + state liability) / box1_wages``
    quantised to four places, ``None`` when box 1 is non-positive (zero-safe
    -- the zero-wage / zero-period degrade case).  ``marginal_rate`` is the
    bracket rate containing federal taxable (``ZERO`` when no bracket set
    resolves).

    Args:
        liability: The liability (federal taxable + both liabilities).
        box1_wages: The effective-rate denominator.
        bracket_set: The year's
            :class:`~app.services.tax_config_service.FederalTaxRules` (or
            ``None``).
        next_stub: The precomputed next-payday date (or ``None``).

    Returns:
        The populated :class:`TaxChips`.
    """
    combined_liability = liability.federal.liability + liability.state.liability
    if box1_wages > ZERO:
        effective_rate = (combined_liability / box1_wages).quantize(
            _RATE_QUANTUM, rounding=ROUND_HALF_UP,
        )
    else:
        effective_rate = None

    brackets = bracket_set.brackets if bracket_set is not None else []
    marginal_rate = tax_calculator.marginal_rate_for(
        liability.federal.taxable, brackets,
    )
    return TaxChips(
        effective_rate=effective_rate,
        marginal_rate=marginal_rate,
        next_stub=next_stub,
    )


def _next_stub(periods: list, today: date) -> date | None:
    """Return the earliest payday strictly after *today* among *periods*.

    Args:
        periods: The year's pay periods (each ``start_date`` is its payday).
        today: The reference date.

    Returns:
        The next payday ``date`` after ``today``, or ``None`` when none
        remains in the year.
    """
    future = [p.start_date for p in periods if p.start_date > today]
    return min(future) if future else None


def _build_assumptions(profiles: tuple) -> TaxAssumptions:
    """Build the structured non-liability disclosures the T-P4 card renders.

    Filing inputs come from the PRIMARY profile; when more than one profile
    is active the ``filing_inputs_from`` field names it (else ``None``).

    Args:
        profiles: The active salary profiles, the primary (filing inputs +
            state) first.

    Returns:
        The populated :class:`TaxAssumptions`.
    """
    primary = profiles[0]
    return TaxAssumptions(
        filing=FilingInputs(
            filing_status_id=int(primary.filing_status_id),
            filing_status_name=primary.filing_status.name,
            state_code=primary.state_code,
        ),
        disclosures=ModellingDisclosures(
            actc_modeled=True,
            phase_out_not_modeled=True,
        ),
        active_profile_count=len(profiles),
        filing_inputs_from=primary.name if len(profiles) > 1 else None,
    )
