"""
Shekel Budget App -- Paycheck engine: the four TAXES, priced from a pay stub.

**A paycheck's taxes are its pay stub's, corrected by the formulas** (plan
step **salary:S11-c-2c**; rulings **R-SAL42**, **R-SAL54**, **R-SAL55**,
**R-SAL58**, **R-SAL77**, **R-SAL100**; closes ledger row **SAL-565**).  The
latest switched-on stub dated on or before the paycheck with the SAME LINES
prices it; with none, the latest switched-on stub on or before it of ANY
lines; with none at all, the formulas alone (:func:`priced_taxes`).  Federal,
state and Medicare are then the stub's own figure plus what the app's
formulas say changed between the stub's paycheck and this one, floored at
``$0.00`` -- so a paycheck with the stub's lines and the stub's pay lands on
the stub, and a raise, a new tax year or a line's new amount moves it by what
the formulas price that change at.  **Social Security is the rule plus the
stub's steady difference, the yearly limit applied last to the whole charge,
since step#2637** (ruling#5248): ``max(0, min(round(rate x W) + e,
limit - withheld before))``, ``e`` the stub's printed figure less the rule on
its own wages (:meth:`YearToDate.charged`).  Until then it was the stub's
figure plus the difference of two capped formula runs, so past the limit the
stub's ``e`` was still charged (finding#2658).

Until this step one dated stub's four EFFECTIVE RATES priced every paycheck,
past and future, whatever its lines (``calibration_service``).  A third
paycheck in a month skips the Section 125 lines, so it took a normal
paycheck's Social Security and Medicare rates -- which carry those lines'
reduction -- on a base with nothing excluded, and was projected high (ledger
row **SAL-565**, measured on a production clone; the figure stays outside the
repository).  A stub of its own lines now prices it.

**How each side is priced** (the formulas run twice, on two paychecks):

* the PAYCHECK -- its taxed gross, its pre-tax lines, the year-to-date before
  its payday, the rhythm in force on it, and its own tax year's law;
* the STUB's paycheck -- the stub's base pay and every figure it records,
  added up as a paycheck's lines are (:func:`~._breakdown.pay_totals`), each
  by the kind THE STUB prints it under and never the line's current kind
  (**R-SAL58**), with the
  year-to-date and the rhythm in force on the STUB's payday and the law of
  the stub's own tax year (**R-SAL77**: a December stub prices a January
  paycheck through both years' tables, so a new year's law reaches every
  estimate).  The year-to-date is :class:`YearToDate`'s on both sides: the
  latest stub of the year's printed year to date, plus the app's own count
  of each paycheck since at what it was charged.

The W-4 entries, the NC-4's (step#2682), filing status and state are TODAY's
on both sides (ruling **R-SAL101**): the app keeps no dated history of them
yet, so a change made after the latest stub cancels out until a stub paid
under it is entered (plan step ``S16`` dates them; finding **SAL-591**).
Inside one tax year the NC-4's allowances cancel too, but for each side's
dollar rounding; across a change in the state's rate they do not, which is
why the profile asks them.  **The formulas charge Social Security and
Medicare on wages a "Pre-tax, all payroll taxes" line leaves since plan step
salary:S11-e** (**ruling#2639**; ledger row **SAL-566**; the kind table's
column for those wages since task#5450, which an amount taxed and never paid
to you joins, step#2638), on both sides: the paycheck's by the kind each
LINE is
priced as, the stub's by the kind the STUB records each figure under
(R-SAL58), so a stub that records a line under the other pre-tax kind than
its paycheck line now has prices the paycheck by that difference, which
the entry door lists as a kind that differs.

**Around the limit the employer's count decides, since step#2637**
(ruling#5247, finding#1595).  The year to date starts from the printed
year-to-date column of the latest switched-on stub of the year that records
one (:class:`YearToDate`), so where the app and the employer disagree about
whether the stub's paycheck had reached the limit -- the employer counting
wages the app never saw -- the employer's figures say whether the limit set
the stub's Social Security and where its Medicare met the surtax threshold,
and neither a whole tax nor its absence is carried into the paychecks it
prices.  Until then the year to date was the app's count alone.  S11-e
removed another cause, an all-payroll-taxes line counted toward the base,
and step#2637's limit on the whole charge a third, a stub's difference added
past the limit (finding#2658).

**What is left of it is a stub with no year-to-date.**  A stub saved before
a column of it existed, its pre-tax deductions' (step#7663) among them, does
not record it all (:func:`~._stub_figures.records_year_to_date`), and the
count passes over it to the latest stub of the year that does, else
to the app's own paychecks from the year's first, so a year whose stubs
record none keeps the disagreement until their figures are typed; the stub
page says so.  It moves ``$0.00`` for pay that never reaches the limit.

**A worker Social Security does not cover is ledger row SAL-596** (owner
step#2636).  The formulas always charge 6.2%, so a stub that prints
``$0.00`` Social Security prices every later paycheck at 6.2% of its pay
above the stub's (``0.00 + formulas(paycheck) - formulas(stub)``, floored),
and every paycheck before the first stub at the full 6.2%, where the deleted
calibration priced ``$0.00``.  It moves ``$0.00`` for a worker the tax covers.

**Which stub prices a paycheck, and what its figures add up to,** are
:mod:`._stub_figures`'s (the picker, :func:`~._stub_figures.stub_totals`
and the four printed taxes), moved there at step#2637.

**What the engine prices from is one value, :class:`Payroll`** (ruling#5356):
the pay contract, the law of each tax year, and the year's count, built once
by the pricer and held for its life.

Imports :mod:`._breakdown`, :mod:`._lines`, :mod:`._stub_figures` and
:mod:`._withholding`.  :mod:`._pricing` composes it, and the package
re-exports the name a caller outside it reads (:class:`Payroll`).
"""

