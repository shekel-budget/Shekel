"""
Shekel Budget App -- Paycheck engine: the INCOME-TAX formulas, federal and state.

The per-paycheck wage figures the income-tax formulas read
(:class:`_WageBasis`) and the formulas themselves, :func:`_income_taxes`:
IRS Pub 15-T federal withholding (:func:`_bracket_federal`) plus the state's
own withholding method, North Carolina's NC-30 (:func:`_bracket_state`, since
step#2682).  Each reads its wage off the kind table (task#5450): state the
income-tax wage, its column; federal the same column's two sides, the taxed
gross and the pre-tax deductions, as the withholding worksheet takes them, of
which the income-tax wage is the difference (task#5500), so the two income
taxes read one wage.  Both count the "Taxed, not paid to you" lines as well
as the money paid (step#2638, **ruling#5261**).

**Since plan step salary:S11-c-2c the formulas are one path, and a pay stub is
the other** (rulings **R-SAL42**, **R-SAL54**, **R-SAL55**): :mod:`._stubs`
runs these formulas twice -- on the paycheck and on the stub that prices it --
and adds their difference to the stub's own federal and state figures.  Until
then this leaf also held a calibrated path, one stub's four EFFECTIVE RATES
applied to every paycheck (``_calibrated_tax_lines``, through
``calibration_service``), and a ``_tax_lines`` that picked between the two;
both went with the rates.

**Social Security and Medicare left this leaf at step#2637**
(ruling#5248): they are measured against the year's payroll taxes, which
:mod:`._stubs` counts forward a payday at a time, each paycheck at what it
was charged, so they are priced where that count is.  Neither income-tax
formula reads the year to date, which is why these two stayed.

Split out of the one-module engine at plan step **salary:C12** (ledger row
**P64**).  Imports the tax services below the engine, and nothing of the
package.
"""
from dataclasses import dataclass
from decimal import Decimal

from app.services import tax_calculator
from app.utils.money import ZERO

from ._breakdown import PayTotals


@dataclass(frozen=True)
class _WageBasis:
    """The per-paycheck wage figures income-tax withholding is computed from.

    What the paycheck adds up to, and the count the formulas annualise the
    period's wages by, which is a fact of the same paycheck.  Since plan step
    **salary:S11-c-2c** a pay stub's own paycheck is one of these too
    (:mod:`._stubs`): the stub's totals by the kinds it records, and the
    count in force on ITS payday.  The formulas take the whole
    :class:`~._breakdown.PayTotals` since step#2638 (**ruling#5263**) rather
    than a gross, a taxable wage and a pre-tax total a caller lined up, so no
    figure here can be of another paycheck.  It carried the Social Security
    and Medicare wages' year-to-date too until step#2637, when those two
    taxes moved to :mod:`._stubs`.

    Attributes:
        totals: The period's :class:`~._breakdown.PayTotals`.  State income
            tax is charged on its :attr:`~._breakdown.PayTotals.taxable_wages`,
            and federal on its :attr:`~._breakdown.PayTotals.taxed_gross` less
            its :attr:`~._breakdown.PayTotals.pre_tax`, each annualised: the
            two sides of the income-tax column, whose difference is the wage
            state reads (task#5500).  Both count what is taxed and never paid
            as well as the money paid since step#2638 (**ruling#5261**).
        periods_per_year: How many paychecks a year the rhythm in force on
            the payday pays -- the full-year count IRS Pub 15-T annualises a
            period's wages by, and the state tax is annualised and divided
            back by.  **Per paycheck since plan step salary:X-av-2** (ruling
            **R-SAL66**; ledger row **SAL-569**): it was the basis's
            ``periods_per_year``, the LATEST era's count, so a paycheck paid
            under an earlier rhythm was annualised at a count it was never
            paid at.  It arrives from
            :meth:`~app.services.payroll_basis.PayrollBasis.base_pay_on`, the
            read that prices the same paycheck's salary at that rhythm, so the
            rhythm it is paid at and the annualiser cannot part.
    """
    totals: PayTotals
    periods_per_year: Decimal


@dataclass(frozen=True)
class _IncomeTaxes:
    """The two income-tax withholding lines the formulas price for one paycheck.

    Attributes:
        federal: The federal withholding (IRS Pub 15-T).
        state: The state withholding.
    """
    federal: Decimal
    state: Decimal


