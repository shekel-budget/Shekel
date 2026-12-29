"""Stand-ins for the rows the paycheck engine reads: a profile, its raises, lines and pay list, and
a year's tax rules, with the year's wages the engine counts on them.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import CalcMethodEnum, PaycheckLineKindEnum, TaxTypeEnum
from app.services.recurrence import FIRST_PLACE_IN_LINE
from app.services.tax_config_service import StateWithholdingRules
from tests._tax_configs import hand_built_law, payroll_on

#: The owner of every stand-in here by default: :class:`FakeRule`'s and
#: :class:`FakeProfile`'s.  The two must agree, because the calendar the
#: :func:`payroll_basis` helper derives belongs to the PROFILE's owner and the
#: engine refuses a rule resolved against another owner's schedule.  No user
#: row has this id, which is fine: nothing here reads the owner from the
#: database, only compares the rule's owner with the calendar's.
_STAND_IN_OWNER = 1


class FakeRaise:
    """Minimal stand-in for a SalaryRaise ORM object."""

    def __init__(self, percentage=None, flat_amount=None,
                 effective_date=date(2026, 3, 1),
                 is_recurring=False, terminal_year=None):
        """A raise of *percentage* or *flat_amount*, starting on *effective_date*."""
        self.percentage = Decimal(str(percentage)) if percentage else None
        self.flat_amount = Decimal(str(flat_amount)) if flat_amount else None
        # The day the raise starts (plan step salary step#3048,
        # ruling#3090); a year and a month, landed on the 1st, until then.
        self.effective_date = effective_date
        self.is_recurring = is_recurring
        # The last year the raise is believed to happen, None for
        # indefinitely.  REQUIRED on the stand-in since plan step
        # salary:S3-c: the walk reads it as a plain attribute now, so a
        # double without it no longer silently reads as "no end year".
        self.terminal_year = terminal_year
        # The one attribute the engine reads of the type -- what the model
        # exposes as a property and ``RaiseTerms`` carries as a field (plan
        # step salary:S3-f-1); it carried a type OBJECT until then.
        self.raise_type_name = "merit"


class FakeLineKind:
    """A line kind's stand-in, holding its name."""

    def __init__(self, name="pre_tax_deduction"):
        """Hold *name*."""
        self.name = name


class FakeCalcMethod:
    """A calculation method's stand-in, holding its name."""

    def __init__(self, name="flat"):
        """Hold *name*."""
        self.name = name


class FakeRule:
    """Minimal stand-in for a deduction's ``RecurrenceRule`` row.

    Carries exactly the attributes :func:`app.services.recurrence
    .recurrence_spec` reads off a row (plan step salary:R15-b), so the engine
    resolves it against the basis's calendar as it would a stored rule.
    ``user_id`` is what the row's owning arc would answer; the calendar the
    :func:`payroll_basis` helper derives belongs to the profile's owner, and
    both default to :data:`_STAND_IN_OWNER`.
    """

    def __init__(self, *, unit, placement, starts_on, interval_n=1,
                 max_per_month=None, user_id=_STAND_IN_OWNER):
        """Repeat every *interval_n* of *unit* from *starts_on*, with no end."""
        self.user_id = user_id
        self.unit_id = ref_cache.recurrence_unit_id(unit)
        self.placement_id = ref_cache.period_placement_id(placement)
        self.interval_n = interval_n
        self.starts_on = starts_on
        self.max_per_month = max_per_month
        self.nominal_day = None
        # The column plan step recurrence:R8-c (task#2676) added, which
        # ``recurrence_spec`` reads off every row: ``None`` reads the first
        # date by its day of the month, as every migrated line's rule does.
        self.weekday_reading = None
        self.end_date = None
        self.max_occurrences = None
        # Where the line's one set of terms starts, its first place, which
        # ``recurrence_spec`` carries off the newest set (step#5218).  This stands for
        # both rows, so its newest terms are its own.
        self.from_place = FIRST_PLACE_IN_LINE
        # The line's own: the first place its end may stop, stored only with an end.
        self.end_from_place = None
        self.newest = self


