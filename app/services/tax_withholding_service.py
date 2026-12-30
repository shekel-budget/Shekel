"""
Shekel Budget App -- YTD Tax Withholding Service

The withholding-to-date half of the analytics Taxes tab (T-P2).  Where
``tax_liability_service`` (T-P1) computes what a profile OWES at filing,
this module computes what has been (and will be) WITHHELD across the tax
year, so the refund producer (T-P3) can form ``refund = withheld -
liability``.

The audit's rule (analytics_audit.md, "Tax refund estimate"):
**withholding-to-date = measured year to date + modeled remainder.**  The
MEASURED side is the year-to-date column a real pay stub prints -- the Gross
Pay, each pre-tax deduction and the federal / state / Social Security /
Medicare withholding through that stub's paycheck -- read off the latest
switched-on stub of the year that records it; only the paydays after that stub
are MODELED, through the same pricer the paycheck engine prices every paycheck
with.  With no such stub the whole year is modeled.

**The pre-tax deductions are split as the wages they come off are**
(step#7663, ruling#7701).  Until then a stub recorded no year to date for
them, so the Taxes tab added up those of the year's saved paychecks beside
wages measured from the stub: a year whose first paychecks came before the
app's records had their wages and not their deductions, and more tax was
worked out than was owed.

**The stub is the one home of its year-to-date column since step#2637**
(ruling#5247, "A stub's year-to-date figures live on the pay stub alone; the
checkpoint form goes").  Until then the measured side was a YTD tax
checkpoint, the same five figures typed a second time on the Taxes tab into
a table of their own, which the paycheck engine never read: the tab measured
from one record and modeled the remainder from a count of the year that
began at another.  The stub the tab measures from is now one of
:func:`app.services.paycheck_calculator.year_to_date_stubs`, the stubs the
engine's count of the year starts again from, so the modeled remainder's
Social Security limit and Medicare surtax threshold are reached from the
figures the tab shows as measured.

This module owns the producer (:func:`compute_withholding_to_date`) and the
year's payday rule (:func:`year_paydays`).  It performs no tax arithmetic of
its own -- the projection is delegated to the read pass's paycheck pricer in
full -- and never imports Flask (the read pass is PASSED IN by the caller,
mirroring ``tax_liability_service`` and the year-end summary).

Period-partition rule (the load-bearing edge behaviour):

* A period's ``start_date`` IS its payday.  A period is "already measured"
  -- covered by the stub's year to date and excluded from the modeled
  remainder -- when its payday is ON OR BEFORE the stub's payday.  The
  remainder is therefore the periods with ``start_date > stub.payday``
  (strict), so the stub's own paycheck, which its year to date includes, is
  never modeled a second time.
* An empty remainder -> an all-zero modeled side.
* **A year is whole or it is not answered** (step#7663, ruling#7705): the two
  sides together must account for every paycheck of the year, from its first.
  The records may open inside it, and what was paid before them is on a stub
  or nowhere, so with no stub to say, :func:`compute_withholding_to_date`
  answers ``None`` rather than the total of the paychecks it knows
  (:func:`_is_whole`).
* A stub dated in a DIFFERENT year is not a candidate: its year to date is
  that year's.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from app.enums import WithholdingKindEnum
from app.services.pay_calendar import paid_below_record
from app.services.paycheck_calculator import (
    PayTotals,
    added_pay,
    pay_totals_from_taxed_gross,
    printed_year_pay,
    printed_year_to_date,
    year_to_date_stubs,
)

if TYPE_CHECKING:
    from app.models.pay_stub import PayStub
    from app.services.balance_at import BalanceContext
    from app.services.income_service import ProfilePaychecks

ZERO = Decimal("0")


@dataclass(frozen=True)
class WithholdingComponents:
    """The figures of one part of the year: its pay and the four withholding lines.

    The same shape carried by both the MEASURED year to date and the MODELED
    remainder, so the T-P4 card renders either side (and their sum) without
    knowing which is which.

    ``pay`` is the part's pay before tax, added up by the paycheck's own
    arithmetic: on the measured side what the stub's year-to-date column
    prints (:func:`~app.services.paycheck_calculator.printed_year_pay`), and
    on the modeled side what each paycheck priced.  Read its taxed gross, its
    pre-tax deductions and its two wages: a stub states no year to date for a
    post-tax deduction or an after-tax earning, so those kinds hold the
    modeled part of the year alone.  It carries the wages and what comes off
    them as ONE value since step#7663, so neither can count paychecks the
    other does not.
    """

    pay: PayTotals
    federal: Decimal
    state: Decimal
    social_security: Decimal
    medicare: Decimal

    @property
    def wages(self) -> Decimal:
        """Return the wages: what the taxes were charged on before any pre-tax line left it.

        :attr:`~app.services.paycheck_calculator.PayTotals.taxed_gross`, so it
        holds every amount taxed and never paid to you (step#2638, task#5279):
        on the measured side the year-to-date Gross Pay the stub prints, which
        counts such an amount, and on the modeled side each paycheck's
        :attr:`~app.services.paycheck_calculator.Earnings.taxed_gross`.
        """
        return self.pay.taxed_gross

    @property
    def pre_tax(self) -> Decimal:
        """Return the pre-tax deductions that come off :attr:`wages`, both pre-tax kinds."""
        return self.pay.pre_tax


def added_components(parts: Iterable[WithholdingComponents]) -> WithholdingComponents:
    """Add up the figures of several parts of a year, or several jobs' years, one by one.

    The one summation of :class:`WithholdingComponents` (step#7663): a job's
    year is its measured and modeled parts added, and a filer's is its jobs'.

    Args:
        parts: The parts to add; none at all make the all-zero figures, a
            fully modeled year's measured side.
    """
    parts = tuple(parts)
    return WithholdingComponents(
        pay=added_pay(part.pay for part in parts),
        federal=sum((part.federal for part in parts), ZERO),
        state=sum((part.state for part in parts), ZERO),
        social_security=sum((part.social_security for part in parts), ZERO),
        medicare=sum((part.medicare for part in parts), ZERO),
    )


@dataclass(frozen=True)
class WithholdingToDate:
    """Withholding-to-date for one profile and tax year.

    All three sides carry the same shape.  ``total`` is the
    figure the refund producer subtracts liability from (measured year to
    date + modeled remainder); ``measured`` and ``projected`` are those two
    sources kept apart so the T-P4 card shows the measured-vs-projected
    breakdown with no arithmetic of its own (``total.<line> ==
    measured.<line> + projected.<line>`` by construction, for each figure,
    through :func:`added_components`).

    ``measured_from`` is the pay stub whose year-to-date column the measured
    side is (step#2637), or ``None`` when the year is fully modeled: the
    Taxes tab links to it, and its payday is :attr:`measured_through`.

    ``priced_from`` names what priced each MODELED paycheck's taxes, one
    entry per paycheck of the remainder in payday order: the payday of the
    pay stub the engine priced it from, or ``None`` where no stub is dated
    on or before it and the tax formulas priced it alone (plan step
    salary:S11-c-2c, ruling **R-SAL100**).  It is read off each breakdown's
    tax lines, the engine's own answer, from the one pricing of the
    remainder that also produced ``projected``.  Empty when nothing is
    modeled.
    """

    total: WithholdingComponents
    measured: WithholdingComponents
    projected: WithholdingComponents
    measured_from: "PayStub | None"
    priced_from: tuple[date | None, ...]

    @property
    def measured_through(self) -> date | None:
        """The payday the measured figures run through, or ``None`` when fully modeled.

        The payday of :attr:`measured_from`, derived rather than stored beside
        it, so the date the tab prints is always the stub's it links to.
        """
        return None if self.measured_from is None else self.measured_from.payday


def year_paydays(calendar, year: int) -> tuple:
    """Return the owner's paychecks whose payday falls in *year*, saved or still to come.

    **The single "which paychecks does this tax year hold" rule**, and by the
    decision on step#7663 it is the calendar's own answer to which paychecks
    a projection runs on (:meth:`~app.services.pay_calendar.PayCalendar
    .projection_axis`): the saved ones, then the ones the owner's rhythm
    reaches past them.  It was the saved ones alone until then, so a year the
    saved schedule stopped inside was short at its end, in its wages, its
    taxes and its deductions alike.  It never runs backward: a year the record
    opens inside is short at its START, and what its earlier paychecks paid is
    on the pay stub.

    It lived in ``tax_report_service`` and was passed IN here beside the
    calendar it was derived from until plan step **balance:X-bh-1**, so three
    arguments -- ``periods``, ``year`` and ``calendar`` -- encoded one fact
    with nothing reconciling them.  An adversarial review of that step named it as the same
    shape the step had just deleted from the paycheck engine one layer down,
    and worse for being newly LOUD: ``_month_ordinal`` now refuses a paycheck
    its calendar cannot place, so a mismatched pair became a 500 on
    ``/analytics/taxes`` where it had been a wrong number.

    It is HERE rather than in ``tax_report_service`` because that module
    already imports this one, so the dependency stays one-way.

    Args:
        calendar: The owner's
            :class:`~app.services.pay_calendar.PayCalendar`.
        year: The calendar/tax year to scope paydays to.

    Returns:
        The year's :class:`~app.services.pay_calendar.DerivedPeriod` values as
        a tuple; empty for a year that ends before the first payday.  A tuple
        rather than a :class:`~app.services.pay_calendar.PeriodWindow`: the
        window holds the paychecks whose SPAN meets the year, and one paid the
        December before is not the year's.
    """
    return tuple(
        period
        for period in calendar.projection_axis(date(year, 1, 1), date(year, 12, 31))
        if period.start_date.year == year
    )


def covers_year(profile, year: int, calendar) -> bool:
    """Whether *profile*'s *year* can be worked out from its first paycheck to its last.

    What :func:`compute_withholding_to_date` asks before it answers, for a
    reader that wants only the question: a saved stub's page, which promises
    the owner a refund where the Taxes tab has none (step#7663).

    Args:
        profile: The :class:`SalaryProfile`; ``pay_stubs`` is read.
        year: The tax year.
        calendar: The owner's :class:`~app.services.pay_calendar.PayCalendar`.
    """
    return _is_whole(calendar, year, _starting_stub(profile, year))


def _starting_stub(profile, year: int) -> "PayStub | None":
    """Return the stub *profile*'s *year* is measured from: the latest that can start it."""
    starts = year_to_date_stubs(profile.pay_stubs, year)
    return starts[max(starts)] if starts else None


def _is_whole(calendar, year: int, stub: "PayStub | None") -> bool:
    """Whether *stub* and the calendar's paychecks after it are every paycheck of *year*.

    They are not when a paycheck may have been paid after the last one the
    stub counts, or in the year at all with no stub, and before the first one
    the calendar holds (:func:`~app.services.pay_calendar.paid_below_record`):
    neither side has it.  A year the records reach the start of is whole with
    no stub, and so is any year after the one they open in.

    Args:
        calendar: The owner's :class:`~app.services.pay_calendar.PayCalendar`.
        year: The tax year.
        stub: The stub measured from, or ``None``.
    """
    counted_through = date(year - 1, 12, 31) if stub is None else stub.payday
    return not paid_below_record(calendar, counted_through, date(year, 12, 31))


def compute_withholding_to_date(
    profile, year: int, ctx: "BalanceContext",
) -> WithholdingToDate | None:
    """Compute withholding-to-date = measured year to date + modeled remainder.

    Measures from the profile's latest pay stub of *year* the year's count
    starts from (:func:`~app.services.paycheck_calculator.year_to_date_stubs`:
    switched on, and recording its year-to-date column; step#2637), whose
    year-to-date figures are the MEASURED side, and models only the
    periods that stub does not cover (``start_date > stub.payday``) through
    the read pass's paycheck pricer.  With no such stub the measured side is
    zero and the whole year is modeled.

    **The pass's pricer since plan step salary:S11-c-2c**, where it called
    ``project_salary`` with ONE year's tax configs: a pay stub is priced on
    its own payday's year (ruling **R-SAL77**), so a January paycheck priced
    from a December stub needs two years' law, and the per-year resolution
    that answers it has ONE spelling,
    :class:`~app.services.income_service.ProfilePaychecks`
    (``tests/test_arch/test_the_calendar_wide_projection_has_one_spelling.py``).
    Pricing through it also prices each payday once per pass.
    So this module re-implements no tax arithmetic and no tax-law
    resolution.

    Args:
        profile: The :class:`~app.models.salary_profile.SalaryProfile`, with
            its ``raises``, ``lines``, ``pay_entries`` and ``pay_stubs``
            relationships available (read by the pricer, and its
            ``pay_stubs`` here for the measured side).
        year: The tax year.  The paydays it covers are derived here from
            the pass's calendar through :func:`year_paydays`, rather than
            passed in beside it -- see that function for what the third
            argument cost.
        ctx: The read pass (:class:`~app.services.balance_at.BalanceContext`)
            whose calendar holds the year's paydays and whose pricer prices
            them (plan step salary:S11-c-2c; the bare calendar until then).
            The calendar is the owner's
            :class:`~app.services.pay_calendar.PayCalendar` -- the rhythms
            the engine prices each payday at and the payday set its
            year-cumulative state is counted over.  It was a bare
            :class:`~app.services.pay_calendar.PayCadence` until plan step
            **balance:X-bh-1**, taken beside the profile so this function
            could decide whether a projection was needed BEFORE anything
            asked for a cadence an owner may never have stated.  A calendar
            can always be built, so that ordering is no longer load-bearing:
            :meth:`~app.services.payroll_basis.PayrollBasis.base_pay_on`
            resolves each payday's cadence on read, and an owner with no
            cadence has no payday, so they reach the all-zero remainder below
            without one ever being asked for.

    Returns:
        The populated :class:`WithholdingToDate` (totals + measured /
        projected split + the stub measured from + what priced each modeled
        paycheck), or ``None`` when the year cannot be accounted for from its
        first paycheck (:func:`_is_whole`), so no caller can take a part of a
        year for the whole of it.

    Raises:
        ValueError: The stub measured from lacks one of its four taxes
            (:func:`~app.services.paycheck_calculator.printed_year_to_date`),
            which the entry door refuses.
    """
    stub = _starting_stub(profile, year)
    if not _is_whole(ctx.calendar(), year, stub):
        return None
    measured = _measured_components(stub)
    remainder = _remainder_periods(year_paydays(ctx.calendar(), year), stub)
    projected, priced_from = (
        _project_remainder(ctx.paychecks().for_profile(profile), remainder)
        if remainder
        else (added_components(()), ())
    )
    return WithholdingToDate(
        total=added_components((measured, projected)),
        measured=measured,
        projected=projected,
        measured_from=stub,
        priced_from=priced_from,
    )


def _measured_components(stub: "PayStub | None") -> WithholdingComponents:
    """Return the year to date *stub* prints, as the measured components, or all zeros.

    The pay is the stub's year-to-date Gross Pay and pre-tax deductions
    (:func:`~app.services.paycheck_calculator.printed_year_pay`), and each
    tax the year to date printed beside it
    (:func:`~app.services.paycheck_calculator.printed_year_to_date`).  The
    year-to-date Gross Pay counts every amount taxed and never paid to you,
    as the Gross Pay the stub prints does (step#2638; the stub door checks
    the year to date against that gross), and so as the modeled side's
    taxed gross does.  The columns are ``Numeric(12, 2)`` and load as
    ``Decimal``, so they feed the component sums directly.

    Args:
        stub: The stub measured from, one recording its year to date, or
            ``None`` (fully-modeled year).

    Returns:
        Its figures as a :class:`WithholdingComponents`, all ``$0.00`` when
        there is no stub.
    """
    if stub is None:
        return added_components(())
    taxes = printed_year_to_date(stub)
    return WithholdingComponents(
        pay=printed_year_pay(stub),
        federal=taxes[WithholdingKindEnum.FEDERAL_INCOME],
        state=taxes[WithholdingKindEnum.STATE_INCOME],
        social_security=taxes[WithholdingKindEnum.SOCIAL_SECURITY],
        medicare=taxes[WithholdingKindEnum.MEDICARE],
    )


def _remainder_periods(periods: tuple, stub: "PayStub | None") -> tuple:
    """Return the periods the stub's year to date does NOT cover.

    The module's partition rule, and its own function since plan step
    **R-F16**: a period is MODELLED when its payday ``start_date`` is STRICTLY
    after the stub's payday, and every period is modelled when there is no
    stub.  Split out of :func:`_project_remainder` so the caller can ask "is
    there anything to project?" before doing any of the work.

    **It returns the PERIODS rather than their ids** since plan step
    **balance:X-bh-1**.  The ids existed to filter breakdowns back out of a
    FULL-year projection, which the engine no longer needs: its year-cumulative
    state comes off the owner's calendar rather than off the list it is handed,
    so the remainder can simply be projected.

    Args:
        periods: The tax year's pay periods (may be empty).
        stub: The stub measured from, or ``None``.

    Returns:
        The periods to model, in the order given.  Empty when the stub
        covers the whole list, and when the list itself is empty.
    """
    return tuple(
        p for p in periods
        if stub is None or p.start_date > stub.payday
    )


def _project_remainder(
    pricer: "ProfilePaychecks",
    remainder: tuple,
) -> tuple[WithholdingComponents, tuple[date | None, ...]]:
    """Price the remainder's paychecks and sum their withholding.

    **It projects ONLY the remainder since plan step balance:X-bh-1**: the
    engine's year-cumulative state -- the Social Security withheld and the
    Medicare wages each paycheck is measured against, and the month grouping
    3rd-paycheck detection and monthly-capped deductions read -- comes off the
    basis's calendar and the profile's stubs, never off the list it is
    handed, so pricing the remainder alone restarts none of it.  Since
    step#2637 that count starts from the same stub the measured side is read
    from (:func:`compute_withholding_to_date`).

    **The caller decides whether to call this at all**, on
    :func:`_remainder_periods`: an empty remainder means nothing to model, and
    pricing is not free on a 26-period year.

    Args:
        pricer: The profile's
            :class:`~app.services.income_service.ProfilePaychecks`, off the
            read pass -- the salary profile bound to its owner's pay
            calendar, whose ``pay_stubs`` price each paycheck's taxes.
        remainder: The non-empty tuple of periods to price, from
            :func:`_remainder_periods`.

    Returns:
        The summed modeled remainder as a :class:`WithholdingComponents`,
        its pay each paycheck's taxed gross (step#2638) and lines, and, off
        the same
        breakdowns, what priced each paycheck's taxes
        (``taxes.stub_payday``: a stub's payday, or ``None`` for the tax
        formulas), in payday order -- :attr:`WithholdingToDate.priced_from`.
    """
    breakdowns = pricer.over(remainder)
    components = WithholdingComponents(
        pay=pay_totals_from_taxed_gross(
            sum((bd.earnings.taxed_gross for bd in breakdowns), ZERO),
            [line for bd in breakdowns for line in bd.priced_lines],
        ),
        federal=sum((bd.taxes.federal for bd in breakdowns), ZERO),
        state=sum((bd.taxes.state for bd in breakdowns), ZERO),
        social_security=sum(
            (bd.taxes.social_security for bd in breakdowns), ZERO,
        ),
        medicare=sum((bd.taxes.medicare for bd in breakdowns), ZERO),
    )
    return components, tuple(bd.taxes.stub_payday for bd in breakdowns)
