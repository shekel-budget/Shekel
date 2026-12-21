"""
Shekel Budget App -- Paycheck engine: PRICING one paycheck, and a list of them.

The two public entries: :func:`calculate_paycheck`, which prices ONE
paycheck by composing the other leaves in the order its own numbered steps
name -- the payday's base pay off the basis (the per-paycheck rate its pay
list walks to, and the paychecks a year its rhythm pays), the
taxable earning lines and the gross they make, the deduction
passes, the after-tax earning lines, the four taxes (from the paycheck's pay
stub, or the formulas alone: :mod:`._stubs`), the net -- and
:func:`project_salary`, the batch over a period list that is nothing but a
loop over the first on one :class:`~._stubs.Payroll` (ruling#5356).

Split out of the one-module engine at plan step **salary:C12** (ledger row
**P64**).  This is the leaf that imports every other one; nothing else in
the package imports it.  The public names are re-exported by the package,
which is the door every caller uses.
"""

from collections.abc import Sequence

from app.services.pay_calendar import DerivedPeriod
from app.utils.money import ZERO

from ._breakdown import (
    Earnings,
    PaycheckBreakdown,
    PeriodInfo,
    every_priced_line,
    waterfall_net,
    waterfall_taxable,
)
from ._calendar_questions import _is_third_paycheck, _month_ordinal
from ._lines import (
    _compute_deductions,
    _LineContext,
    priced_after_tax,
    priced_gross,
)
from ._stub_figures import Pay
from ._stubs import Payroll, priced_taxes


def calculate_paycheck(payroll: Payroll, period: DerivedPeriod):
    """Calculate a single paycheck for a given period.

    The BASE pay is what the profile's pay list pays on the payday: each
    weekday of the paycheck's pay period at the pay in force that day -- the
    entry in force, carried across any change of rhythm and raised by each
    forecast raise landing after that entry opens, each step rounded to the
    cent (:meth:`~app.services.payroll_basis.PayrollBasis.base_pay_on`, since
    plan step **salary:X-av-3a**, weekday by weekday since task#3100;
    the post-raise annual over the payday's count until then).  It is a
    RATE: the same figure for every paycheck in one salary segment, but the
    one paycheck a raise starts inside, which pays each side's share of its
    weekdays (**ruling#3089**); a function of the pay list, the raises,
    the rhythm and the paycheck's own pay period alone --
    the payday SET does not reach it.  See
    the package docstring section "The per-paycheck gross -- a RATE, not a share
    of a year" for what that replaced (plan step **balance:X-aw**, ruling
    **balance:R-HW**, superseding audit MED-05 / PA-07).  **The gross is the
    base plus the taxable earning lines admitted on the payday, since plan
    step salary:R18-b** (ruling **R-SAL38**), and the net adds the after-tax
    earning lines after the withholding; both come from the one pass that
    prices the deductions, through :mod:`._lines`.

    Args:
        payroll:      The :class:`~._stubs.Payroll` the paycheck is priced
                      from (ruling#5356): its pay contract, the law of each
                      tax year and the year's count, which the pricer holds
                      for its life.  Its pay contract
                      (:attr:`~._stubs.Payroll.basis`) is this owner's salary
                      profile (with its deductions) bound to the pay CALENDAR
                      their paychecks arrive on, naming the RAISE SET the
                      paycheck is priced under (plan step salary:S3-f-1; read
                      through ``basis.raises``, never off the profile).  The
                      calendar carries both facts the engine needs beyond the
                      profile: the cadence it divides the salary by -- the
                      era's in force on the payday, since plan step
                      salary:X-av-2 (assuming biweekly would model a
                      weekly-paid owner's income at half its true value) --
                      and the payday set the calendar questions are counted
                      over -- and, since plan step salary:R15-b, the calendar
                      each deduction's cadence rule is resolved against.  It
                      was a bare cadence beside an ``all_periods`` sequence
                      until plan step **balance:X-bh-1**; see the package
                      docstring's "The four calendar questions" for what a
                      partial sequence cost.  The paycheck is priced on its
                      own tax year's law and each pay stub on its own payday's
                      (ruling **R-SAL77**, :func:`~._stubs.priced_taxes`).
        period:       The ``DerivedPeriod`` this paycheck is for.

    Raises:
        ValueError: The law refuses the paycheck's year, or the year of a
            switched-on stub that prices it or an earlier payday of its year
            (:func:`~._stubs.priced_taxes`).

    Returns:
        PaycheckBreakdown dataclass.
    """
    basis = payroll.basis
    # Steps 1-2: the payday's base pay, read ONCE -- each weekday it pays
    # for at the pay in force that day (off the basis's raise set; plan step
    # salary:X-av-3a, task#3100), its rate, and the rhythm in force on
    # the payday (plan step salary:X-av-2).  Deliberately
    # NOT a function of the payday SET: that is what plan step balance:X-aw
    # removed (finding N-239).  The rate is the base every percentage line is
    # a percentage of (ruling R-SAL38); the count is what the withholding
    # below annualises by.
    base_pay = basis.base_pay_on(period.start_date)
    base_biweekly = base_pay.per_paycheck

    # Step 3: this payday's position in its month -- read BEFORE any line is
    # priced, because the read is where a payday this calendar cannot place
    # is REFUSED (``_month_ordinal`` raises), and a refusal that came after
    # the deduction passes would let them price a foreign payday first (an
    # adversarial review of plan step salary:R15-b, which moved each line's
    # cadence off the ordinal and onto its rule).  What survives of the
    # ordinal's own readers is the cockpit's third-paycheck badge below.
    month_ordinal = _month_ordinal(basis.calendar, period.start_date)

    # Step 3b: the gross -- base pay plus the taxable earning lines admitted
    # on this payday (plan step salary:R18-b), from the ONE producer the
    # year's payroll-tax count prices the earlier paydays with.  Every
    # kind's pass shares this per-paycheck context; each line's cadence is
    # its rule's answer through the basis (plan step salary:R15-b).
    line_ctx = _LineContext(basis, period.start_date, base_biweekly)
    taxable_lines, gross_biweekly = priced_gross(line_ctx)

    # Steps 4 & 8: the pre- and post-tax deduction passes.
    deductions = _compute_deductions(line_ctx)

    # Step 5: Taxable income (for display; the formulas compute their own
    # from the same rule, on this paycheck and on a pricing stub's).
    taxable_biweekly = waterfall_taxable(gross_biweekly, deductions.total_pre_tax)

    # Step 5b: the after-tax earning lines -- untaxed, joining the deposit
    # after every deduction and withholding (plan step salary:R18-b).  Priced
    # BEFORE the taxes since plan step salary:S11-e (ledger row SAL-597) so the
    # stub picker below reads every priced line through the one spelling,
    # ``every_priced_line``; they read nothing the taxes produce.
    after_tax_lines = priced_after_tax(line_ctx)

    # Steps 6-7: the four taxes, from the latest switched-on pay stub on or
    # before the payday with the same TAXED lines -- the kinds a tax formula
    # reads, kept by ``_stub_figures``' one filter off every line this
    # paycheck priced -- else of any lines, else the formulas alone (plan step
    # salary:S11-c-2c; rulings R-SAL42, R-SAL54).  The Social Security
    # withheld and the Medicare wages before each side's payday, counted from
    # the latest stub's printed year to date and each paycheck since at what
    # it was charged (step#2637), feed the yearly Social Security limit and
    # the Medicare surtax threshold (CRIT-03 / F-037).
    taxes = priced_taxes(
        payroll,
        Pay(
            period.start_date, gross_biweekly, deductions.total_pre_tax,
            deductions.total_pre_fica,
        ),
        every_priced_line(taxable_lines, deductions, after_tax_lines),
    )

    # Step 9: Net pay, through the waterfall a transcribed pay stub shares.
    net_pay = waterfall_net(
        gross_biweekly, deductions.total_pre_tax, taxes.total,
        deductions.total_post_tax,
        sum((line.amount for line in after_tax_lines), ZERO),
    )

    return PaycheckBreakdown(
        period=PeriodInfo(
            period.start_date, period.period_id,
            _is_third_paycheck(month_ordinal),
            basis.banner_on(period),
            cadence=base_pay.cadence,
        ),
        earnings=Earnings(
            base_pay.annual, base_biweekly, gross_biweekly,
            taxable_biweekly, net_pay,
            taxable=taxable_lines, after_tax=after_tax_lines,
        ),
        taxes=taxes,
        deductions=deductions,
    )