from bisect import bisect_left
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from app.enums import WithholdingKindEnum
from app.services.pay_calendar import paydays_in_year_before
from app.services.paycheck_line_kinds import TAXED_KINDS
from app.services.payroll_basis import PayrollBasis
from app.services.tax_calculator import (
    FicaYearToDate,
    calculate_fica,
    medicare_wages_of_year_to_date,
    social_security_rule,
)
from app.utils.money import ZERO, round_money

from ._breakdown import TaxLines, pay_totals
from ._lines import _LineContext, priced_lines
from ._stub_figures import (
    Pay,
    _carried,
    _pricing_stub,
    _printed_taxes,
    _tax_rows,
    stub_totals,
    year_to_date_stubs,
)
from ._withholding import _income_taxes, _IncomeTaxes, _WageBasis


class Payroll:
    """What a profile's paychecks are priced from: its pay contract, the law, the year's count.

    **One value, built once by the pricer and held for its life** (ruling#5356,
    step#2637).  :class:`~app.services.income_service.ProfilePaychecks` builds
    one at construction and hands it to every
    :func:`~._pricing.project_salary` it runs, and the engine's two entries
    REQUIRE it in place of the pay contract and the tax law they took
    beside each other until then.  The count of the year's Social Security
    and Medicare (:class:`YearToDate`) is built HERE, from this value's own
    pay contract and law, so a count is never read under another contract
    or another law: no mismatched pair can be built, so nothing checks for
    one.  A pricer asking one payday at a time (``ProfilePaychecks.at``)
    therefore reads each year walked once, where a count built for each
    paycheck priced walked it again for every one (the cost is measured in
    :class:`YearToDate`).

    **The law is ONE function of the tax year**, the shape
    :meth:`~app.services.income_service.ProfilePaychecks.law` already had:
    the engine asks it for the paycheck's own year, and for each pay stub's
    year when that stub is read (ruling **R-SAL77**: a stub is priced on its
    own payday's law).  Until ruling#5356 it was a ``Law`` of two modes --
    one config set for every paycheck, or a ``{year: set}`` mapping -- and
    the first, which only tests used, lives in the tests now
    (``tests/_tax_configs.payroll_on``), never as an optional argument here.

    Args:
        basis: The :class:`~app.services.payroll_basis.PayrollBasis` -- the
            salary profile bound to its owner's pay calendar and the raise
            set it is priced under.
        law: Called with a tax year, it returns that year's config set: keys
            ``bracket_set`` (:class:`app.services.tax_config_service
            .FederalTaxRules`, whose ``withholding_rules`` the withholding
            formula prices on), ``state_config``
            (:class:`app.services.tax_config_service.StateTaxRules`),
            ``fica_config`` (:class:`app.tax_law.FicaRules`) and ``basis``
            (:class:`app.services.tax_config_service.TaxLawBasis`, which
            year's rules the three are, carried onto the paycheck's tax lines
            as their ``rules``).  It may refuse a year with ``ValueError``.
    """

    def __init__(self, basis: PayrollBasis, law: Callable[[int], dict]) -> None:
        """Bind the pay contract to its law, and start the year's count over both."""
        self._basis = basis
        self._law = law
        self._year_to_date = YearToDate(basis, law)

    @property
    def basis(self) -> PayrollBasis:
        """The pay contract: the salary profile, its owner's calendar and its raise set."""
        return self._basis

    def law(self, tax_year: int) -> dict:
        """Return the config set of *tax_year*'s law.

        Raises:
            ValueError: The law refuses *tax_year*.
        """
        return self._law(tax_year)

    @property
    def year_to_date(self) -> "YearToDate":
        """The year's count, over this value's own pay contract and law."""
        return self._year_to_date