class FakeDeduction:
    """Minimal stand-in for a PaycheckLine ORM object."""

    def __init__(self, name="401k", amount="200", recurrence_rule=None,
                 calc_method="flat", paycheck_line_kind="pre_tax_deduction",
                 inflation_enabled=False, inflation_rate=None,
                 inflation_effective_month=None, is_active=True,
                 annual_cap=None):
        """A line of *amount*, on every paycheck unless *recurrence_rule* says which."""
        self.name = name
        self.amount = Decimal(str(amount))
        # The line's cadence (plan step salary:R15-b): a :class:`FakeRule`,
        # or ``None`` for every paycheck, as the real column pair reads.
        self.recurrence_rule = recurrence_rule
        self.calc_method = FakeCalcMethod(calc_method)
        self.paycheck_line_kind = FakeLineKind(paycheck_line_kind)
        self.inflation_enabled = inflation_enabled
        self.inflation_rate = Decimal(str(inflation_rate)) if inflation_rate else None
        self.inflation_effective_month = inflation_effective_month
        self.is_active = is_active
        # Calendar-year dollar ceiling (PaycheckLine.annual_cap); None =
        # uncapped.  Mirrors the real model column the calculator clamps on.
        self.annual_cap = Decimal(str(annual_cap)) if annual_cap is not None else None
        # Resolve integer IDs from the ref_cache for ID-based comparisons.
        _timing_map = {e.value: e for e in PaycheckLineKindEnum}
        _method_map = {e.value: e for e in CalcMethodEnum}
        self.paycheck_line_kind_id = ref_cache.paycheck_line_kind_id(
            _timing_map[paycheck_line_kind],
        )
        self.calc_method_id = ref_cache.calc_method_id(_method_map[calc_method])


class FakeBracket:
    """A federal bracket's stand-in: its two ends, its rate and its place."""

    def __init__(self, min_income, max_income, rate, sort_order):
        """Tax *rate* on income between *min_income* and *max_income*."""
        self.min_income = min_income
        self.max_income = max_income
        self.rate = rate
        self.sort_order = sort_order


class FakeFederalRules:
    """A stand-in for one filing status's federal rules, which withholds on them too."""

    def __init__(self, standard_deduction=Decimal("15000"),
                 child_credit_amount=Decimal("2000"),
                 other_dependent_credit_amount=Decimal("500"),
                 brackets=None):
        """Hold a year's deduction, its two credits and its *brackets*, none unless given."""
        self.standard_deduction = standard_deduction
        self.child_credit_amount = child_credit_amount
        self.other_dependent_credit_amount = other_dependent_credit_amount
        self.brackets = brackets or []

    @property
    def withholding_rules(self):
        """The rules withholding prices on: these, as the fake states no withholding figure.

        Mirrors
        :attr:`app.services.tax_config_service.FederalTaxRules.withholding_rules`,
        which the withholding formula reads (ruling#3213).
        """
        return self


class FakeStateTaxRules:
    """A made-up flat-rate state whose employers withhold on its return's own figures.

    Its withholding figures (step#2682) are its return's: the rate, and the
    standard deduction (``$0.00`` unless given) with or without a
    certificate, so a case here grades what it names and not North
    Carolina's NC-30, which ``test_tax_calculator/test_state_withholding.py``
    grades.  The paycheck's state line is NC-30's method on them:
    ``(taxable x 26 - deduction) x rate / 26`` to the whole dollar.  An
    allowance takes out a made-up $1,000.00 a year.
    """

    def __init__(self, flat_rate="0.045", standard_deduction="0.00"):
        """Tax *flat_rate* on what is over *standard_deduction*."""
        self.state_code = "XX"
        self.flat_rate = Decimal(str(flat_rate))
        self.standard_deduction = Decimal(standard_deduction)
        self.tax_type = TaxTypeEnum.FLAT
        self.withholding = StateWithholdingRules(
            rate=self.flat_rate,
            standard_deduction=self.standard_deduction,
            allowance=Decimal("1000.00"),
            no_certificate_deduction=self.standard_deduction,
        )


