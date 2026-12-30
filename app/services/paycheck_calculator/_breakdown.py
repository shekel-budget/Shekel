"""
Shekel Budget App -- Paycheck engine: the VALUE a priced paycheck is.

The dataclasses :func:`~._pricing.calculate_paycheck` assembles and every
reader of a paycheck consumes -- the salary cockpit, the projection ledger,
the amount model, the payroll feeds.  Beside :class:`PayTotals`, the
arithmetic of a paycheck (below), they carry no behaviour beyond the
section totals that belong to the section owning the data (``taxes.total``,
``deductions.total_pre_tax``, ``earnings.total_taxable``,
``earnings.take_home_rate_pct``), so this leaf imports nothing of the engine
and every other leaf may import it.

**One function adds up a paycheck** (**ruling#5263**, step#2638):
:func:`pay_totals` takes base pay and lines and returns the
:class:`PayTotals` they make -- the gross, the taxed gross, each group of
deductions and earnings, the two taxed wages and the net.  The paycheck the
engine prices, a transcribed pay stub, each earlier payday the year's
payroll-tax count charges and, through :func:`pay_totals_from_taxed_gross`, the Taxes tab's year
read it, so no two of them can add a kind up differently.  What each kind
does is :data:`~app.services.paycheck_line_kinds.EFFECTS`', and each wage
and the deposit read their own column of it (task#5450).  Until then the
gross, the wages and the net were four functions each caller fed its own
totals, and both wages started from the taxed gross, so a kind the table
took out of one wage alone stayed in it.  The taxed gross and the pre-tax
deductions are the two sides of the income-tax column, and the income-tax
wage is the one less the other (task#5500), so federal withholding, state
withholding, W-2 box 1 and the liability read one spelling of it.

Split out of the one-module engine at plan step **salary:C12** (ledger row
**P64**), which is what put the package where the module had been; the
package docstring carries the engine's contract and every leaf's place in it.
"""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from operator import attrgetter

from app import ref_cache
from app.enums import PaycheckLineKindEnum
from app.services.pay_banner import PayBanner
from app.services.pay_calendar import PayCadence
from app.services.paycheck_line_kinds import (
    AFTER_TAX_KINDS,
    EFFECTS,
    GROSS_KINDS,
    POST_TAX_KINDS,
    PRE_FICA_KINDS,
    PRE_TAX_KINDS,
    KindEffect,
)
from app.services.tax_config_service import TaxLawBasis
from app.utils.money import ZERO, round_money


@dataclass
class PricedLine:
    """One payroll line PRICED for one paycheck: a name and what it is worth.

    ``DeductionLine`` until plan step **salary:R18-b** (ruling **R-SAL38**),
    which prices the earning kinds through the same pass; a line of any kind
    is this value once priced, and which side it is on is its kind's.
    ``target_account_id`` is the
    account a DEDUCTION funds (the contribution feed reads it) and ``None``
    for every earning.

    ``paycheck_line_id`` is WHICH ``salary.paycheck_lines`` row was priced,
    since plan step **salary:S11-b**: the pay stub entry door sets each stub
    amount beside the line the app prices that payday and joins the two on
    this key, never on the display name.  The engine copies the priced line's
    ``id``; it is ``None`` only for a line that carries none -- the engine
    suite's duck-typed line fakes and the display fakes tests build by hand.

    ``paycheck_line_kind_id`` is the kind the line was priced AS, since plan
    step **salary:S11-c-2c**: the engine's stub picker keeps the taxed kinds'
    lines by it, on the paycheck's side and the stub's alike, so the set of
    kinds a tax formula reads is written once
    (:data:`~app.services.paycheck_line_kinds.TAXED_KINDS`).
    **REQUIRED and keyword-only since plan step salary:S11-e** (ledger row
    **SAL-597**): it defaulted to ``None``, and ``_stub_figures._taxed`` keeps a line
    only by its kind, so a constructor that forgot it had the line dropped
    from the taxed set with no error and the stub picker comparing the wrong
    lines.  Required, no constructor can forget it; keyword-only, none can
    slip an id into it by position (the :attr:`PeriodInfo.cadence` shape).

    ``over_cap`` is what the line's own yearly cap kept off this paycheck, so
    ``amount + over_cap`` is the line before that cap (task#4916,
    ruling#4915).  ``$0.00`` for a line with no cap, or one its cap has not
    reached.
    """
    name: str
    amount: Decimal
    target_account_id: int = None
    paycheck_line_id: int | None = None
    over_cap: Decimal = field(default=ZERO, kw_only=True)
    paycheck_line_kind_id: int = field(kw_only=True)


