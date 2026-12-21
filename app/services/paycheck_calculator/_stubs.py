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

* the PAYCHECK -- its gross, its pre-tax lines, the year-to-date before its
  payday, the rhythm in force on it, and its own tax year's law;
* the STUB's paycheck -- the stub's base pay plus the earnings it records as
  taxable, less the lines it records as pre-tax, each by the kind THE STUB
  prints it under and never the line's current kind (**R-SAL58**), with the
  year-to-date and the rhythm in force on the STUB's payday and the law of
  the stub's own tax year (**R-SAL77**: a December stub prices a January
  paycheck through both years' tables, so a new year's law reaches every
  estimate).  The year-to-date is the app's own count of the year's earlier
  paychecks at what each was charged (:class:`YearToDate`), the figure the
  formulas price the paycheck side with.

The W-4 entries, filing status and state are TODAY's on both sides (ruling
**R-SAL101**): the app keeps no dated history of them yet, so a change made
after the latest stub cancels out until a stub paid under it is entered
(plan step ``S16`` dates them; finding **SAL-591**).  **The formulas charge
Social Security and Medicare on the gross less the "Pre-tax, all payroll
taxes" lines since plan step salary:S11-e** (**ruling#2639**; ledger
row **SAL-566**), on both sides: the paycheck's by the kind each LINE is
priced as, the stub's by the kind the STUB records each figure under
(R-SAL58), so a stub that records a line under the other pre-tax kind than
its paycheck line now has prices the paycheck by that difference, which
the entry door lists as a kind that differs.

**Around the limit it still errs where the app and the employer disagree,
and that is finding#1595** (owner step#2637).  The year to date is the APP's
count, so where the app and the employer disagree about whether the stub's
paycheck had reached the limit -- the employer counting wages the app never
saw -- the stub's Medicare difference, or a Social Security figure the limit
did not set in the app's count, is carried into the paychecks it prices.  The
stub's printed year-to-date column, which the employer counts by, closes it;
step#2637 reads it in a later piece.  It moves ``$0.00`` for pay that never
reaches the limit.  S11-e removed one cause, an all-payroll-taxes line
counted toward the base, and step#2637's limit on the whole charge another, a
stub's difference added past the limit (finding#2658).