def priced_taxes(payroll: Payroll, pay: Pay, lines) -> TaxLines:
    """Price a paycheck's four taxes: from its pay stub, or the formulas alone.

    Federal and state withholding are the pricing stub's figures plus what
    the formulas say changed between the stub's paycheck and this one, or the
    formulas alone with no stub (:func:`_income_taxes_of`).  Social Security
    and Medicare are what :class:`YearToDate` charges the paycheck
    (:meth:`YearToDate.charged`): the one rule the year's count charges every
    earlier payday by, so the paycheck and the count cannot disagree on what
    a payday was charged (step#2637).

    Args:
        payroll: The :class:`Payroll` the paycheck is priced from: its
            basis's ``pay_stubs`` are the candidates, its law prices the
            paycheck on its own year's and a stub on the stub's (**R-SAL77**),
            and its count is the year to date.
        pay: The paycheck's :class:`~._stub_figures.Pay`.
        lines: The paycheck's priced lines, of any kind; :func:`~._stub_figures._carried`
            keeps the taxed ones.

    Returns:
        The :class:`~._breakdown.TaxLines`, naming the stub that priced
        them, or ``None`` there for the formulas alone, and on either path
        the basis of the PAYCHECK's own year's law as their ``rules`` (plan
        step salary:X-at-6): the formulas' answer for the paycheck carries
        it, and a stub's figures move by what that law prices.

    Raises:
        ValueError: The law refuses the paycheck's year or a stub's year it
            reads, or a stub it reads lacks one of its four taxes
            (:func:`~._stub_figures._printed_taxes`).
    """
    basis = payroll.basis
    configs = payroll.law(pay.payday.year)
    carried = _carried(lines)
    stub = _pricing_stub(basis.pay_stubs, pay.payday, carried)
    count = payroll.year_to_date
    charge = count.charged(pay, carried, stub)
    income = _income_taxes_of(basis, pay, configs)
    if stub is not None:
        facts = count.stub_facts(stub)
        on_stub = _income_taxes_of(basis, facts.pay, payroll.law(stub.payday.year))
        income = _IncomeTaxes(
            federal=_floored(
                facts.printed[WithholdingKindEnum.FEDERAL_INCOME]
                + income.federal - on_stub.federal
            ),
            state=_floored(
                facts.printed[WithholdingKindEnum.STATE_INCOME]
                + income.state - on_stub.state
            ),
        )
    return TaxLines(
        federal=income.federal,
        state=income.state,
        social_security=charge.social_security,
        medicare=charge.medicare,
        stub_payday=None if stub is None else stub.payday,
        rules=configs["basis"],
    )