def totals_by_kind(rows: Iterable) -> dict[PaycheckLineKindEnum, Decimal]:
    """Return what *rows* add up to, kind by kind: every kind keyed, ``ZERO`` where none.

    **The one summation of a kind's amounts** (plan step salary:S11-e): every
    total here reads it, so a priced paycheck and a pay stub total each kind by
    the same rule.  Each row counts under the kind it carries: the kind a
    priced line was priced as, and the kind a stub prints a figure under
    (ruling **R-SAL58**).

    Args:
        rows: Anything with a ``paycheck_line_kind_id`` and an ``amount``:
            priced lines, a saved stub's line amounts and one-offs, or the
            entry form's figures.  Walked once.

    Returns:
        ``{kind: total}`` over every :class:`~app.enums.PaycheckLineKindEnum`
        member.

    Raises:
        KeyError: A row names a kind the ref cache does not hold.  The stub
            door refuses such an id before it totals a form
            (:func:`app.services.pay_stub_service.totals_of`'s caller), a
            saved row's foreign key cannot hold one, and the engine prices
            each line under a kind it read from the cache.
    """
    totals = {member: ZERO for member in PaycheckLineKindEnum}
    for row in rows:
        totals[ref_cache.paycheck_line_kind_member(row.paycheck_line_kind_id)] += row.amount
    return totals


def _summed(
    by_kind: Mapping[PaycheckLineKindEnum, Decimal], kinds: Iterable[PaycheckLineKindEnum],
) -> Decimal:
    """Return the sum of the *kinds*' entries of a :func:`totals_by_kind` answer."""
    return sum((by_kind[kind] for kind in kinds), ZERO)


#: The three columns of :data:`~app.services.paycheck_line_kinds.EFFECTS`,
#: each reading a kind's entry for one figure: ``1``, ``-1`` or ``0``.
_FICA_WAGES = attrgetter("fica_wages")
_INCOME_TAX_WAGE = attrgetter("income_tax_wage")
_DEPOSIT = attrgetter("deposit")

#: The two sides of a column (:func:`_one_side`): the kinds whose entry
#: ADDS to its figure, and the kinds whose entry TAKES from it.
_ADDS = 1
_TAKES = -1


def _one_side(
    by_kind: Mapping[PaycheckLineKindEnum, Decimal],
    column: Callable[[KindEffect], int], side: int,
) -> Decimal:
    """Return what the kinds on one *side* of one *column* of the table move its figure by.

    **The one read of a column** (task#5450, task#5500, step#2638): every
    figure a column makes is read through it, each kind's entry read off
    :data:`~app.services.paycheck_line_kinds.EFFECTS` as it runs, so a kind
    counts in a figure exactly as the table says it does and in no other.
    The income-tax column's two sides are the taxed gross's earnings and
    the pre-tax deductions (:attr:`PayTotals.taxed_gross`,
    :attr:`PayTotals.pre_tax`), and the income-tax wage is the one less the
    other.  Until task#5500 those two summed sets of kinds taken off the
    table when it loaded, while the wage read the column itself: two
    spellings of one wage, which federal withholding and the liability read
    on one side and state withholding and W-2 box 1 on the other.

    Args:
        by_kind: :func:`totals_by_kind` of the lines, every kind keyed.
        column: Which column: a kind's entry for the figure.
        side: :data:`_ADDS` for the kinds whose entry is positive,
            :data:`_TAKES` for those whose entry is negative.

    Returns:
        ``sum(total x entry x side)`` over the kinds on that side: what they
        add, or what they take as a positive amount.  A kind whose entry is
        ``0`` is on neither side.
    """
    return sum(
        (
            total * column(EFFECTS[kind]) * side
            for kind, total in by_kind.items()
            if column(EFFECTS[kind]) * side > 0
        ),
        ZERO,
    )