**A worker Social Security does not cover is ledger row SAL-596** (owner
step#2636).  The formulas always charge 6.2%, so a stub that prints
``$0.00`` Social Security prices every later paycheck at 6.2% of its pay
above the stub's (``0.00 + formulas(paycheck) - formulas(stub)``, floored),
and every paycheck before the first stub at the full 6.2%, where the deleted
calibration priced ``$0.00``.  It moves ``$0.00`` for a worker the tax covers.

**What "the same lines" means, decided here** (applications of
**balance:R-BAL207**, the developer's standing rule that behaviour he cannot
see is decided by the best from-scratch design): a stub has the paycheck's
lines when the TAXED lines it records at a NON-ZERO amount -- its taxable
earnings and pre-tax deductions, each by the kind the stub records it under
(:data:`TAXED_KINDS`) -- are exactly the ones the engine prices at a non-zero
amount that payday, and it records no one-off of those kinds carrying money
(:func:`_has_the_lines`, through ONE filter, :func:`_taxed`, on all three).
The one-off half is ruling **R-SAL123** ("Only tax-changing one-offs",
amending R-SAL42 fork 8b and R-SAL54's reading, :func:`one_offs_change_taxes`):
a one-off of a taxed kind still makes a stub one of other lines, and one that
changes no tax -- an after-tax reimbursement, a post-tax deduction -- does not,
so it no longer sends the picker to an older stub.  Only those two kinds for
the paycheck lines too (an application of R-BAL207), because the question is whether
the stub's taxes describe this paycheck and no tax formula reads a post-tax
deduction or an after-tax earning: comparing them too would pass over a
newer stub that differs only in such a line for an older one, losing what
the newer stub's taxes reflect (the leaf's review, LOW-3; narrowed by the
coordinator under R-BAL207, 2026-10-05).  Only NON-ZERO amounts, because a
line worth ``$0.00`` moves no tax on either side, and the engine prices a
line its annual cap has used up at ``$0.00`` where no stub prints it, so
comparing the recorded keys alone would pass over a correct same-lines stub
for one of other lines at exactly the paycheck a cap runs out.

**One producer of what a stub adds up to.**  :func:`stub_totals` sums a
stub's figures by the kind each records and runs the waterfall the engine's
paycheck runs (:func:`~._breakdown.waterfall_gross`,
:func:`~._breakdown.waterfall_net`); the entry door's checks
(:func:`app.services.pay_stub_service.totals_of`) read it too, so the gross
the door checked is the gross the formulas price.  It lives here because the
door's module imports the engine and the engine may not import it back.

**What the engine prices from is one value, :class:`Payroll`** (ruling#5356):
the pay contract, the law of each tax year, and the year's count, built once
by the pricer and held for its life.

Imports :mod:`._breakdown`, :mod:`._lines` and :mod:`._withholding`.
:mod:`._pricing` composes it, and the package re-exports the names a caller
outside it reads (:class:`Payroll`, :class:`StubTotals`, :func:`stub_totals`,
:func:`one_offs_change_taxes`).
"""

from bisect import bisect_left
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import PaycheckLineKindEnum, WithholdingKindEnum
from app.services.pay_calendar import paydays_in_year_before
from app.services.paycheck_line_kinds import PRE_TAX_KINDS
from app.services.payroll_basis import PayrollBasis
from app.services.tax_calculator import (
    FicaYearToDate,
    calculate_fica,
    social_security_rule,
)
from app.utils.money import ZERO, round_money

from ._breakdown import (
    TaxLines,
    pre_fica_total,
    totals_by_kind,
    waterfall_fica_wages,
    waterfall_gross,
    waterfall_net,
    waterfall_taxable,
)
from ._lines import _LineContext, priced_gross, priced_pre_tax
from ._withholding import _income_taxes, _IncomeTaxes, _WageBasis


#: The kinds whose lines a tax formula reads -- the gross holds the taxable
#: earnings, the Social Security and Medicare wages are the gross less the
#: all-payroll-taxes deductions, and the taxable wage is the gross less both
#: pre-tax kinds -- and so the kinds "the same lines" compares (the module
#: docstring).  A post-tax deduction and an after-tax earning move no tax.
TAXED_KINDS = (PaycheckLineKindEnum.TAXABLE_EARNING, *PRE_TAX_KINDS)


@dataclass(frozen=True)
class StubTotals:
    """What a stub's figures ADD UP to -- derived, never stored.

    Attributes:
        gross: Base pay plus the taxable earnings.
        pre_tax: The pre-tax deductions, both pre-tax kinds.
        pre_fica: The "Pre-tax, all payroll taxes" deductions alone: what
            leaves the Social Security and Medicare wages (plan step
            salary:S11-e).
        taxes: The four taxes.
        post_tax: The post-tax deductions.
        after_tax: The after-tax earnings.
        net: :func:`~._breakdown.waterfall_net` of the five above, the rule a
            priced paycheck's net uses too.
    """
    gross: Decimal
    pre_tax: Decimal
    pre_fica: Decimal
    taxes: Decimal
    post_tax: Decimal
    after_tax: Decimal
    net: Decimal


def stub_totals(base_pay: Decimal, kinded: Iterable, taxes: Iterable[Decimal]) -> StubTotals:
    """Return what a stub's figures add up to, each by the kind the STUB prints it under.

    Ruling **R-SAL58**: a stub line and a one-off each carry their own kind,
    so nothing here reads a paycheck line.  The ONE producer of a stub's
    totals: the entry door checks a form's figures with it and the engine
    prices a saved stub's paycheck with it.  The figures are summed by
    :func:`~._breakdown.totals_by_kind`, the summation a priced paycheck's
    all-payroll-taxes total reads too (plan step salary:S11-e), so the two
    sides of the stub's difference total that kind by one rule.

    Args:
        base_pay: The base pay the stub prints.
        kinded: Every line figure and one-off the stub prints -- anything
            with a ``paycheck_line_kind_id`` and an ``amount``, which the
            saved rows and the entry form's values both are.
        taxes: The stub's four tax figures.

    Returns:
        The :class:`StubTotals`.
    """
    by_kind = totals_by_kind(kinded)
    gross = waterfall_gross(base_pay, by_kind[PaycheckLineKindEnum.TAXABLE_EARNING])
    total_taxes = sum(taxes, ZERO)
    pre_fica = by_kind[PaycheckLineKindEnum.PRE_FICA_DEDUCTION]
    pre_tax = sum((by_kind[kind] for kind in PRE_TAX_KINDS), ZERO)
    post_tax = by_kind[PaycheckLineKindEnum.POST_TAX_DEDUCTION]
    after_tax = by_kind[PaycheckLineKindEnum.AFTER_TAX_EARNING]
    return StubTotals(
        gross=gross, pre_tax=pre_tax, pre_fica=pre_fica, taxes=total_taxes,
        post_tax=post_tax, after_tax=after_tax,
        net=waterfall_net(gross, pre_tax, total_taxes, post_tax, after_tax),
    )


@dataclass(frozen=True)
class Pay:
    """What one paycheck pays before tax: the figures the formulas read off it.

    Attributes:
        payday: The day it is paid, which fixes its year-to-date and rhythm.
        gross: Base pay plus the taxable earnings.
        pre_tax: The pre-tax deductions' total, both pre-tax kinds.
        pre_fica: The all-payroll-taxes deductions' total (plan step
            salary:S11-e): what leaves the Social Security and Medicare wages.
    """
    payday: date
    gross: Decimal
    pre_tax: Decimal
    pre_fica: Decimal


def _taxed(rows) -> list:
    """Return the *rows* of a :data:`TAXED_KINDS` kind carrying money.

    The ONE filter "the same lines" reads (the module docstring), on every
    row it compares: a priced paycheck's lines by the kind the engine priced
    each as, and a stub's line amounts and one-offs by the kind the STUB
    records each under (**R-SAL58**); a row worth ``$0.00`` moves no tax and
    is dropped too.

    Args:
        rows: Anything with a ``paycheck_line_kind_id`` and an ``amount``.

    Returns:
        The rows kept, in order.
    """
    taxed = {ref_cache.paycheck_line_kind_id(kind) for kind in TAXED_KINDS}
    return [
        row for row in rows
        if row.paycheck_line_kind_id in taxed and row.amount != ZERO
    ]


def one_offs_change_taxes(one_offs) -> bool:
    """Whether a stub's *one_offs* make it a stub of other lines (ruling **R-SAL123**).

    "Only tax-changing one-offs": a one-off of a :data:`TAXED_KINDS` kind
    carrying money changes the stub's taxes, so the stub prices a paycheck
    only when no SWITCHED-ON stub of that paycheck's own lines is on or
    before it (a third paycheck that skips a twice-a-month line, say, has
    lines a normal one does not); an
    after-tax or post-tax one-off, or one worth ``$0.00``, does not.  The
    picker's rule (:func:`_has_the_lines`) and the stub page's sentence
    (:attr:`app.services.pay_stub_service.StubReport.one_off_changes_taxes`)
    both read it, so the page cannot say what the picker does not do.

    Args:
        one_offs: A stub's one-offs (rows or figures), each with a
            ``paycheck_line_kind_id`` and an ``amount``.

    Returns:
        ``True`` when any of them changes the stub's taxes.
    """
    return bool(_taxed(one_offs))


def _carried(lines) -> frozenset:
    """Return the taxed paycheck lines a priced paycheck or a stub carries money on.

    The ``paycheck_line_id`` of each :func:`_taxed` line: what both sides of
    "the same lines" are compared on, the paycheck's in :func:`priced_taxes`
    and a stub's in :func:`_has_the_lines`, which adds the one-off half of
    the rule.

    Args:
        lines: Priced lines or a stub's line amounts, of any kind.

    Returns:
        The line ids.
    """
    return frozenset(line.paycheck_line_id for line in _taxed(lines))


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
            profile's ``pay_stubs`` are the candidates, its law prices the
            paycheck on its own year's and a stub on the stub's (**R-SAL77**),
            and its count is the year to date.
        pay: The paycheck's :class:`Pay`.
        lines: The paycheck's priced lines, of any kind; :func:`_carried`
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
            (:func:`_printed_taxes`).
    """
    basis = payroll.basis
    configs = payroll.law(pay.payday.year)
    carried = _carried(lines)
    stub = _pricing_stub(basis.profile.pay_stubs, pay.payday, carried)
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


def _pricing_stub(stubs, payday: date, lines: frozenset):
    """Return the stub that prices the paycheck paid *payday*, or ``None``.

    Rulings **R-SAL42** (fork 1, "Latest same-lines stub") and **R-SAL54**
    ("Nearest stub, then formulas"): among the switched-on stubs (fork 8a,
    "A switch on each stub": off prices every paycheck as if it had never
    been entered) dated on or before the payday, the latest with the same
    lines, else the latest of any lines.  A profile holds one stub per
    payday, so "the latest" is never a tie.

    Args:
        stubs: The profile's stubs.
        payday: The paycheck's payday.
        lines: :func:`_carried` of the paycheck.

    Returns:
        The stub, or ``None`` when no switched-on stub is on or before it.
    """
    candidates = [
        stub for stub in stubs if stub.use_for_pricing and stub.payday <= payday
    ]
    same = [stub for stub in candidates if _has_the_lines(stub, lines)]
    return max(same or candidates, key=lambda stub: stub.payday, default=None)


def _has_the_lines(stub, lines: frozenset) -> bool:
    """Whether *stub* has the paycheck's lines: the module docstring's rule, whole.

    Its paycheck lines carrying money under a :data:`TAXED_KINDS` kind -- the
    kind the STUB records each under (R-SAL58) -- are exactly *lines*, and no
    one-off of it changes its taxes (:func:`one_offs_change_taxes`, ruling
    R-SAL123).

    Args:
        stub: A candidate stub.
        lines: :func:`_carried` of the paycheck.

    Returns:
        ``True`` when the stub is a same-lines stub for the paycheck.
    """
    return _carried(stub.line_amounts) == lines and not one_offs_change_taxes(stub.one_offs)


def _printed_taxes(stub) -> dict[WithholdingKindEnum, Decimal]:
    """Return the four taxes *stub* prints, by kind.

    By kind rather than as :class:`~._breakdown.TaxLines` since plan step
    salary:X-at-6: tax lines carry the law that priced them
    (:attr:`~._breakdown.TaxLines.rules`), and a stub's printed figures were
    priced on none of the app's.

    Returns:
        ``{kind: amount}`` over every :class:`~app.enums.WithholdingKindEnum`
        member.

    Raises:
        ValueError: The stub lacks one of the four.  The entry door refuses
            such a stub (a ``$0.00`` is a figure, a blank is not), so this is
            a writer's defect, named rather than priced as ``$0.00``.
    """
    printed = {row.withholding_kind_id: row.amount for row in stub.withholdings}
    figures = {}
    for member in WithholdingKindEnum:
        kind_id = ref_cache.withholding_kind_id(member)
        if kind_id not in printed:
            raise ValueError(
                f"the pay stub dated {stub.payday.isoformat()} records no "
                f"{member.name} figure, so it cannot price a paycheck"
            )
        figures[member] = printed[kind_id]
    return figures


def _income_taxes_of(basis, pay: Pay, configs: dict) -> _IncomeTaxes:
    """Run the income-tax formulas on one paycheck's pay, at its payday's rhythm.

    Args:
        basis: The :class:`~app.services.payroll_basis.PayrollBasis`, read
            for the W-4 inputs and the rhythm in force on the payday.
        pay: The paycheck's :class:`Pay`, the app's own or a stub's.
        configs: The law of the paycheck's tax year.

    Returns:
        The :class:`~._withholding._IncomeTaxes` the formulas price.
    """
    return _income_taxes(
        basis,
        _WageBasis(
            pay.gross,
            waterfall_taxable(pay.gross, pay.pre_tax),
            basis.base_pay_on(pay.payday).periods_per_year,
        ),
        pay.pre_tax, configs,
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
            plus the earnings it records as taxable, less the lines it
            records as pre-tax, each by the kind THE STUB prints it under
            (**R-SAL58**, :func:`stub_totals`).
        printed: Its four printed taxes, by kind (:func:`_printed_taxes`).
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


@dataclass
class _YearWalk:
    """One tax year's payroll taxes, walked forward from its first payday.

    Attributes:
        reach: Every payday of the year strictly before this day is walked.
        paydays: The paydays walked, ascending.
        before: ``before[i]`` is the year to date before ``paydays[i]``.
        total: The year to date after the last payday walked.
    """
    reach: date
    paydays: list[date] = field(default_factory=list)
    before: list[FicaYearToDate] = field(default_factory=list)
    total: FicaYearToDate = _NOTHING_YET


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

    **Each tax year is walked ONCE, forward, and remembered** (a
    :class:`_YearWalk` per year): the paydays in ascending order, never by
    recursion on the previous payday, because a legal one-day cadence holds
    365 paydays a year, past Python's recursion limit.  A paycheck reads its
    year to date by a bisect over the paydays walked.  A pay stub of an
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
    A walk's reach moves onto a payday BEFORE the payday is priced
    (:meth:`_walked_to`), so every payday strictly before a walk's reach has
    been counted, and a payday whose pricing was refused -- a stub of a year
    the law refuses, a stub missing a tax -- has not.  A later ask past it
    prices it again, and is refused again as a fresh count would be, rather
    than reading the year without it; an ask up to it reads only paydays
    counted whole.

    Args:
        basis: The :class:`~app.services.payroll_basis.PayrollBasis` whose
            paychecks are counted; its profile's ``pay_stubs`` price them.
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
        """Return what *day*'s year charged on its paydays strictly before *day*.

        Args:
            day: The day the year to date is wanted at: a payday, or a pay
                stub's payday, which may have left the pay record (ruling
                **R-SAL53**) and is still counted to.

        Returns:
            The :class:`~app.services.tax_calculator.FicaYearToDate`,
            nothing charged for the year's first payday.

        Raises:
            ValueError: A payday of *day*'s year walked for the first time
                is refused (the class docstring).
        """
        walk = self._walked_to(day)
        index = bisect_left(walk.paydays, day)
        return walk.before[index] if index < len(walk.paydays) else walk.total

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
            pay: The paycheck's :class:`Pay`.
            carried: :func:`_carried` of its priced lines.
            stub: The pay stub that prices it (:func:`_pricing_stub`), or
                ``None``.

        Returns:
            The :class:`PayrollCharge`.

        Raises:
            ValueError: The law refuses its year or a stub's year it reads, or
                a stub it reads lacks one of its four taxes.
        """
        fica_config = self._law(pay.payday.year)["fica_config"]
        wages = waterfall_fica_wages(pay.gross, pay.pre_fica)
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
                (:func:`_printed_taxes`).
        """
        remembered = self._facts.get(id(stub))
        if remembered is not None:
            return remembered[1]
        fica_config = self._law(stub.payday.year)["fica_config"]
        totals = stub_totals(
            stub.base_pay, (*stub.line_amounts, *stub.one_offs),
            (row.amount for row in stub.withholdings),
        )
        wages = waterfall_fica_wages(totals.gross, totals.pre_fica)
        printed = _printed_taxes(stub)
        rule = social_security_rule(wages, fica_config)
        on_stub = calculate_fica(wages, fica_config, self.at(stub.payday), ZERO)
        facts = _StubFacts(
            pay=Pay(stub.payday, totals.gross, totals.pre_tax, totals.pre_fica),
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
            carried: :func:`_carried` of its priced lines.
            stub: The stub that prices its other taxes, or ``None``.

        Returns:
            The stub, or ``None`` when every candidate's Social Security was
            set by the limit, or there is no candidate.
        """
        candidates = list(self._basis.profile.pay_stubs)
        while stub is not None and self.stub_facts(stub).limit_set:
            candidates = [candidate for candidate in candidates if candidate is not stub]
            stub = _pricing_stub(candidates, payday, carried)
        return stub

    def _walked_to(self, day: date) -> _YearWalk:
        """Return *day*'s year walked through every payday strictly before *day*.

        Extends the year's walk from where it stopped, never re-walking a
        payday: each payday is priced once (:meth:`_charged_on`) and its
        charge added to the year.  A pay stub read while a payday is priced
        is dated on or before it, so its year to date is already walked.
        The reach moves onto a payday BEFORE it is priced, and onto *day*
        only once every payday before it is counted, so a refusal leaves the
        reach on the payday refused, which the next ask past it prices again
        (the class docstring).
        """
        walk = self._walks.get(day.year)
        if walk is None:
            walk = self._walks[day.year] = _YearWalk(date(day.year, 1, 1))
        if day <= walk.reach:
            return walk
        for payday in paydays_in_year_before(self._basis.calendar, day):
            if payday < walk.reach:
                continue
            walk.reach = payday
            adds = self._charged_on(payday).adds
            walk.paydays.append(payday)
            walk.before.append(walk.total)
            walk.total = FicaYearToDate(
                social_security=walk.total.social_security + adds.social_security,
                medicare_wages=walk.total.medicare_wages + adds.medicare_wages,
            )
        walk.reach = day
        return walk

    def _charged_on(self, payday: date) -> PayrollCharge:
        """Price an earlier payday's lines and return what it was charged.

        Its base pay off :meth:`~app.services.payroll_basis.PayrollBasis
        .base_pay_on`, its gross off :func:`~._lines.priced_gross` and its
        pre-tax lines off :func:`~._lines.priced_pre_tax` -- the producers
        :func:`~._pricing.calculate_paycheck` prices the paycheck with -- so
        the pay stub that priced it is picked on the lines it was priced
        with, and it is charged by :meth:`charged`, the rule the paycheck is.
        """
        ctx = _LineContext(self._basis, payday, self._basis.base_pay_on(payday).per_paycheck)
        taxable, gross = priced_gross(ctx)
        pre_tax = priced_pre_tax(ctx)
        carried = _carried((*taxable, *pre_tax))
        return self.charged(
            Pay(
                payday, gross, sum((line.amount for line in pre_tax), ZERO),
                pre_fica_total(pre_tax),
            ),
            carried,
            _pricing_stub(self._basis.profile.pay_stubs, payday, carried),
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