def _income_taxes_of(basis, pay: Pay, configs: dict) -> _IncomeTaxes:
    """Run the income-tax formulas on one paycheck's pay, at its payday's rhythm.

    Args:
        basis: The :class:`~app.services.payroll_basis.PayrollBasis`, read
            for the W-4 and NC-4 inputs and the rhythm in force on the payday.
        pay: The paycheck's :class:`~._stub_figures.Pay`, the app's own or a stub's.
        configs: The law of the paycheck's tax year.

    Returns:
        The :class:`~._withholding._IncomeTaxes` the formulas price.
    """
    return _income_taxes(
        basis,
        _WageBasis(pay.totals, basis.base_pay_on(pay.payday).periods_per_year),
        configs,
    )


def _floored(amount: Decimal) -> Decimal:
    """Return a priced tax, never below ``$0.00`` (ruling **R-SAL55**, "Never below $0.00").

    At the cent either way: a floored line is ``0.00``, as every other tax
    line is written.
    """
    return round_money(max(amount, ZERO))


#: The year to date before a year's first paycheck: nothing charged yet.
_NOTHING_YET = FicaYearToDate(social_security=ZERO, medicare_wages=ZERO)


@dataclass(frozen=True)
class PayrollCharge:
    """The Social Security and Medicare one paycheck is charged, and what it adds to its year.

    Attributes:
        social_security: Its Social Security.
        medicare: Its Medicare.
        adds: What it adds to the year's count (:class:`YearToDate`): its
            Social Security, and its Medicare wages with the wages its
            pay stub's Medicare difference stands for.
    """
    social_security: Decimal
    medicare: Decimal
    adds: FicaYearToDate


@dataclass(frozen=True)
class _StubFacts:
    """What pricing reads off one pay stub, derived once per :class:`YearToDate`.

    Attributes:
        pay: The stub's own paycheck as the formulas price it: its base pay
            and every figure it records, added up as a paycheck's lines are,
            each by the kind THE STUB prints it under (**R-SAL58**,
            :func:`~._stub_figures.stub_totals`), so an amount it records as
            taxed and never paid is in its wages (step#2638).
        printed: Its four printed taxes, by kind (:func:`~._stub_figures._printed_taxes`).
        limit_set: Whether the yearly Social Security limit set its printed
            Social Security: the rule on its wages is more than what was left
            of the limit before its payday.
        ss_difference: Its steady Social Security difference: its printed
            figure less the rule on its own wages.
        medicare_rule: The formulas' Medicare on its paycheck, at the
            Medicare wages before its payday.
    """
    pay: Pay
    printed: Mapping[WithholdingKindEnum, Decimal]
    limit_set: bool
    ss_difference: Decimal
    medicare_rule: Decimal


@dataclass(frozen=True)
class _PrintedYearToDate:
    """The year to date a pay stub prints, either side of its own paycheck.

    Attributes:
        before: Before its paycheck: what it prints less its own figures.
        after: Through its paycheck: what it prints.
    """
    before: FicaYearToDate
    after: FicaYearToDate


@dataclass
class _YearWalk:
    """One tax year's payroll taxes, walked forward from its first day.

    Attributes:
        starts: The year's switched-on pay stubs that record their year
            to date (:func:`~._stub_figures.year_to_date_stubs`), by
            payday: where the count starts again from the employer's figure.
        reach: Every payday and start of the year strictly before this day
            is walked.
        days: The days walked, ascending: the paydays and the starts'.
        after: ``after[i]`` is the year to date after ``days[i]``.
    """
    starts: dict[date, object]
    reach: date
    days: list[date] = field(default_factory=list)
    after: list[FicaYearToDate] = field(default_factory=list)