def _through_column(
    base_pay: Decimal, by_kind: Mapping[PaycheckLineKindEnum, Decimal],
    column: Callable[[KindEffect], int],
) -> Decimal:
    """Return base pay plus what one *column* of the table adds, less what it takes.

    The Social Security and Medicare wages and the deposit are each this
    over their own column (task#5450, step#2638).  Until then both wages
    started from the taxed gross, the kinds the INCOME-TAX column adds, and
    took out the kinds of their own column, so a kind the table kept out of
    the Social Security and Medicare wages alone was charged both taxes all
    the same.  Not floored or rounded: each figure does that as its own rule
    says.

    Args:
        base_pay: The base pay, in every figure.
        by_kind: :func:`totals_by_kind` of the lines, every kind keyed.
        column: Which column: a kind's entry for the figure.

    Returns:
        ``base_pay + sum(total x entry)`` over every kind, both sides read
        through :func:`_one_side`.
    """
    return (
        base_pay
        + _one_side(by_kind, column, _ADDS)
        - _one_side(by_kind, column, _TAKES)
    )


@dataclass(frozen=True)
class PayTotals:
    """What a paycheck's base pay and lines ADD UP to (:func:`pay_totals`).

    The one arithmetic of a paycheck (**ruling#5263**).  Every figure is
    worked out from the base pay and the totals by kind, each kind counted
    where :data:`~app.services.paycheck_line_kinds.EFFECTS` puts it, so a
    figure cannot be handed in beside lines that do not make it.  The two
    wages, the net, the taxed gross and the pre-tax deductions read each
    kind's entry in a column of the table as they run (:func:`_one_side`,
    task#5450, task#5500): the income-tax wage is the taxed gross less the
    pre-tax deductions, the two sides of its column, so federal withholding,
    which reads the two, and state withholding, which reads the wage, read
    one spelling.  The gross, the all-payroll-taxes and post-tax deductions
    and the after-tax earnings are the totals of a set of kinds read off the
    table, which no tax reads.

    Attributes:
        base_pay: What the salary pays for the paycheck, or the base pay a
            stub prints; for a span known by its taxed gross, what that
            holds beside the lines' taxed-gross earnings
            (:func:`pay_totals_from_taxed_gross`).
        by_kind: :func:`totals_by_kind` of the lines.
    """
    base_pay: Decimal
    by_kind: Mapping[PaycheckLineKindEnum, Decimal]

    @property
    def gross(self) -> Decimal:
        """Return the gross: base pay plus the taxable earnings, the money paid (ruling#5262)."""
        return self.base_pay + _summed(self.by_kind, GROSS_KINDS)

    @property
    def taxed_gross(self) -> Decimal:
        """Return the TAXED gross: base pay plus every earning the income-tax column adds.

        Base pay plus what the table's ``income_tax_wage`` column adds
        (:func:`_one_side`, task#5500): the taxable earnings and the "Taxed,
        not paid to you" lines (step#2638, **ruling#5261**), such as the
        imputed cost of group-term life insurance; so the gross plus what is
        taxed and never paid.  The Gross Pay a stub prints and the wages a
        W-2 starts from.  Federal withholding annualises it and takes
        :attr:`pre_tax` off it, as the withholding worksheet takes gross pay
        and the pre-tax deductions, and the income-tax wage is it less
        :attr:`pre_tax` (:attr:`taxable_wages`).  The Social Security and
        Medicare wages do not start from it (task#5450): they read their own
        column.  It never reaches the deposit (**ruling#5262**).
        """
        return self.base_pay + _one_side(self.by_kind, _INCOME_TAX_WAGE, _ADDS)

    @property
    def not_paid(self) -> Decimal:
        """Return what is taxed and never paid: the :attr:`taxed_gross` less the :attr:`gross`.

        The "Taxed, not paid to you" lines' total (step#2638): what a stub
        counts in its Gross Pay and never in its Net Pay, and what the salary
        pages show beside the gross, which stays the money paid
        (**ruling#5262**).  The one spelling of it: the pay stub door's
        printed-gross check words its slips with it, and a priced paycheck's
        :attr:`Earnings.total_not_paid` reads it.  It was the stub door's own
        until the salary pages needed it too.  Never below ``$0.00``: no
        line's amount is.
        """
        return self.taxed_gross - self.gross

    @property
    def pre_tax(self) -> Decimal:
        """Return the pre-tax deductions: what the income-tax column takes, both pre-tax kinds.

        What the table's ``income_tax_wage`` column takes (:func:`_one_side`,
        task#5500), as a positive amount: the "Pre-tax, all payroll taxes"
        and the "Pre-tax, income tax only" lines.  What federal withholding
        takes off the :attr:`taxed_gross`, as the withholding worksheet's
        pre-tax deductions, and what the liability takes off the year's
        wages; the income-tax wage is the taxed gross less it
        (:attr:`taxable_wages`).
        """
        return _one_side(self.by_kind, _INCOME_TAX_WAGE, _TAKES)

    @property
    def pre_fica(self) -> Decimal:
        """Return the all-payroll-taxes deductions alone, a part of :attr:`pre_tax`.

        The kinds the Social Security and Medicare column takes (plan step
        salary:S11-e).  A figure of the lines; :attr:`fica_wages` reads the
        column itself.
        """
        return _summed(self.by_kind, PRE_FICA_KINDS)

    @property
    def post_tax(self) -> Decimal:
        """Return the post-tax deductions: a figure of the lines; :meth:`net` reads the column."""
        return _summed(self.by_kind, POST_TAX_KINDS)

    @property
    def after_tax(self) -> Decimal:
        """Return the after-tax earnings."""
        return _summed(self.by_kind, AFTER_TAX_KINDS)

    @property
    def fica_wages(self) -> Decimal:
        """Return the Social Security and Medicare wages, floored at ``$0.00``.

        Base pay plus each kind's total times its entry in the table's
        ``fica_wages`` column (:func:`_through_column`, task#5450): the
        taxable earnings and the "Taxed, not paid to you" lines join it, a
        "Pre-tax, all payroll taxes" deduction (a Section 125 premium, a
        flexible spending account) leaves it, and a "Pre-tax, income tax
        only" one does not (plan step **salary:S11-e**, **ruling#2639**,
        ledger row **SAL-566**).  What the two payroll taxes are charged on
        and the year's Medicare wages count (:class:`~._stubs.YearToDate`,
        step#2637).  The floor keeps Medicare from
        going below ``$0.00`` and raising the net when the deductions exceed
        the pay.
        """
        return max(_through_column(self.base_pay, self.by_kind, _FICA_WAGES), ZERO)

    @property
    def taxable_wages(self) -> Decimal:
        """Return the income-tax wage: the taxed gross less the pre-tax deductions, never below 0.

        :attr:`taxed_gross` less :attr:`pre_tax`, the two sides of the
        table's ``income_tax_wage`` column (task#5450, task#5500): the
        taxable earnings and the "Taxed, not paid to you" lines join it, and
        both pre-tax kinds leave it.  State withholding is charged on it,
        and W-2 boxes 1 and 16 are the year's.  Federal withholding reads the
        same two figures and floors them only after the W-4's own amounts,
        as the withholding worksheet does, so the two income taxes cannot
        read two wages.
        """
        return max(self.taxed_gross - self.pre_tax, ZERO)

    def net(self, taxes: Decimal) -> Decimal:
        """Return the deposit once *taxes* are withheld, rounded to the cent.

        Base pay plus each kind's total times its entry in the table's
        ``deposit`` column (:func:`_through_column`, task#5450), less the
        withholding: the taxable and after-tax earnings join it, and every
        deduction leaves it.  The rule both things that have a net read, the
        paycheck the engine prices and the real pay stub whose printed net
        the entry door checks (plan step **salary:S11-b**).  An amount taxed
        and never paid has no entry there, so it moves the deposit only
        through the tax it raises (step#2638, **ruling#5262**).

        Args:
            taxes: The withholding's total.
        """
        return round_money(_through_column(self.base_pay, self.by_kind, _DEPOSIT) - taxes)