def _income_taxes(basis, wages, tax_configs) -> _IncomeTaxes:
    """Compute the federal and state withholding: IRS Pub 15-T and the state's NC-30.

    Args:
        basis: The :class:`~app.services.payroll_basis.PayrollBasis` -- read
            for the W-4 federal inputs and the state certificate's.
        wages: The per-paycheck :class:`_WageBasis`: what the paycheck adds up
            to, and the count Pub 15-T annualises the period's wages by.
        tax_configs: dict with ``bracket_set`` and ``state_config``, either
            of which may be ``None`` (a filing status or a year the law does
            not model), which withholds ``$0.00`` of that tax.

    Returns:
        The :class:`_IncomeTaxes`.
    """
    totals = wages.totals
    pay_periods_per_year = wages.periods_per_year
    bracket_set = tax_configs.get("bracket_set")
    federal = (
        _bracket_federal(
            basis.profile, totals.taxed_gross, pay_periods_per_year,
            bracket_set, totals.pre_tax * pay_periods_per_year,
        )
        if bracket_set
        else ZERO
    )
    state = _bracket_state(
        basis.profile, totals.taxable_wages, pay_periods_per_year,
        tax_configs.get("state_config"),
    )
    return _IncomeTaxes(federal=federal, state=state)


def _bracket_federal(profile, gross_biweekly, pay_periods_per_year, bracket_set,
                     annual_pre_tax):
    """Return the bracket-based biweekly federal withholding (IRS Pub 15-T).

    Reads the W-4 inputs off ``profile`` and delegates to
    :func:`tax_calculator.calculate_federal_withholding`.

    Args:
        profile: The SalaryProfile (read for the W-4 inputs).
        gross_biweekly: The period's taxed gross to withhold against
            (:attr:`~._breakdown.PayTotals.taxed_gross`): what the kind
            table's income-tax column adds to base pay (task#5500).
        pay_periods_per_year: The full-year denominator IRS Pub 15-T
            annualises against, off :attr:`_WageBasis.periods_per_year`.
        bracket_set: The year's
            :class:`~app.services.tax_config_service.FederalTaxRules` for the
            filer's status; the formula withholds on their
            ``withholding_rules`` (ruling#3213).
        annual_pre_tax: Annualised pre-tax deduction total
            (:attr:`~._breakdown.PayTotals.pre_tax`): what the income-tax
            column takes, so *gross_biweekly* less it, a period at a time,
            is the income-tax wage state withholding reads (task#5500).

    Returns:
        Decimal biweekly federal withholding.
    """
    w4 = tax_calculator.W4Inputs(
        additional_income=getattr(profile, "additional_income", 0) or 0,
        pre_tax_deductions=annual_pre_tax,
        additional_deductions=getattr(profile, "additional_deductions", 0) or 0,
        qualifying_children=getattr(profile, "qualifying_children", 0) or 0,
        other_dependents=getattr(profile, "other_dependents", 0) or 0,
        extra_withholding=getattr(profile, "extra_withholding", 0) or 0,
    )
    return tax_calculator.calculate_federal_withholding(
        gross_biweekly, pay_periods_per_year, bracket_set, w4,
    )


def _bracket_state(profile, taxable_biweekly, pay_periods_per_year, state_config):
    """Return the period's state withholding, as the employer withholds it.

    **The state's withholding method, on the employee's certificate**
    (ruling#5239, step#2682): North Carolina's NC-30, priced by
    :func:`tax_calculator.calculate_state_withholding` on the profile's NC-4
    entries.  Until step#2682 this priced the year's RETURN tax spread over
    the paychecks (``calculate_state_tax``, the liability's formula), which
    is not what an employer takes: 0.1% short of the rate, a joint filer's
    $25,500 deduction where NC-30 allows $12,750, no allowances, at the cent
    where NC-30 rounds to the dollar (finding#2684).

    The certificate is today's on both sides of a pay stub's difference, as
    the W-4 is (ruling R-SAL101, :mod:`._stubs`); each side prices on its own
    year's law, so a rate change between a stub and its paycheck moves the
    allowances' worth with it.

    Args:
        profile: The SalaryProfile (read for the NC-4's allowances, ``None``
            for no NC-4 on file, and its additional amount each paycheck).
        taxable_biweekly: The income-tax wage, floored at zero,
            :attr:`~._breakdown.PayTotals.taxable_wages`: it counts the
            "Taxed, not paid to you" lines (step#2638, **ruling#5261**).
        pay_periods_per_year: The full-year count the pay is annualised by
            and divided back by, off :attr:`_WageBasis.periods_per_year`.
        state_config: The year's
            :class:`~app.services.tax_config_service.StateTaxRules` (or None).

    Returns:
        Decimal period state withholding, whole dollars written at the cent.
    """
    certificate = tax_calculator.StateCertificate(
        allowances=profile.state_withholding_allowances,
        additional_withholding=profile.state_extra_withholding,
    )
    return tax_calculator.calculate_state_withholding(
        taxable_biweekly, pay_periods_per_year, state_config, certificate,
    )