class YearToDate:
    """The year's Social Security and Medicare, counted forward a payday at a time.

    **One forward count replaces the replay of the year's wages** (step#2637;
    ruling#5248, finding#2658).  What a paycheck's Social
    Security and Medicare are measured against is what the year's earlier
    paychecks were CHARGED, each at what the app charges it: its pay stub's
    steady difference included, and the yearly limit applied to the whole
    charge (:meth:`charged`).  Until then
    ``_calendar_questions._get_cumulative_wages`` replayed the year's WAGES
    and the limit was applied to the rule alone, so a stub printing more than
    the rule went on adding its difference past the limit, uncounted toward
    it, and a year ended above ``ss_rate x ss_wage_base`` (finding#2658).

    **Social Security is counted in tax withheld and Medicare in wages**
    (:class:`~app.services.tax_calculator.FicaYearToDate`): the Social
    Security limit is a figure of tax and the surtax threshold one of wages.
    Each paycheck adds to the Medicare wages its own wages plus what its
    stub's Medicare difference stands for at the base Medicare rate, so a
    paycheck no stub prices adds its wages alone, as the replay did.

    **A paycheck's wages are what it adds up to** (step#2638,
    **ruling#5263**): each earlier payday is priced by the pass and added up
    by the function the paycheck priced is (:meth:`_charged_on`,
    :attr:`~._breakdown.PayTotals.fica_wages`), and a pay stub's own
    paycheck by the same function over what the stub records
    (:meth:`stub_facts`).  So an amount taxed and never paid to you
    (**ruling#5261**), such as the imputed cost of group-term life
    insurance, is in the wages each is charged on and in what each adds to
    the year, as it is in the employer's: a printed year to date holds the
    tax withheld on it, which is how the count reads it.

    **The count starts from the latest pay stub's printed year to date**
    (ruling#5247, finding#1595).  What was withheld before a paycheck is the
    year to date printed on the latest switched-on stub of its year on or
    before it that records one
    (:func:`~._stub_figures.records_year_to_date`), whichever stub prices
    the paycheck, plus what the app charged each paycheck since;
    for that stub's own paycheck, the figure less the stub's own amount.
    With no such stub it is what the app charged from the year's first
    paycheck.  The Medicare wages are those the printed Medicare stands for
    (:func:`~app.services.tax_calculator.medicare_wages_of_year_to_date`).
    So where the app and the employer disagree about the year, the employer's
    count decides: a stub whose Social Security the employer's limit set
    supplies no steady difference, and its Medicare rule is measured at the
    employer's threshold, so neither a whole tax nor its absence is carried
    into the paychecks it prices.

    **Each tax year is walked ONCE, forward, and remembered** (a
    :class:`_YearWalk` per year): its paydays and the paydays of the stubs it
    starts again from, in ascending order, never by
    recursion on the previous payday, because a legal one-day cadence holds
    365 paydays a year, past Python's recursion limit.  A paycheck reads its
    year to date by a bisect over the days walked.  A pay stub of an
    earlier tax year that prices one of this year's paydays reads ITS year's
    walk, on its own year's law (**R-SAL77**), so a December stub carries
    the year it was printed in, never the one it prices.

    **What a pay stub supplies is derived once per stub** (:class:`_StubFacts`):
    its paycheck, its printed figures, whether the limit set its Social
    Security, its steady difference and its Medicare rule.  A stub whose
    Social Security the limit set supplies no steady difference: its printed
    figure is the rest of a limit, not the employer's steady rounding, so the
    picker's next choice among the stubs the limit did not set supplies it
    (:meth:`_social_security_stub`), else ``$0.00``.

    **It lives as long as the** :class:`Payroll` **that builds it** (ruling#5356),
    which the pricer holds for its life, so a pricer asking one payday at a
    time walks each year once.  Until then it was built for each paycheck
    priced and walked the year again for every one.  Measured 2026-12-21 on a
    made-up profile of the developer's shape (thirteen lines, three stubs, a
    yearly 3% raise), one pricer asked a payday at a time over the 940
    paychecks from 2026 to 2061, two runs each on one machine: with no
    capped line the held count took 0.92-1.01 s, the replay of the year's
    wages it replaced 0.90-1.02 s and a count built per paycheck
    1.39-1.45 s; with a capped line of each pre-tax kind, 1.08-1.65 s,
    1.75-1.76 s and 2.83-2.98 s, each capped line replaying its own year for
    every earlier payday a count walks.

    **A refusal part-way through a walk leaves no count that stops short.**
    A walk's reach moves onto a day BEFORE the day is counted
    (:meth:`_walk_to`), so every day strictly before a walk's reach has
    been counted, and one whose count was refused -- a payday priced through
    a stub of a year the law refuses, a stub missing a tax -- has not.  A
    later ask past it counts it again, and is refused again as a fresh count
    would be, rather than reading the year without it; an ask up to it reads
    only days counted whole.

    Args:
        basis: The :class:`~app.services.payroll_basis.PayrollBasis` whose
            paychecks are counted; its ``pay_stubs`` price them.
        law: The tax law of a year (:class:`Payroll`), which prices each
            payday on its own year's set and each pay stub on its own
            payday's (**R-SAL77**).
    """

    def __init__(self, basis: PayrollBasis, law: Callable[[int], dict]) -> None:
        """Bind the count to the paychecks it counts and the law it prices them on."""
        self._basis = basis
        self._law = law
        self._walks: dict[int, _YearWalk] = {}
        # Keyed by the stub's identity, as not every stand-in for a stub
        # hashes, and each entry holds the stub itself: an id is unique only
        # among LIVE objects, and the count outlives a paycheck, so a stub the
        # profile released and whose id another took would otherwise read the
        # first one's facts.
        self._facts: dict[int, tuple[object, _StubFacts]] = {}

    def at(self, day: date) -> FicaYearToDate:
        """Return what *day*'s year had withheld before the paycheck paid *day*.

        The class docstring's rule: from the latest stub of the year on or
        before *day* that records its year to date, else from the year's
        first payday, each payday since counted at what it was charged.

        Args:
            day: The day the year to date is wanted at: a payday, or a pay
                stub's payday, which may have left the pay record (ruling
                **R-SAL53**) and is still counted to.

        Returns:
            The :class:`~app.services.tax_calculator.FicaYearToDate`:
            nothing withheld for the year's first payday when no stub
            prints a year to date before it.

        Raises:
            ValueError: A day of *day*'s year counted for the first time is
                refused (the class docstring).
        """
        walk = self._walk_of(day.year)
        start = walk.starts.get(day)
        if start is not None:
            return self._printed(start).before
        self._walk_to(walk, day)
        index = bisect_left(walk.days, day)
        return walk.after[index - 1] if index else _NOTHING_YET

    def charged(self, pay: Pay, carried: frozenset, stub) -> PayrollCharge:
        """Return the Social Security and Medicare the paycheck *pay* is charged.

        The one rule for every paycheck, the one priced and each earlier one
        the year's walk counts::

            SS       = max(0, min(round(rate x W) + e, limit - withheld before))
            Medicare = printed + rule(paycheck) - rule(stub), floored at $0.00

        ``W`` the paycheck's Social Security and Medicare wages, ``e`` the
        steady difference of :meth:`_social_security_stub`'s stub (``$0.00``
        with none), and Medicare the rule alone with no *stub*.

        Args:
            pay: The paycheck's :class:`~._stub_figures.Pay`.
            carried: :func:`~._stub_figures._carried` of its priced lines.
            stub: The pay stub that prices it (:func:`~._stub_figures._pricing_stub`), or
                ``None``.

        Returns:
            The :class:`PayrollCharge`.

        Raises:
            ValueError: The law refuses its year or a stub's year it reads, or
                a stub it reads lacks one of its four taxes.
        """
        fica_config = self._law(pay.payday.year)["fica_config"]
        wages = pay.totals.fica_wages
        steady_stub = self._social_security_stub(pay.payday, carried, stub)
        fica = calculate_fica(
            wages, fica_config, self.at(pay.payday),
            ZERO if steady_stub is None else self.stub_facts(steady_stub).ss_difference,
        )
        medicare = fica["medicare"]
        if stub is not None:
            facts = self.stub_facts(stub)
            medicare = _floored(
                facts.printed[WithholdingKindEnum.MEDICARE]
                + fica["medicare"] - facts.medicare_rule
            )
        return PayrollCharge(
            social_security=fica["ss"],
            medicare=medicare,
            adds=FicaYearToDate(
                social_security=fica["ss"],
                medicare_wages=wages + _wages_of_medicare(
                    medicare - fica["medicare"], fica_config,
                ),
            ),
        )

    def stub_facts(self, stub) -> _StubFacts:
        """Return what pricing reads off *stub*, derived on the first ask and remembered.

        Args:
            stub: One of the basis's pay stubs.

        Returns:
            The :class:`_StubFacts`.

        Raises:
            ValueError: The law refuses the stub's tax year (ruling
                **R-SAL77**: a stub is priced on its own payday's law, never
                the paycheck's), or it lacks one of its four taxes
                (:func:`~._stub_figures._printed_taxes`).
        """
        remembered = self._facts.get(id(stub))
        if remembered is not None:
            return remembered[1]
        fica_config = self._law(stub.payday.year)["fica_config"]
        totals = stub_totals(
            stub.base_pay, (*stub.line_amounts, *stub.one_offs),
            (row.amount for row in stub.withholdings),
        )
        wages = totals.pay.fica_wages
        printed = _printed_taxes(stub)
        rule = social_security_rule(wages, fica_config)
        on_stub = calculate_fica(wages, fica_config, self.at(stub.payday), ZERO)
        facts = _StubFacts(
            pay=Pay(stub.payday, totals.pay),
            printed=printed,
            limit_set=on_stub["ss"] != rule,
            ss_difference=printed[WithholdingKindEnum.SOCIAL_SECURITY] - rule,
            medicare_rule=on_stub["medicare"],
        )
        self._facts[id(stub)] = (stub, facts)
        return facts

    def _social_security_stub(self, payday: date, carried: frozenset, stub):
        """Return the stub whose steady difference prices the payday's Social Security.

        The picker's choice among the switched-on stubs the yearly limit did
        not set (ruling#5248).  It is *stub* itself unless the limit set
        that one, and the picker is asked again without each stub the limit
        set until it names one the limit did not, or none: removing a stub
        the picker did not choose never changes its choice (the latest
        same-lines stub stays the latest, and with none the latest of any
        lines stays so), so the last answer is the picker's over the stubs
        the limit did not set, and only the stubs it names are read.

        Args:
            payday: The paycheck's payday.
            carried: :func:`~._stub_figures._carried` of its priced lines.
            stub: The stub that prices its other taxes, or ``None``.

        Returns:
            The stub, or ``None`` when every candidate's Social Security was
            set by the limit, or there is no candidate.
        """
        candidates = list(self._basis.pay_stubs)
        while stub is not None and self.stub_facts(stub).limit_set:
            candidates = [candidate for candidate in candidates if candidate is not stub]
            stub = _pricing_stub(candidates, payday, carried)
        return stub

    def _walk_of(self, year: int) -> _YearWalk:
        """Return *year*'s walk, begun on the first ask with the stubs it starts again from.

        A start is one of :func:`~._stub_figures.year_to_date_stubs`: a
        switched-on stub of the year that records its year to date, of any
        lines, so the count starts from the latest one whichever stub prices
        the paycheck, and the Taxes tab measures from the stub this count
        starts from.
        """
        walk = self._walks.get(year)
        if walk is None:
            walk = self._walks[year] = _YearWalk(
                starts=year_to_date_stubs(self._basis.pay_stubs, year),
                reach=date(year, 1, 1),
            )
        return walk

    def _walk_to(self, walk: _YearWalk, day: date) -> None:
        """Walk *walk* through every payday and start of its year strictly before *day*.

        Extends the walk from where it stopped, never re-walking a day.  A
        payday is priced once (:meth:`_charged_on`) and its charge added to
        the year; a start sets the year to what its stub prints through its
        own paycheck (:meth:`_printed`), whatever was counted before it, and
        so a payday that is a start's is not priced: the employer's figure
        for it is printed.  A pay stub read while a payday is priced is dated
        on or before it, so its year to date is already walked.  The reach
        moves onto a day BEFORE it is counted, and onto *day* only once every
        day before it is counted, so a refusal leaves the reach on the day
        refused, which the next ask past it counts again (the class
        docstring).
        """
        if day <= walk.reach:
            return
        days = {
            *paydays_in_year_before(self._basis.calendar, day),
            *(start for start in walk.starts if start < day),
        }
        for each in sorted(days):
            if each < walk.reach:
                continue
            walk.reach = each
            start = walk.starts.get(each)
            if start is not None:
                after = self._printed(start).after
            else:
                adds = self._charged_on(each).adds
                total = walk.after[-1] if walk.after else _NOTHING_YET
                after = FicaYearToDate(
                    social_security=total.social_security + adds.social_security,
                    medicare_wages=total.medicare_wages + adds.medicare_wages,
                )
            walk.days.append(each)
            walk.after.append(after)
        walk.reach = day

    def _printed(self, stub) -> "_PrintedYearToDate":
        """Return the year to date *stub* prints, before its own paycheck and through it.

        Its Social Security as printed, and as Medicare wages those its
        printed Medicare stands for on its own year's law
        (:func:`~app.services.tax_calculator.medicare_wages_of_year_to_date`);
        before its paycheck, each less the stub's own figure.

        Raises:
            ValueError: The law refuses the stub's tax year, or the stub
                lacks one of its four taxes (:func:`~._stub_figures._tax_rows`).
        """
        rows = _tax_rows(stub)
        social_security = rows[WithholdingKindEnum.SOCIAL_SECURITY]
        medicare = rows[WithholdingKindEnum.MEDICARE]
        fica_config = self._law(stub.payday.year)["fica_config"]
        return _PrintedYearToDate(
            before=FicaYearToDate(
                social_security=social_security.ytd_amount - social_security.amount,
                medicare_wages=medicare_wages_of_year_to_date(
                    medicare.ytd_amount - medicare.amount, fica_config,
                ),
            ),
            after=FicaYearToDate(
                social_security=social_security.ytd_amount,
                medicare_wages=medicare_wages_of_year_to_date(medicare.ytd_amount, fica_config),
            ),
        )

    def _charged_on(self, payday: date) -> PayrollCharge:
        """Price an earlier payday's lines and return what it was charged.

        Its base pay off :meth:`~app.services.payroll_basis.PayrollBasis
        .base_pay_on`, its lines of the kinds a tax formula reads off
        :func:`~._lines.priced_lines`
        (:data:`~app.services.paycheck_line_kinds.TAXED_KINDS`), added up by
        :func:`~._breakdown.pay_totals` -- the pass and the function
        :func:`~._pricing.calculate_paycheck` prices the paycheck with
        (**ruling#5263**, step#2638) -- so the pay stub that priced it is
        picked on the lines it was priced with, its wages hold what it was
        taxed and never paid, and it is charged by :meth:`charged`, the rule
        the paycheck is.
        """
        base = self._basis.base_pay_on(payday).per_paycheck
        lines = priced_lines(_LineContext(self._basis, payday, base), TAXED_KINDS)
        carried = _carried(lines)
        return self.charged(
            Pay(payday, pay_totals(base, lines)),
            carried,
            _pricing_stub(self._basis.pay_stubs, payday, carried),
        )


def _wages_of_medicare(medicare: Decimal, fica_config) -> Decimal:
    """Return the Medicare wages a Medicare figure stands for at the base rate.

    What a paycheck's pay stub difference adds to the year's Medicare wages
    (:meth:`YearToDate.charged`): ``medicare / medicare_rate``.  ``$0.00``
    when the law prices no Medicare -- no FICA rules, or a rate of zero,
    which :class:`app.tax_law.FicaRules` admits -- because no figure then
    stands for any wages.

    Args:
        medicare: The Medicare figure, negative when the stub prints less.
        fica_config: The year's :class:`app.tax_law.FicaRules`, or ``None``.

    Returns:
        The wages, at full precision.
    """
    if fica_config is None or fica_config.medicare_rate == ZERO:
        return ZERO
    return medicare / Decimal(str(fica_config.medicare_rate))