def pay_totals(base_pay: Decimal, lines: Iterable) -> PayTotals:
    """Add up a paycheck: the one function that does (**ruling#5263**).

    Three callers: the paycheck the engine prices
    (:func:`~._pricing.calculate_paycheck`), a pay stub
    (:func:`~._stub_figures.stub_totals`, and the side of a stub-priced
    paycheck's difference the stub supplies), and each earlier payday the
    year's payroll-tax count charges (:class:`~._stubs.YearToDate`,
    step#2637), which prices only the lines of
    :data:`~app.services.paycheck_line_kinds.TAXED_KINDS`, the kinds a tax
    formula reads and the stub picker compares.  The fourth, the
    Taxes tab's year, knows its taxed gross and not its base pay, and comes
    through :func:`pay_totals_from_taxed_gross`.

    Args:
        base_pay: The base pay.
        lines: The lines, as :func:`totals_by_kind` takes them; a kind left
            out counts ``$0.00``.

    Returns:
        The :class:`PayTotals`.
    """
    return PayTotals(base_pay, totals_by_kind(lines))


def pay_totals_from_taxed_gross(taxed_gross: Decimal, lines: Iterable) -> PayTotals:
    """Add up pay known by its TAXED gross rather than its base pay: the Taxes tab's year.

    The fourth caller of the one arithmetic (**ruling#5263**, task#5450).
    The year's wages are the Gross Pay a stub prints year-to-date plus the
    modeled paychecks' :attr:`PayTotals.taxed_gross`
    (:attr:`app.services.tax_withholding_service.WithholdingComponents.wages`),
    so its base pay is known only as what that taxed gross holds once the
    lines' own taxed-gross earnings are taken back out: what
    :attr:`PayTotals.taxed_gross` adds to a base pay of ``$0.00``, so the
    inverse reads the one spelling of the taxed gross (task#5500).  Each
    W-2 wage is then read off its column by :class:`PayTotals`, as each
    paycheck's is: a kind counts in the year's Social Security and Medicare
    wages and in its income-tax wage exactly as the table says.  Until then
    the Taxes tab started both from the taxed gross and took out the
    deductions of each column, the composition the paycheck's wages dropped
    in the same task.

    The Taxes tab asks it of each part of the year by itself (step#7663):
    the part a pay stub measures, of the Gross Pay and the pre-tax deductions
    its year-to-date column prints, and the paychecks modeled after it, of
    their own taxed gross and lines; :func:`added_pay` puts the two together.
    A stub states no year to date for a line of any other kind, so the
    measured part holds none.  An earning the income-tax column adds is in
    its Gross Pay all the same, and cancels to the cent where the lines are
    held, taken out of the base and put back by the column.

    Args:
        taxed_gross: The span's taxed gross: base pay plus every earning the
            table's income-tax column adds.
        lines: The span's lines, as :func:`totals_by_kind` takes them.

    Returns:
        The :class:`PayTotals` whose :attr:`~PayTotals.taxed_gross` is
        *taxed_gross*.
    """
    by_kind = totals_by_kind(lines)
    return PayTotals(taxed_gross - PayTotals(ZERO, by_kind).taxed_gross, by_kind)


