"""
Shekel Budget App -- Paycheck engine: a pay stub's figures, and the stub that prices a paycheck.

What the engine reads off a transcribed pay stub (plan step
**salary:S11-c-2c**): which switched-on stub prices a paycheck
(:func:`_pricing_stub`), what a stub's figures add up to
(:func:`stub_totals`) and the four taxes it prints
(:func:`_printed_taxes`).  :mod:`._stubs` prices a paycheck's four taxes
and counts the year's Social Security and Medicare through them; the
stub reading moved here out of it at step#2637, a pure move, before that
step's year-to-date count took it past the 1,000-line ceiling.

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

**Which stubs the year's count starts from, and what each prints for the
year to date,** are here too (:func:`year_to_date_stubs`,
:func:`printed_year_to_date`, step#2637): the engine's count and the Taxes
tab's measured side read the same answer.

Imports :mod:`._breakdown`.  :mod:`._stubs` and :mod:`._pricing` read
it, and the package re-exports the names a caller outside it reads
(:class:`StubTotals`, :func:`stub_totals`, :func:`one_offs_change_taxes`,
:func:`records_year_to_date`, :func:`year_to_date_stubs`,
:func:`printed_year_to_date`).
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import PaycheckLineKindEnum, WithholdingKindEnum
from app.services.paycheck_line_kinds import PRE_TAX_KINDS
from app.utils.money import ZERO

from ._breakdown import totals_by_kind, waterfall_gross, waterfall_net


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


def records_year_to_date(ytd_gross: Decimal | None, tax_ytds: Iterable[Decimal | None]) -> bool:
    """Whether a stub records its year-to-date column: the gross's and every tax's (step#2637).

    The entry door writes all five or refuses (ruling#5249), so a stub
    without them is one saved before the column existed; a mix is reachable
    only past the door and counts as none.  The year's count
    (:class:`~._stubs.YearToDate`) starts from a stub only when this holds,
    and the stub page's sentence saying the app counts the year from its own
    paychecks (:attr:`app.services.pay_stub_service.StubReport
    .year_to_date_entered`) reads it too, so the page cannot say what the
    count does not do.

    Args:
        ytd_gross: The stub's year-to-date gross, or ``None``.
        tax_ytds: Each of its taxes' year to date, ``None`` where it has none.

    Returns:
        ``True`` when none of them is ``None``.
    """
    return ytd_gross is not None and all(ytd is not None for ytd in tax_ytds)


def year_to_date_stubs(stubs, year: int) -> dict:
    """Return the stubs *year*'s count starts again from, by payday (step#2637, ruling#5247).

    A switched-on stub (its "Use for pricing" switch, fork 8a of **R-SAL42**)
    dated in *year* that records its year-to-date column
    (:func:`records_year_to_date`), of any lines.  The ONE answer two readers
    share, so neither can start from a stub the other passes over: the
    engine's count of the year's Social Security and Medicare starts again
    at each (:class:`~._stubs.YearToDate`), and the Taxes tab's measured side
    is the latest one's year to date
    (:func:`app.services.tax_withholding_service.compute_withholding_to_date`),
    so the paychecks the tab models after that stub are counted from the
    figures it shows as measured.

    Args:
        stubs: A profile's pay stubs.
        year: The tax year.

    Returns:
        ``{payday: stub}``, empty when no stub of *year* qualifies.  A
        profile holds one stub per payday, so no payday is a tie.
    """
    return {
        stub.payday: stub for stub in stubs
        if stub.use_for_pricing and stub.payday.year == year
        and records_year_to_date(stub.ytd_gross, (row.ytd_amount for row in stub.withholdings))
    }


def printed_year_to_date(stub) -> dict[WithholdingKindEnum, Decimal]:
    """Return the year to date *stub* prints for each of its four taxes, by kind (step#2637).

    The year-to-date column beside each printed tax, through the stub's own
    paycheck, read through :func:`_tax_rows` as the engine's count reads it
    (:meth:`~._stubs.YearToDate._printed`), so the two refuse a missing tax
    by one rule.  Read off a stub :func:`year_to_date_stubs` returns, whose
    figures are all recorded.

    Returns:
        ``{kind: year to date}`` over every
        :class:`~app.enums.WithholdingKindEnum` member.

    Raises:
        ValueError: The stub lacks one of the four (:func:`_tax_rows`).
    """
    return {member: row.ytd_amount for member, row in _tax_rows(stub).items()}


def _carried(lines) -> frozenset:
    """Return the taxed paycheck lines a priced paycheck or a stub carries money on.

    The ``paycheck_line_id`` of each :func:`_taxed` line: what both sides of
    "the same lines" are compared on, the paycheck's in :func:`~._stubs.priced_taxes`
    and a stub's in :func:`_has_the_lines`, which adds the one-off half of
    the rule.

    Args:
        lines: Priced lines or a stub's line amounts, of any kind.

    Returns:
        The line ids.
    """
    return frozenset(line.paycheck_line_id for line in _taxed(lines))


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
        ValueError: The stub lacks one of the four (:func:`_tax_rows`).
    """
    return {member: row.amount for member, row in _tax_rows(stub).items()}


def _tax_rows(stub) -> dict:
    """Return *stub*'s four tax rows, by kind: its printed taxes and their year to date.

    The one read of a stub's taxes, so :func:`_printed_taxes`, the year
    to date the count starts from (:meth:`~._stubs.YearToDate._printed`) and
    the one the Taxes tab measures (:func:`printed_year_to_date`) refuse a
    missing tax by one rule.

    Returns:
        ``{kind: PayStubWithholding}`` over every
        :class:`~app.enums.WithholdingKindEnum` member.

    Raises:
        ValueError: The stub lacks one of the four.  The entry door refuses
            such a stub (a ``$0.00`` is a figure, a blank is not), so this is
            a writer's defect, named rather than priced as ``$0.00``.
    """
    rows = {row.withholding_kind_id: row for row in stub.withholdings}
    by_kind = {}
    for member in WithholdingKindEnum:
        kind_id = ref_cache.withholding_kind_id(member)
        if kind_id not in rows:
            raise ValueError(
                f"the pay stub dated {stub.payday.isoformat()} records no "
                f"{member.name} figure, so it cannot price a paycheck"
            )
        by_kind[member] = rows[kind_id]
    return by_kind
