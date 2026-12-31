"""
Shekel Budget App -- A tax year whose refund cannot be worked out.

**A tax year is whole or it is not answered** (step#7663, ruling#7705).  The
app's records may open inside a year, and the paychecks before them are on a
pay stub's year-to-date column or nowhere.  With neither to say
(:func:`app.services.tax_withholding_service.compute_withholding_to_date`
answers ``None``), :class:`app.services.tax_refund.TaxYears` answers
an :class:`UncoveredTaxYear` in the estimate's place: what is missing,
per job, and what its pay stub does give.  Its own module and its own value,
with no liability, refund or W-2 on it, so no reader can take a figure of a
part of the year for the year's.

No Flask import: plain data in and out.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from app.enums import WithholdingKindEnum
from app.services.paycheck_calculator import (
    latest_stub_of,
    printed_year_pay,
    printed_year_to_date,
    records_gross_and_taxes,
    records_year_to_date,
)

if TYPE_CHECKING:
    from app.models.pay_stub import PayStub


@dataclass(frozen=True)
class PrintedYearToDate:
    """What a pay stub prints for the year so far, its pre-tax deductions missing or not.

    What the Taxes tab can still show of a year it cannot work out (ruling#7705).
    Never a side of an estimate: those are
    :class:`~app.services.tax_withholding_service.WithholdingComponents`, whose
    pay always holds its deductions.

    Attributes:
        wages: The year-to-date Gross Pay.
        pre_tax: The pre-tax deductions' year to date added up, or ``None``
            when the stub does not record them all.
        federal: The federal tax withheld.
        state: The state tax withheld.
        social_security: The Social Security withheld.
        medicare: The Medicare withheld.
    """

    wages: Decimal
    pre_tax: Decimal | None
    federal: Decimal
    state: Decimal
    social_security: Decimal
    medicare: Decimal


@dataclass(frozen=True)
class UncoveredJob:
    """One job of a year the tab cannot work out: what its latest stub of the year gives.

    Attributes:
        job: The salary profile's name, shown only when more than one is active.
        profile_id: Its id, for the link that enters a stub.
        is_short: Whether it is this job's year that has a paycheck missing.
        stub: Its latest stub of the year used for pricing, or ``None``.
        figures: What that stub prints for the year so far, or ``None`` with
            no stub and for one that does not record its gross and four taxes.
    """

    job: str
    profile_id: int
    is_short: bool
    stub: "PayStub | None"
    figures: PrintedYearToDate | None

    @property
    def stub_lacks_figures(self) -> bool:
        """Whether :attr:`stub` is there and its year to date is not all entered.

        What the tab asks for: the figures this stub lacks, or, when it lacks
        none or there is no stub, a stub.  One that lacks none leaves a year
        short only when the records start after it.
        """
        return self.stub is not None and (
            self.figures is None or self.figures.pre_tax is None
        )


@dataclass(frozen=True)
class UncoveredTaxYear:
    """The answer for a year with a paycheck missing: no refund, and what would give one.

    **A tax year is whole or it is not answered** (step#7663, ruling#7705).  A
    value of its own, with no liability, refund or W-2 on it, so no reader can
    take a figure of a part of the year for the year's.

    Attributes:
        records_start: The first payday the app holds; paychecks before it are
            on a stub or nowhere.  ``None`` when it holds none.
        jobs: Every active job, in the profiles' order.
    """

    records_start: date | None
    jobs: tuple[UncoveredJob, ...]

    def is_before_records(self, year: int) -> bool:
        """Whether the app holds no payday of *year*, so nothing entered could answer it.

        A pay stub is entered on a payday the app holds.

        Args:
            year: The tax year this answers for.
        """
        return self.records_start is None or self.records_start.year > year


def uncovered_year(
    year: int, records_start: date | None, job_years: list,
) -> UncoveredTaxYear:
    """Say what each job's stubs of *year* give, for a year with a paycheck missing.

    A job that is short is asked for its latest stub of the year: filled in,
    it starts the year at the least left to estimate.  One that is not is
    shown from the stub its year is measured from.

    Args:
        year: The tax year.
        records_start: The first payday the app holds, or ``None``.
        job_years: ``(profile, its WithholdingToDate or None)`` for each active
            salary profile, at least one of them ``None``.
    """
    jobs = []
    for profile, wtd in job_years:
        stub = latest_stub_of(profile.pay_stubs, year) if wtd is None else wtd.measured_from
        jobs.append(UncoveredJob(
            job=profile.name, profile_id=profile.id, is_short=wtd is None,
            stub=stub, figures=_printed_to_date(stub),
        ))
    return UncoveredTaxYear(records_start=records_start, jobs=tuple(jobs))


def _printed_to_date(stub: "PayStub | None") -> PrintedYearToDate | None:
    """Return the year to date *stub* prints, or ``None`` when it lacks its gross or a tax."""
    if stub is None or not records_gross_and_taxes(stub):
        return None
    taxes = printed_year_to_date(stub)
    return PrintedYearToDate(
        wages=stub.ytd_gross,
        pre_tax=printed_year_pay(stub).pre_tax if records_year_to_date(stub) else None,
        federal=taxes[WithholdingKindEnum.FEDERAL_INCOME],
        state=taxes[WithholdingKindEnum.STATE_INCOME],
        social_security=taxes[WithholdingKindEnum.SOCIAL_SECURITY],
        medicare=taxes[WithholdingKindEnum.MEDICARE],
    )