def added_pay(parts: Iterable[PayTotals]) -> PayTotals:
    """Add up the pay of several spans, or several jobs: base pay to base pay, kind to kind.

    What one :func:`pay_totals` over every part's lines would give (step#7663),
    so the sum's every figure is worked out by the one arithmetic: its taxed
    gross and pre-tax deductions are the parts' added, and its two wages are
    floored at ``$0.00`` once, over the whole, never part by part.

    Args:
        parts: The parts' :class:`PayTotals`; none at all make ``$0.00`` pay.

    Returns:
        Their :class:`PayTotals`.
    """
    parts = tuple(parts)
    return PayTotals(
        sum((part.base_pay for part in parts), ZERO),
        {
            kind: sum((part.by_kind[kind] for part in parts), ZERO)
            for kind in PaycheckLineKindEnum
        },
    )


def _lines_of(lines: Iterable, kinds: Iterable[PaycheckLineKindEnum]) -> list:
    """Return the *lines* of *kinds*, in the order they are held."""
    ids = {ref_cache.paycheck_line_kind_id(kind) for kind in kinds}
    return [line for line in lines if line.paycheck_line_kind_id in ids]


@dataclass
class TaxLines:
    """The four withholding lines computed for a single paycheck, and what priced them.

    ``stub_payday`` is the payday of the pay stub the four lines were priced
    from, or ``None`` when no switched-on stub is dated on or before the
    paycheck and the tax formulas alone priced them (plan step
    **salary:S11-c-2c**, ruling **R-SAL100**, "Name the pricing stub";
    :mod:`._stubs`).  A payday names one stub of a profile, which holds at most
    one per payday (``uq_pay_stubs_profile_payday``); the date rather than the
    row keeps the breakdown a plain value.  It rides on the TAX lines because
    it is their basis and only theirs: the deductions and the earnings are the
    paycheck lines' own on either path.

    ``rules`` is which year's tax rules priced the four lines, since plan step
    **salary:X-at-6** (ruling **R-SAL75**: "whatever prices a figure hands
    back which year's rules ... it used; the paycheck ... carr[ies] that";
    finding **N-235**): the
    :class:`~app.services.tax_config_service.TaxLawBasis` of the law they
    were priced on, which the resolver hands back with that law
    (:func:`~app.services.tax_config_service.configs_by_year`).  On a
    paycheck it is the basis of the set the paycheck was priced on, on either
    path: a stub's taxes move by what the formulas price on that set.  That
    is the paycheck's OWN tax year's because the engine asks the law for the
    paycheck's own year (:class:`~._stubs.Payroll`, ruling#5356) and the one
    production law, ``income_service.ProfilePaychecks.law``, resolves each
    year as itself; a test's law (``tests/_tax_configs.payroll_on``) answers
    whatever set the test hands for a year, so a set of another year's rules
    still prices and labels a paycheck there, and step#3476 deletes that, so
    nothing but the caller's discipline holds this.  The stub's
    side is priced on the stub's own year's law (ruling **R-SAL77**), whose
    basis no paycheck carries yet (step#3423).  **REQUIRED and
    keyword-only** (the :attr:`PricedLine.paycheck_line_kind_id` shape): a
    default would let a constructor forget it, and a paycheck priced on
    another year's rules would render as a plain figure again, the defect
    N-235 names.  So nothing builds figures priced on no law as this value:
    a pay stub's printed taxes are read by kind (``_stub_figures._printed_taxes``).
    """
    federal: Decimal = ZERO
    state: Decimal = ZERO
    social_security: Decimal = ZERO
    medicare: Decimal = ZERO
    stub_payday: date | None = None
    rules: TaxLawBasis = field(kw_only=True)

    @property
    def total(self) -> Decimal:
        """Return the sum of the four withholding lines."""
        return self.federal + self.state + self.social_security + self.medicare


