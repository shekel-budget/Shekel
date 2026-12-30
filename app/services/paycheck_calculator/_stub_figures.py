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
earnings, its amounts taxed and not paid, and its pre-tax deductions, each by
the kind the stub records it under
(:data:`~app.services.paycheck_line_kinds.TAXED_KINDS`) -- are exactly the ones
the engine prices at a non-zero amount that payday, and it records
no one-off of those kinds carrying money (:func:`_has_the_lines`, through ONE
filter, :func:`_taxed`, on all three).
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

**One function adds up a stub and a paycheck** (**ruling#5263**,
step#2638): :func:`~._breakdown.pay_totals`, each figure under the kind it
carries.  :func:`stub_totals` hands its answer to the entry door's checks
(:func:`app.services.pay_stub_service.totals_of`) with the stub's taxes and
net beside it, and the engine prices the stub's side of the difference from
it (:meth:`~._stubs.YearToDate.stub_facts`), so the gross the door checked is
the gross the formulas price.  :func:`stub_totals` lives here because the
door's module imports the engine and the engine may not import it back.

**Which stubs the year's count starts from, and what each prints for the
year to date,** are here too (:func:`year_to_date_stubs`,
:func:`printed_year_to_date`, step#2637, and :func:`printed_year_pay`,
step#7663): the engine's count and the Taxes
tab's measured side read the same answer.  A stub starts it only when it
records ALL of its year to date, its pre-tax deductions' with its gross and
taxes (:func:`records_year_to_date`, step#7663): the tab takes the first off
the second, and one rule for both readers is what keeps them on one stub.

Imports :mod:`._breakdown`.  :mod:`._stubs` and :mod:`._pricing` read
it, and the package re-exports the names a caller outside it reads
(:class:`StubTotals`, :func:`stub_totals`, :func:`one_offs_change_taxes`,
:func:`records_gross_and_taxes`, :func:`records_year_to_date`,
:func:`year_to_date_stubs`, :func:`printed_year_to_date`,
:func:`printed_year_pay`).
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import NamedTuple

from app import ref_cache
from app.enums import WithholdingKindEnum
from app.services.paycheck_line_kinds import TAXED_KINDS, pre_tax_kind_ids
from app.utils.money import ZERO

from ._breakdown import PayTotals, pay_totals, pay_totals_from_taxed_gross



@dataclass(frozen=True)
class StubTotals:
    """What a stub's figures ADD UP to -- derived, never stored.

    The stub's base pay and lines added up the way a priced paycheck's are
    (:func:`~._breakdown.pay_totals`, **ruling#5263**), and its own four
    taxes.  Each figure of the pay is read off :attr:`pay` and never copied
    here, so a stub's totals and a paycheck's have one arithmetic and one
    home; they were copied, field by field, until task#5277 (step#2638)
    added the taxed gross to them.

    Attributes:
        pay: The base pay and lines added up: the gross, the money paid
            (**ruling#5262**); the taxed gross, which adds the "Taxed, not
            paid to you" lines and is what the stub counts in the Gross Pay
            it prints; both pre-tax totals; the post-tax deductions; and the
            after-tax earnings.
        taxes: The four taxes.
    """
    pay: PayTotals
    taxes: Decimal

    @property
    def net(self) -> Decimal:
        """Return the net the figures make: :meth:`~._breakdown.PayTotals.net` of the taxes.

        The rule a priced paycheck's net uses too, and the figure the entry
        door checks a stub's printed net against.
        """
        return self.pay.net(self.taxes)


def stub_totals(base_pay: Decimal, kinded: Iterable, taxes: Iterable[Decimal]) -> StubTotals:
    """Return what a stub's figures add up to, each by the kind the STUB prints it under.

    Ruling **R-SAL58**: a stub line and a one-off each carry their own kind,
    so nothing here reads a paycheck line.  The arithmetic is
    :func:`~._breakdown.pay_totals`', the one a priced paycheck reads; this
    adds the stub's own taxes.

    Args:
        base_pay: The base pay the stub prints.
        kinded: Every line figure and one-off the stub prints -- anything
            with a ``paycheck_line_kind_id`` and an ``amount``, which the
            saved rows and the entry form's values both are.
        taxes: The stub's four tax figures.

    Returns:
        The :class:`StubTotals`.
    """
    return StubTotals(pay=pay_totals(base_pay, kinded), taxes=sum(taxes, ZERO))


@dataclass(frozen=True)
class Pay:
    """What one paycheck pays before tax: the figures the formulas read off it.

    Attributes:
        payday: The day it is paid, which fixes its year-to-date and rhythm.
        totals: What its base pay and lines add up to
            (:func:`~._breakdown.pay_totals`, **ruling#5263**): the taxed
            gross and pre-tax deductions federal withholding reads, the
            income-tax wage state withholding reads, and the Social Security
            and Medicare wages the year's count charges.
    """
    payday: date
    totals: PayTotals


def _taxed(rows) -> list:
    """Return the *rows* carrying money under a kind a tax formula reads.

    The kinds are :data:`~app.services.paycheck_line_kinds.TAXED_KINDS`.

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

    "Only tax-changing one-offs": a one-off of a
    :data:`~app.services.paycheck_line_kinds.TAXED_KINDS` kind carrying money
    changes the stub's taxes, so the stub prices a paycheck only when no
    SWITCHED-ON stub of that paycheck's own lines is on or before it (a third
    paycheck that skips a twice-a-month line, say, has lines a normal one does
    not); an after-tax or post-tax one-off, or one worth ``$0.00``, does not.  The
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


def _pre_tax_rows(stub) -> list:
    """Return what *stub* prints under a pre-tax kind: its line amounts, then its one-offs.

    By the kind the STUB records each under (**R-SAL58**), as every figure of
    a stub is read; the kinds are
    :func:`~app.services.paycheck_line_kinds.pre_tax_kind_ids`.  A deduction
    this paycheck did not take is here too, at ``$0.00`` with its year to
    date (step#7663).
    """
    pre_tax = pre_tax_kind_ids()
    return [
        row for row in (*stub.line_amounts, *stub.one_offs)
        if row.paycheck_line_kind_id in pre_tax
    ]


def records_gross_and_taxes(stub) -> bool:
    """Whether a saved stub records its year-to-date gross and every tax's (step#2637).

    The five figures the entry door has required since step#2637
    (ruling#5249).  A stub that holds these and no more was saved between
    that step and step#7663, which added the deductions'
    (:func:`records_year_to_date`): what the stub page's note asks for, and
    what the Taxes tab can still show of the year, are read off the
    difference between the two.

    Args:
        stub: A saved pay stub.

    Returns:
        ``True`` when none of the five is ``None``.
    """
    return stub.ytd_gross is not None and all(
        row.ytd_amount is not None for row in stub.withholdings
    )


def records_year_to_date(stub) -> bool:
    """Whether a saved stub records ALL of its year to date: gross, taxes, pre-tax deductions.

    The year's taxable wages are its gross less its pre-tax deductions, so a
    year measured from a stub needs both (step#7663, ruling#7701).  The entry
    door writes them all or refuses, so a stub without them is one saved
    before their columns existed; a mix is reachable only past the door and
    counts as none.  The year's count (:class:`~._stubs.YearToDate`) and the
    Taxes tab's measured side start from a stub only when this holds
    (:func:`year_to_date_stubs`), and the stub page says what is missing by
    it, so the page cannot say what the count does not do.

    Args:
        stub: A saved pay stub.

    Returns:
        ``True`` when no figure of its year to date is ``None``.
    """
    return records_gross_and_taxes(stub) and all(
        row.ytd_amount is not None for row in _pre_tax_rows(stub)
    )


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
        stub.payday: stub for stub in _pricing_stubs_of(stubs, year)
        if records_year_to_date(stub)
    }


def latest_stub_of(stubs, year: int):
    """Return the latest switched-on stub dated in *year*, whatever it records, or ``None``.

    The stub whose missing year-to-date figures would start the year
    (:func:`year_to_date_stubs`) at the least estimated end of it: what the
    Taxes tab asks the owner to fill in when it cannot work the year out
    (step#7663, ruling#7705).

    Args:
        stubs: A profile's pay stubs.
        year: The tax year.
    """
    return max(_pricing_stubs_of(stubs, year), key=lambda stub: stub.payday, default=None)


def _pricing_stubs_of(stubs, year: int) -> list:
    """Return the stubs dated in *year* with their "Use for pricing" switch on."""
    return [stub for stub in stubs if stub.use_for_pricing and stub.payday.year == year]


class _YearToDate(NamedTuple):
    """One deduction's year to date, under the kind its stub prints it: one line of its pay."""
    paycheck_line_kind_id: int
    amount: Decimal


def printed_year_pay(stub) -> PayTotals:
    """Return what *stub* prints for the year to date before tax, added up (step#7663).

    Its year-to-date Gross Pay, which counts what is taxed and never paid to
    you as the Gross Pay beside it does, and each pre-tax deduction's year to
    date, through the arithmetic a paycheck is added up by
    (:func:`~._breakdown.pay_totals_from_taxed_gross`).  So the wages a year
    is measured to and the deductions that come off them are one stub's, and
    count the same paychecks.  Read off a stub :func:`year_to_date_stubs`
    returns, whose figures are all recorded.  It holds no line of another
    kind, whose year to date no stub is asked for.

    Returns:
        The :class:`~._breakdown.PayTotals` of the year through the stub's
        own paycheck.
    """
    return pay_totals_from_taxed_gross(stub.ytd_gross, [
        _YearToDate(row.paycheck_line_kind_id, row.ytd_amount) for row in _pre_tax_rows(stub)
    ])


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

    Its paycheck lines carrying money under a
    :data:`~app.services.paycheck_line_kinds.TAXED_KINDS` kind -- the kind the
    STUB records each under (R-SAL58) -- are exactly *lines*, and no one-off of
    it changes its taxes (:func:`one_offs_change_taxes`, ruling R-SAL123).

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