class FakeFicaRules:
    """A stand-in for a year's Social Security and Medicare rules."""

    def __init__(self, ss_rate="0.062", ss_wage_base="168600",
                 medicare_rate="0.0145", medicare_surtax_rate="0.009",
                 medicare_surtax_threshold="200000"):
        """Hold the two rates, the wage base and the surtax with its threshold."""
        self.ss_rate = Decimal(str(ss_rate))
        self.ss_wage_base = Decimal(str(ss_wage_base))
        self.medicare_rate = Decimal(str(medicare_rate))
        self.medicare_surtax_rate = Decimal(str(medicare_surtax_rate))
        self.medicare_surtax_threshold = Decimal(str(medicare_surtax_threshold))


def wages_before(basis, payday):
    """Return the year's Medicare wages before *payday*, as the engine counts them.

    The Medicare wages of the engine's year count
    (:class:`~app.services.paycheck_calculator._stubs.YearToDate`), which
    replaced ``_calendar_questions._get_cumulative_wages`` at plan step
    step#2637.  For a profile no pay stub prices, as every caller of this
    helper's is, they are the sum of each earlier payday's Social Security
    and Medicare wages, whatever the law: a stub's Medicare difference is the
    only thing that adds more.  So the law here is the default
    :class:`FakeFicaRules`, priced on no income-tax rules, read through the
    count a :class:`~app.services.paycheck_calculator.Payroll` holds
    (ruling#5356).

    Args:
        basis: The :class:`~app.services.payroll_basis.PayrollBasis`.
        payday: The day whose year to date is wanted.  Excluded.

    Returns:
        The wages, ``0`` for the year's first payday.
    """
    configs = hand_built_law(
        payday.year, bracket_set=None, state_config=None, fica_config=FakeFicaRules(),
    )
    return payroll_on(basis, {payday.year: configs}).year_to_date.at(payday).medicare_wages


@dataclass(frozen=True)
class FakePayEntry:
    """Minimal stand-in for a ``SalaryPayEntry`` row: the two fields the engine reads."""

    payday: date
    amount: Decimal


class FakeProfile:
    """Minimal stand-in for a SalaryProfile ORM object.

    **It carries no paycheck count**, and has not since plan step R-F16 dropped
    ``salary_profiles.pay_periods_per_year``.  How often the owner is paid
    reaches the engine on the :class:`PayrollBasis` beside the profile, which
    every call here builds through the shared ``payroll_basis`` helper.

    **It carries a pay LIST, not a yearly figure**, since plan step
    salary:X-av-3a replaced ``annual_salary`` with ``salary.pay_entries``: one
    entry paying *pay* (one paycheck's gross) from *pay_from*, by default
    2026-01-02, the first payday of the ``biweekly_periods`` fixture.

    **It holds no pay stub**, so every paycheck here is priced by the tax
    formulas alone; pricing from a stub (plan step salary:S11-c-2c) is
    the ``test_paycheck_stub_pricing`` package's, on real rows.

    **It names an owner** (``user_id``, :data:`_STAND_IN_OWNER` by default),
    because ``payroll_basis`` derives the calendar for the profile's owner.

    **Its state certificate is a new profile's** (step#2682): no NC-4 on file
    (allowances ``None``) and no additional amount.
    """

    def __init__(self, pay, raises=None, lines=None,
                 created_at=None, pay_from=date(2026, 1, 2),
                 additional_income=0, additional_deductions=0,
                 extra_withholding=0, qualifying_children=0,
                 other_dependents=0, *, user_id=_STAND_IN_OWNER):
        """Pay *pay* each paycheck from *pay_from*, with *raises* and *lines* where given."""
        self.user_id = user_id
        self.pay_entries = [FakePayEntry(pay_from, Decimal(str(pay)))]
        # The job's pay periods end six days before payday
        # (ruling#3096), as every profile the suite builds states.
        self.period_end_days_before_payday = 6
        self.raises = raises or []
        self.lines = lines or []
        self.pay_stubs = []
        self.created_at = created_at
        self.additional_income = Decimal(str(additional_income))
        self.additional_deductions = Decimal(str(additional_deductions))
        self.extra_withholding = Decimal(str(extra_withholding))
        self.qualifying_children = qualifying_children
        self.other_dependents = other_dependents
        self.state_withholding_allowances = None
        self.state_extra_withholding = Decimal("0.00")