@dataclass(frozen=True)
class DeductionBreakdown:
    """The deductions among a paycheck's lines, and what they come to: a VIEW, holding no copy.

    ``pre_tax`` lists BOTH pre-tax kinds, in waterfall order -- the
    all-payroll-taxes lines, then the income-tax-only ones -- each line
    carrying the kind it was priced as (plan step **salary:S11-e**,
    **ruling#2639**).  One list rather than two because every reader of it
    wants both: the income-tax base subtracts both (:attr:`total_pre_tax`)
    and the contribution feed reads the account either funds.  The one figure
    that tells them apart is :attr:`total_pre_fica`.

    It held the two lists itself until step#2638 (**ruling#5263**), beside
    the earnings' two on :class:`Earnings`, and a function joined the four.

    Attributes:
        lines: Every line the paycheck priced (:attr:`Earnings.lines`).
    """
    lines: tuple[PricedLine, ...] = ()

    @property
    def pre_tax(self) -> list[PricedLine]:
        """Return the pre-tax deduction lines, both pre-tax kinds."""
        return _lines_of(self.lines, PRE_TAX_KINDS)

    @property
    def post_tax(self) -> list[PricedLine]:
        """Return the post-tax deduction lines."""
        return _lines_of(self.lines, POST_TAX_KINDS)

    @property
    def total_pre_tax(self) -> Decimal:
        """Return the pre-tax deductions, both pre-tax kinds: the lines' :attr:`PayTotals.pre_tax`.

        The one spelling of them (task#5500), what the table's income-tax
        column takes, which reads no base pay; so the cockpit's footer, the
        gross plus what is taxed and not paid less this, is the taxable wage
        it prints.  It summed
        :data:`~app.services.paycheck_line_kinds.PRE_TAX_KINDS` until then, a
        set taken off the table when it loaded; that set now only groups the
        lines (:attr:`pre_tax`).
        """
        return PayTotals(ZERO, totals_by_kind(self.lines)).pre_tax

    @property
    def total_pre_fica(self) -> Decimal:
        """Return the all-payroll-taxes lines' sum, which leaves the payroll taxes' wages too."""
        return _summed(totals_by_kind(self.lines), PRE_FICA_KINDS)

    @property
    def total_post_tax(self) -> Decimal:
        """Return the sum of the post-tax deduction amounts."""
        return _summed(totals_by_kind(self.lines), POST_TAX_KINDS)