def project_salary(payroll: Payroll, periods: Sequence[DerivedPeriod]):
    """Generate paycheck breakdowns for all given periods.

    Each period is priced by :func:`calculate_paycheck` on the one
    *payroll*, so each on its own tax year's law (DH-#30: a ~2-year horizon
    spans more than one tax year, and each period must use its own year's
    brackets and FICA wage base/cap, matching the recurrence engine that
    generates the stored grid amounts) and every one reading the same count
    of its year.  This module performs no DB access (purity contract): the
    law is the caller's, resolved as it is asked
    (:meth:`app.services.income_service.ProfilePaychecks.law`).

    Until ruling#5356 it took the pay contract beside exactly one of two
    tax-config sources -- one config set for every period, which only unit
    tests used, or a ``{tax_year: config set}`` mapping the caller resolved
    over every period's year and every pay stub's (``tax_years_for``) -- and
    refused a call handing both or neither.  :class:`~._stubs.Payroll` holds
    the law as one function of the year, so neither source nor the refusal
    survives.

    Args:
        payroll:          The :class:`~._stubs.Payroll` -- the salary profile
                          bound to its owner's pay CALENDAR (plan steps R-F16
                          and balance:X-bh-1), the law of each tax year and
                          the year's count.
        periods:          The paychecks to price, and ONLY that.  It was also
                          handed to each :func:`calculate_paycheck` as its
                          ``all_periods`` until plan step **balance:X-bh-1**,
                          so a caller passing a year slice was choosing the
                          engine's month and year context as well as its
                          output -- two questions on one argument, and the one
                          that could be got wrong was silent.  The context now
                          comes off ``basis.calendar``, so this list may be any
                          subset in any order and every breakdown is the same
                          as it would be alone.

    Returns:
        List of PaycheckBreakdown, one per period.

    Raises:
        ValueError: The law refuses a year a period or a pricing stub reads
            (:func:`calculate_paycheck`).
    """
    return [calculate_paycheck(payroll, period) for period in periods]
