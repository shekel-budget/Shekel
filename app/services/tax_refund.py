"""
Shekel Budget App -- What a tax year's refund comes to.

**The one place a year's refund is worked out** (step#7648), below everything
that reads it: the Taxes tab shows it, and the plan counts it in checking's
later balances.  It stands under :mod:`app.services.cash_ledger`, which prices
the plan's rows, and so imports neither that package nor
:mod:`app.services.balance_at`.  It was built inside ``tax_report_service``
until then, whose Schedule A check reads the balances, so nothing that prices
a balance could ask it.

``refund = withheld - liability``, federal and state apart, the federal one
with the refundable Additional Child Tax Credit added (T-P5):

* what is withheld is :mod:`app.services.tax_withholding_service`'s, the pay
  stub's year to date and the paychecks after it, summed over the filer's jobs;
* the liability is :mod:`app.services.tax_liability_service`'s, on the same
  year's wages and pre-tax deductions.

Every ACTIVE salary profile in the scenario belongs to ONE filer (audit
ruling): their wages, pre-tax deductions and withholding are summed, and the
filing status, dependents and W-4 Step 4(a) are the PRIMARY profile's, the
first by ``(sort_order, name)``.

**The plan holds a return by two items**, the refund and the tax owed, and
:meth:`TaxYears.half_of` says what each is worth: one the year's figure and the
other nothing, and nothing for any row that is not the one the year stands on.

**One read pass works each year out once** (:class:`TaxYears`, held by its
:class:`~app.services.cash_ledger.AmountBasis`), and the tab and the plan's
rows ask that one value, so no two of them can show different amounts for a
year.

No Flask import, and no tax arithmetic of its own past the subtraction.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from functools import cached_property
from typing import TYPE_CHECKING, NamedTuple

from app import ref_cache
from app.enums import TaxReturnKindEnum, TxnTypeEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services.money_moved import holds_money
from app.services.projection_inputs import load_active_salary_profiles
from app.services.tax_liability_service import (
    AnnualLiability,
    compute_annual_liability,
)
from app.services.tax_withholding_service import (
    WithholdingComponents,
    added_components,
    compute_withholding_to_date,
)
from app.services.uncovered_tax_year import UncoveredTaxYear, uncovered_year
from app.utils.balance_predicates import is_projected_clause, settled_status_ids
from app.utils.money import ZERO

if TYPE_CHECKING:
    from sqlalchemy import ColumnElement
    from sqlalchemy.orm import Query

    from app.models.pay_stub import PayStub
    from app.models.salary_profile import SalaryProfile
    from app.services.income_service import PaycheckPricing, ProfilePaychecks


@dataclass(frozen=True)
class WithholdingBasis:
    """What priced the taxes of ONE job's modeled paychecks (plan step salary:S11-c-2c).

    Ruling **R-SAL100**: the Taxes tab names the stubs that priced the
    year's estimated paychecks.  It is kept PER JOB because each job's
    paychecks are priced from that job's own stubs: a union across jobs
    would say "the tax formulas, then <stub>" of a filer whose second job
    the formulas priced all year (the leaf's review, MED-1).

    Attributes:
        job: The salary profile's name, which the tab shows only when more
            than one profile is active.
        stub_paydays: The paydays of the stubs that priced any of the job's
            modeled paychecks, ascending.
        formulas_priced: ``True`` when the tax formulas priced at least one
            of them alone -- no stub used for pricing dated on or before it.
            For one job those paychecks are always its earliest: every
            payday after a switched-on stub has that stub on or before it,
            so the formulas price none of them, and the tab can say "the
            tax formulas, then <stubs>".
    """

    job: str
    stub_paydays: tuple[date, ...]
    formulas_priced: bool


def _basis_of(job: str, priced_from: tuple[date | None, ...]) -> WithholdingBasis:
    """Read one job's :class:`WithholdingBasis` off what priced its modeled paychecks.

    Args:
        job: The salary profile's name.
        priced_from: :attr:`~app.services.tax_withholding_service
            .WithholdingToDate.priced_from` -- one entry per modeled
            paycheck: its pricing stub's payday, or ``None`` for the formulas.

    Returns:
        The job's basis: its distinct stub paydays ascending, and whether
        the formulas priced any paycheck alone.
    """
    return WithholdingBasis(
        job=job,
        stub_paydays=tuple(sorted({day for day in priced_from if day is not None})),
        formulas_priced=None in priced_from,
    )


@dataclass(frozen=True)
class MeasuredFrom:
    """What ONE job's measured side was read from (step#2637, ruling#5247).

    The Taxes tab's year-to-date card shows, per job, the figures its
    latest pay stub of the year prints in its year-to-date column, linked
    to that stub, or a link to enter one.  Per job for the reason
    :class:`WithholdingBasis` is: each job's year to date is its own stub's.

    Attributes:
        job: The salary profile's name, which the tab shows only when more
            than one profile is active.
        profile_id: The salary profile's id, for the link that enters a stub.
        stub: The pay stub the job's measured side is read from
            (:attr:`~app.services.tax_withholding_service.WithholdingToDate
            .measured_from`), or ``None`` when its year is fully modeled.
        figures: Its year-to-date figures, all ``$0.00`` with no stub.
    """

    job: str
    profile_id: int
    stub: "PayStub | None"
    figures: WithholdingComponents


@dataclass(frozen=True)
class WithholdingSummary:
    """Per-filer withholding-to-date summed across the active profiles.

    ``total`` (= ``measured + modeled`` component-wise) is what the refund
    subtracts liability from and what the W-2 boxes are built on;
    ``measured`` and ``modeled`` are kept apart so the W-2 preview labels
    its per-box mix ("measured through <stub date>, modeled after").
    ``measured_through`` is the LATEST stub date any profile is measured
    through (exact for the single-profile case; the representative date for
    the multi-profile combined preview), or ``None`` when every profile is
    fully modeled.
    ``measured_from`` is what each job's measured side was read from, one
    :class:`MeasuredFrom` per active profile, in the profiles' order.
    ``bases`` is what priced each job's modeled paychecks, one
    :class:`WithholdingBasis` per active profile with any paycheck modeled,
    in the profiles' order (empty when nothing is modeled).  It is read off
    the engine's breakdowns, never off the profiles' stubs: whether a stub is
    used for pricing is the engine picker's question, so a screen naming the
    stubs that priced a paycheck cannot name one the engine passed over.
    """

    total: WithholdingComponents
    measured: WithholdingComponents
    modeled: WithholdingComponents
    measured_through: date | None
    measured_from: tuple[MeasuredFrom, ...]
    bases: tuple[WithholdingBasis, ...]


@dataclass(frozen=True)
class RefundEstimate:
    """The refund producer's output: federal + state + total refund.

    State refund is ``withheld - liability``; federal refund is
    ``withheld - liability + refundable_actc`` (the refundable Additional
    Child Tax Credit, T-P5).  Positive = money back, negative = owed at
    filing.  The withheld, liability, and ACTC operands themselves live on
    the report's ``withholding`` / ``liability`` bundles, so only the three
    precomputed deltas the templates cannot compute are carried here.
    ``total_refund`` (federal + state) is the hero headline.
    """

    federal_refund: Decimal
    state_refund: Decimal
    total_refund: Decimal

    def of_return(self, kind: TaxReturnKindEnum) -> Decimal:
        """Return what *kind*'s return alone comes to, below zero where tax is owed."""
        return {
            TaxReturnKindEnum.FEDERAL: self.federal_refund,
            TaxReturnKindEnum.STATE: self.state_refund,
        }[kind]


@dataclass(frozen=True)
class EstimatedTaxYear:
    """One filer's tax year worked out: what is withheld, what is owed, and the refund.

    Attributes:
        profiles: The active salary profiles whose year it is, the primary
            first.
        primary_paychecks: The primary profile's pricer, whose law for the
            year the liability is priced on; the Taxes tab reads the W-2's
            Social Security cap and the marginal rate off the same one.
        withholding: What the year's paychecks withhold, summed over the jobs.
        liability: The tax the year's return comes to.
        refund: What comes back, or is owed when negative.
    """

    profiles: "tuple[SalaryProfile, ...]"
    primary_paychecks: "ProfilePaychecks"
    withholding: WithholdingSummary
    liability: AnnualLiability
    refund: RefundEstimate


def tax_year_settled_on(day: date) -> int:
    """Return the tax year whose return money dated *day* settles: the year before it.

    A year's return is filed, and its refund paid or its tax owed, in the next calendar year.
    So the date alone says the year, and nothing stores it.

    Args:
        day: The date an item's repeat names the refund by, or the tax owed: never the day it
            was moved to by hand, which may fall in another year.
    """
    return day.year - 1


class _ReturnRow(NamedTuple):
    """One row of the plan that a return's money came in, or is still to come in.

    **In order of standing**: compared as a tuple, the row a year stands on is the greatest.
    The one holding its money comes first, then the one whose item is in the plan, then the
    newest item's.

    Attributes:
        holds_money: Whether its money is recorded.
        is_live: Whether its item is in the plan, not archived.
        item_id: The recurring item it is one of.
        occurs_on: The date the item's repeat names it by.  No two rows share this and
            :attr:`item_id`.
        is_income: Whether it is the refund, or the tax owed.
    """

    holds_money: bool
    is_live: bool
    item_id: int
    occurs_on: date
    is_income: bool


class TaxYears:
    """One filer's tax years as one read pass sees them, each worked out once (step#7648).

    A page can ask for ten years of refunds, and each year adds up every paycheck in it.  Nothing
    is read until the first year is asked for, so a pass that prices no refund pays nothing.
    """

    def __init__(self, paychecks: "PaycheckPricing", scenario_id: int) -> None:
        """Hold what the years are worked out from.

        Args:
            paychecks: The read pass's paycheck pricer, or a pass-less producer's
                (:func:`~app.services.income_service.derived_paycheck_pricing`).
                Its owner is the filer, and its calendar says which paychecks a
                year holds.
            scenario_id: The scenario whose active salary profiles are the filer's
                jobs.
        """
        self._paychecks = paychecks
        self._scenario_id = scenario_id
        self._worked_out: "dict[int, EstimatedTaxYear | UncoveredTaxYear | None]" = {}

    @cached_property
    def _jobs(self) -> "list[SalaryProfile]":
        """The filer's active salary profiles, the primary first."""
        return load_active_salary_profiles(self._paychecks.user_id, self._scenario_id)

    @cached_property
    def _rows(self) -> dict[tuple[TaxReturnKindEnum, int], list[_ReturnRow]]:
        """The plan's rows of each return's each year (:func:`_rows_by_return`)."""
        return _rows_by_return(self._paychecks.user_id, self._scenario_id)

    @property
    def state_code(self) -> str | None:
        """The state the filer's state return is filed with, or ``None`` with no active job.

        The primary job's, as every state figure here is (the module docstring).
        """
        return self._jobs[0].state_code if self._jobs else None

    def is_recorded(self, kind: TaxReturnKindEnum, year: int) -> bool:
        """Whether the plan has recorded any money of *kind*'s return for *year*, either way."""
        return any(row.holds_money for row in self._rows.get((kind, year), ()))

    def of(self, year: int) -> EstimatedTaxYear | UncoveredTaxYear | None:
        """Return tax year *year* worked out, or what keeps it from being.

        Args:
            year: The tax year.

        Returns:
            The :class:`EstimatedTaxYear`; an
            :class:`~app.services.uncovered_tax_year.UncoveredTaxYear` when a
            paycheck of the year is missing, a year wholly before the records
            included; or ``None`` when the filer has no active salary profile.
        """
        if year not in self._worked_out:
            self._worked_out[year] = _estimate_tax_year(self._paychecks, self._jobs, year)
        return self._worked_out[year]

    def refund_of(self, kind: TaxReturnKindEnum, year: int) -> Decimal | None:
        """Return what *kind*'s return for *year* comes to.

        Args:
            kind: The tax return.
            year: The tax year.

        Returns:
            The refund, below zero where tax is owed; ``None`` where the year
            cannot be worked out, which is not a year that comes to nothing.
        """
        worked_out = self.of(year)
        if not isinstance(worked_out, EstimatedTaxYear):
            return None
        return worked_out.refund.of_return(kind)

    def half_of(
        self, kind: TaxReturnKindEnum, occurs_on: date, *, item_id: int, is_income: bool,
    ) -> Decimal | None:
        """Return what one row of *kind*'s return is worth, for the tax year its date settles.

        ``income  = max(0, refund)`` and ``expense = max(0, -refund)``, so of a return's two
        items one is worth the year's figure and the other ``$0.00``, no amount is below zero,
        and the pair always adds up to what the Taxes tab shows.  Worked, on a federal return
        that comes to ``$1,234.00``: the refund is ``$1,234.00`` and the tax owed ``$0.00``; on
        one that comes to ``-$40.00``, ``$0.00`` and ``$40.00``.

        **A year stands on one row, and any other is worth ``$0.00``** (two Decisions on
        step#7648), so it is never counted twice (:meth:`_stands_on_another`).  Asked first, so
        it holds for a year that can no longer be worked out too.  Worked: a refund of
        ``$130.06`` came, then a corrected pay stub makes the year ``$20.00`` owed, and nobody
        owes it.

        Args:
            kind: The tax return.
            occurs_on: The date the row's repeat names it by.
            item_id: The recurring item it is one of.
            is_income: Which of the two: the refund, or the tax owed.

        Returns:
            What it is worth, never below zero; ``None`` where the year cannot be worked out.
        """
        if self._stands_on_another(kind, occurs_on, item_id=item_id, is_income=is_income):
            return ZERO
        refund = self.refund_of(kind, tax_year_settled_on(occurs_on))
        if refund is None:
            return None
        return max(ZERO, refund if is_income else -refund)

    def _stands_on_another(
        self, kind: TaxReturnKindEnum, occurs_on: date, *, item_id: int, is_income: bool,
    ) -> bool:
        """Whether a row of the same return and year stands before this one.

        **The one its money is recorded on**, whichever half that is: the return is finished.
        Until then **the one whose item is in the plan**, of the same half: a refund archived
        and counted again can leave a row of each item, once the first is brought back or a
        payment on it is undone.

        Args:
            kind: The tax return.
            occurs_on: The date the row's repeat names it by.
            item_id: The recurring item it is one of.
            is_income: Which half the row is.
        """
        rows = [
            row for row in self._rows.get((kind, tax_year_settled_on(occurs_on)), ())
            if row.holds_money or row.is_income == is_income
        ]
        # One with no row saved yet is a live item's: an archived one has none to come.
        asked = next(
            (row for row in rows if (row.item_id, row.occurs_on) == (item_id, occurs_on)),
            _ReturnRow(
                holds_money=False, is_live=True, item_id=item_id, occurs_on=occurs_on,
                is_income=is_income,
            ),
        )
        return max([asked, *rows]) != asked


def recorded_rows(user_id: int, scenario_id: int) -> "Query[Transaction]":
    """Return the query for the plan's rows a tax return's money has been recorded for.

    Args:
        user_id: The filer.
        scenario_id: The scenario of the plan being read.

    Returns:
        The query, each row with its item joined.  An archived item's rows count: its return
        was settled all the same.
    """
    return _plan_rows(user_id, scenario_id).filter(_holds_money())


def _plan_rows(user_id: int, scenario_id: int) -> "Query[Transaction]":
    """Return the query for the plan's rows of the filer's returns, archived items' too."""
    return (
        db.session.query(Transaction)
        .join(Transaction.template)
        .filter(
            Transaction.user_id == user_id,
            Transaction.scenario_id == scenario_id,
            TransactionTemplate.tax_return_kind_id.is_not(None),
            Transaction.is_deleted.is_(False),
            Transaction.occurs_on.is_not(None),
        )
    )


def _holds_money() -> "ColumnElement[bool]":
    """Return the clause for a finished row that holds a payment.

    **A payment, and not the word Paid alone**: a row marked paid at ``$0.00`` holds none, so
    marking the empty one of a pair paid leaves the other as it was.  One that came in parts
    and was then marked paid with nothing left holds them all.  **And finished**: a refund part
    of which came is still open, and the rest of it is still to come.
    """
    return (
        Transaction.status_id.in_(settled_status_ids())
        & holds_money(Transaction, purchases=False)
    )


def _rows_by_return(
    user_id: int, scenario_id: int,
) -> dict[tuple[TaxReturnKindEnum, int], list[_ReturnRow]]:
    """Return the plan's rows of the filer's returns that hold money, or are still to.

    A row cancelled, or closed at ``$0.00``, is neither.

    Args:
        user_id: The filer.
        scenario_id: The scenario of the plan being priced.

    Returns:
        ``{(the return, the tax year): its rows}``.
    """
    income = ref_cache.txn_type_id(TxnTypeEnum.INCOME)
    rows: dict[tuple[TaxReturnKindEnum, int], list[_ReturnRow]] = defaultdict(list)
    found = (
        _plan_rows(user_id, scenario_id)
        .filter(_holds_money() | is_projected_clause(Transaction))
        .with_entities(
            TransactionTemplate.tax_return_kind_id, Transaction.transaction_type_id,
            _holds_money(), TransactionTemplate.is_active, Transaction.template_id,
            Transaction.occurs_on,
        )
    )
    for kind_id, type_id, *standing, occurs_on in found:
        kind = ref_cache.tax_return_kind_member(kind_id)
        rows[kind, tax_year_settled_on(occurs_on)].append(
            _ReturnRow(*standing, occurs_on, type_id == income),
        )
    return dict(rows)


def _estimate_tax_year(
    paychecks: "PaycheckPricing", profiles: "list[SalaryProfile]", year: int,
) -> EstimatedTaxYear | UncoveredTaxYear | None:
    """Work out *year*'s withholding, tax and refund for the filer *paychecks* prices.

    **A year is whole or it is not answered** (step#7663, ruling#7705): with a
    paycheck of any job's year missing from both its stubs and the records,
    the answer is an :class:`~app.services.uncovered_tax_year.UncoveredTaxYear`,
    which says what is missing and holds no liability or refund.

    Args:
        paychecks: See :class:`TaxYears`.
        profiles: The filer's active salary profiles, the primary first.
        year: The tax year.

    Returns:
        See :meth:`TaxYears.of`.
    """
    if not profiles:
        return None
    job_years = [
        (profile, compute_withholding_to_date(profile, year, paychecks))
        for profile in profiles
    ]
    if any(wtd is None for _, wtd in job_years):
        return uncovered_year(year, paychecks.calendar.opening_bound(), job_years)
    # The primary profile's law for the year is its PRICER's (plan step
    # salary:X-at-5, R-IZ: move the leaf): it resolves the year once, prices
    # the primary's paychecks on it, and hands the same set to the liability.
    # So the basis the liability carries, which year's rules priced each part
    # and the line the tab prints (ruling R-SAL75), is the law behind the
    # primary's paychecks too.
    primary_paychecks = paychecks.for_profile(profiles[0])
    withholding = _aggregate_withholding(job_years)
    liability = compute_annual_liability(
        primary_paychecks, year, withholding.total.wages, withholding.total.pre_tax,
    )
    return EstimatedTaxYear(
        profiles=tuple(profiles),
        primary_paychecks=primary_paychecks,
        withholding=withholding,
        liability=liability,
        refund=_build_refund(withholding, liability),
    )


def _aggregate_withholding(job_years: list) -> WithholdingSummary:
    """Sum withholding-to-date across the active profiles (one filer).

    Takes what :func:`tax_withholding_service.compute_withholding_to_date`
    answered per profile -- so the measured-year-to-date + modeled-remainder
    hybrid (and its full-year cumulative context) is owned by T-P2, not
    re-derived -- and sums the ``total`` / ``measured`` / ``modeled`` sides
    component-wise.
    ``measured_through`` is the LATEST stub date any profile is measured
    through (``None`` when all are fully modeled), ``measured_from`` what
    each profile's measured side was read from (:class:`MeasuredFrom`), and
    ``bases`` what priced each profile's modeled paychecks
    (:func:`_basis_of`).

    Args:
        job_years: ``(profile, its WithholdingToDate)`` for each active salary
            profile, none of them ``None``.

    Returns:
        The summed :class:`WithholdingSummary`.
    """
    totals: list[WithholdingComponents] = []
    measures: list[WithholdingComponents] = []
    models: list[WithholdingComponents] = []
    stub_dates: list[date] = []
    measured_from: list[MeasuredFrom] = []
    bases: list[WithholdingBasis] = []

    for profile, wtd in job_years:
        totals.append(wtd.total)
        measures.append(wtd.measured)
        models.append(wtd.projected)
        measured_from.append(MeasuredFrom(
            job=profile.name, profile_id=profile.id,
            stub=wtd.measured_from, figures=wtd.measured,
        ))
        if wtd.measured_through is not None:
            stub_dates.append(wtd.measured_through)
        if wtd.priced_from:
            bases.append(_basis_of(profile.name, wtd.priced_from))

    return WithholdingSummary(
        total=added_components(totals),
        measured=added_components(measures),
        modeled=added_components(models),
        measured_through=max(stub_dates) if stub_dates else None,
        measured_from=tuple(measured_from),
        bases=tuple(bases),
    )


def _build_refund(
    withholding: WithholdingSummary, liability: AnnualLiability,
) -> RefundEstimate:
    """Build the federal + state refund from withheld minus liability.

    Args:
        withholding: The summed withholding-to-date.
        liability: The filing-time liability (federal + state layers).

    Returns:
        The :class:`RefundEstimate` (positive = refund, negative = owed).
    """
    # Federal refund adds the refundable ACTC: withheld minus the
    # nonrefundable liability PLUS the refundable Additional Child Tax Credit
    # (T-P5).  For a household whose CTC exceeds its tax, the ACTC IS the
    # refund (the liability floors at zero).
    federal_refund = (
        withholding.total.federal
        - liability.federal.liability
        + liability.federal.refundable_actc
    )
    state_refund = withholding.total.state - liability.state.liability
    return RefundEstimate(
        federal_refund=federal_refund,
        state_refund=state_refund,
        total_refund=federal_refund + state_refund,
    )