@dataclass
class Earnings:
    """A single paycheck's pay: base pay, its lines, and the figures they make.

    **Base pay plus a list of lines, since plan step salary:R18-b** (ruling
    **R-SAL38**; ledger row **D59**).  Until then this was four scalars and
    ``gross_biweekly`` WAS the salary rate, so nothing could add a dollar to
    a paycheck that was not an annual-salary raise; an employer allowance
    with a cadence had to be a separate income template, and one payroll
    deposit met two or three app rows.

    Attributes:
        annual_salary: The yearly figure on the payday: the paycheck's pay
            RATE, the pay in force on the last day it pays for, times the
            paychecks a year of the rhythm in force on it
            (:attr:`~app.services.pay_rate.BasePay.annual`; ruling
            **R-SAL59**, plan step salary:X-av-3a -- the post-raise annual
            salary the rate was divided from until then).  It was
            :attr:`base_biweekly` times the count until task#3100, when
            a paycheck a raise starts inside began paying part of it.
        base_biweekly: What the SALARY pays for one paycheck -- each weekday
            of its pay period at the pay in force that day
            (:meth:`~app.services.payroll_basis.PayrollBasis.base_pay_on`,
            **ruling#3089**), and the base every PERCENTAGE line is a
            percentage of
            (R-SAL38: never of gross, so a percentage earning is not circular
            and no existing line moves when an earning joins).
        gross_biweekly: ``base_biweekly`` plus the TAXABLE earning lines:
            the money the paycheck pays before anything leaves it
            (**ruling#5262**), which take-home and debt-to-income read.  The
            TAXED gross is this plus the "Taxed, not paid to you" lines
            (:attr:`taxed_gross`, step#2638): the gross a stub prints when it
            holds one and the wages the Taxes tab sums.
        taxable_income: The income-tax wage,
            :attr:`PayTotals.taxable_wages`: the table's income-tax column
            over base pay and the lines, floored at zero.
        net_pay: The deposit, :meth:`PayTotals.net`: the table's deposit
            column over base pay and the lines, less the withholding.
        lines: EVERY line priced for this paycheck, of any kind, in waterfall
            order and the profile's order within a kind: the one list there
            is (**ruling#5263**, step#2638), so no line can be priced and
            missing from what the cockpit, the stub picker and the pay stub
            report read.  :attr:`taxable`, :attr:`after_tax` and
            :attr:`PaycheckBreakdown.deductions` are views of it.
    """
    annual_salary: Decimal
    base_biweekly: Decimal
    gross_biweekly: Decimal
    taxable_income: Decimal = ZERO
    net_pay: Decimal = ZERO
    lines: tuple[PricedLine, ...] = ()

    @property
    def taxable(self) -> list[PricedLine]:
        """Return the taxable earning lines, in the profile's line order."""
        return _lines_of(self.lines, GROSS_KINDS)

    @property
    def after_tax(self) -> list[PricedLine]:
        """Return the after-tax earning lines, in the profile's line order."""
        return _lines_of(self.lines, AFTER_TAX_KINDS)

    @property
    def total_taxable(self) -> Decimal:
        """Return the sum of the taxable earning lines (``gross - base``)."""
        return _summed(totals_by_kind(self.lines), GROSS_KINDS)

    @property
    def total_after_tax(self) -> Decimal:
        """Return the sum of the after-tax earning lines."""
        return _summed(totals_by_kind(self.lines), AFTER_TAX_KINDS)

    @property
    def taxed_gross(self) -> Decimal:
        """Return the TAXED gross: the gross plus what is taxed and never paid.

        :attr:`PayTotals.taxed_gross` of its base pay and lines, through the
        one totals function, so it is the figure federal withholding
        annualised.  The paycheck's wages as a W-2 starts from them: the
        Taxes tab sums it over the year's modeled paychecks (step#2638,
        task#5279), where the gross alone would leave out the "Taxed, not
        paid to you" lines.
        """
        return pay_totals(self.base_biweekly, self.lines).taxed_gross

    @property
    def total_not_paid(self) -> Decimal:
        """Return the "Taxed, not paid to you" lines' sum: this paycheck's not-paid total.

        :attr:`PayTotals.not_paid` of its base pay and lines, through the one
        totals function, so it is the taxed gross the engine charged the
        taxes on less the gross it paid.  What the salary pages show beside
        :attr:`gross_biweekly`, which never holds it (step#2638,
        **ruling#5262**: "Gross stays $3,631.70, with '+ $4.14 taxed, not
        paid' beside it").
        """
        return pay_totals(self.base_biweekly, self.lines).not_paid

    @property
    def take_home_rate_pct(self) -> Decimal | None:
        """Return ``net / gross`` expressed as a percent (MED-04 / E-16).

        Pre-computed here so the salary breakdown template renders the
        take-home rate without Jinja-side division.  Returns ``None``
        when ``gross_biweekly`` is non-positive so the template can
        render a placeholder ``--`` without dividing by zero.

        **One paycheck's ratio, and no other's**: a third paycheck of a month
        skips the lines taken twice a month, so its rate is higher than a
        regular one's.  The retirement income target scaled another year's pay
        by it until step#1090, and moved with whichever paycheck was current.
        Unrounded; the template rounds at its own edge.
        """
        if self.gross_biweekly <= ZERO:
            return None
        return (self.net_pay / self.gross_biweekly) * Decimal("100")


@dataclass
class PeriodInfo:
    """Pay-period identity and per-paycheck event flags.

    Attributes:
        payday: The day this paycheck arrives, the period's ``start_date``.
            **The TOTAL identity, added at plan step salary:S3-d**: every
            paycheck has a payday where only a MATERIALISED one has an id.  It
            retired ``projection_inputs``' ``payday_by_period_id`` table,
            which existed only to recover this fact from the id.
        period_id: ``budget.pay_periods.id``, or ``None`` for a paycheck on a
            PROJECTED payday -- one the owner's cadence reaches past their
            saved schedule.  **Typed ``int`` and documented "never ``None``
            structurally" until plan step salary:S3-d**, which held only while
            nothing priced a payday past the horizon; the pricer does, so the
            nullable :class:`~app.services.pay_calendar.DerivedPeriod` has
            always carried reaches here, for its reason -- a projected payday
            is not a row a foreign key can name.  REQUIRED with no default, so
            widening the type did not also make it forgettable.
        is_third_paycheck: Whether this is the third paycheck starting in its
            calendar month, which is what a 24-per-year deduction skips.
        banner: The banner of this paycheck, as
            :meth:`~app.services.payroll_basis.PayrollBasis.banner_on`
            composes it: the change a pay entry recorded from its payday
            makes and the forecast raises it is the first to pay, each with
            its direction (ruling **R-SAL84**, task#3168).  A display
            string until that task, which every surface read its direction
            back off.
        cadence: The rhythm this paycheck was PRICED at -- the era in force
            on :attr:`payday` (:func:`~app.services.pay_calendar.cadence_on`),
            whose count multiplies :attr:`Earnings.base_biweekly` into
            :attr:`Earnings.annual_salary` and annualised the withholding.
            **The one count any reader turns this paycheck into a monthly or
            yearly figure with** (ruling **R-SAL70**, plan step
            salary:X-av-2): each paycheck of the retirement target's last
            working year (step#1090; the current paycheck, standing in for
            that year, until then), and debt-to-income and a goal stated in
            months of income until step#3129 gave them a year's average pay
            (:class:`~app.services.paycheck_calculator.PayLevel`, which holds
            its own).  Those readers multiplied by the LATEST era's count,
            which was right only while the engine divided by the same wrong
            one; with the division per payday they would have read a
            monthly-era paycheck of ``$5,000.00`` as ``$10,833.33`` a month
            under a later biweekly era (made-up figures).  A fact of the
            PAYDAY, so it sits here beside it rather than among the figures it
            converts.  REQUIRED and keyword-only, so no constructor can forget
            it and none can slip a figure into it by position.
    """
    payday: date
    period_id: "int | None"
    is_third_paycheck: bool = False
    banner: PayBanner = field(default_factory=PayBanner)
    cadence: PayCadence = field(kw_only=True)


@dataclass
class PaycheckBreakdown:
    """Complete paycheck breakdown for a single pay period.

    The breakdown is organised into cohesive sections rather than a flat
    field list: :class:`PeriodInfo` (``period``), :class:`Earnings`
    (``earnings``) and :class:`TaxLines` (``taxes``), with
    :class:`DeductionBreakdown` (``deductions``) a view of the earnings'
    lines.  Section totals live on the section that owns the data
    (``taxes.total``, ``deductions.total_pre_tax``,
    ``earnings.take_home_rate_pct``).

    ``taxes`` is REQUIRED since plan step salary:X-at-6, when
    :attr:`TaxLines.rules` became so: no default could build tax lines
    without the law they were priced on.
    """
    period: PeriodInfo
    earnings: Earnings
    taxes: TaxLines

    @property
    def deductions(self) -> DeductionBreakdown:
        """Return the deductions among the paycheck's lines, and what they come to."""
        return DeductionBreakdown(self.earnings.lines)

    @property
    def priced_lines(self) -> tuple[PricedLine, ...]:
        """Return every line this paycheck priced, of any kind (:attr:`Earnings.lines`)."""
        return self.earnings.lines
