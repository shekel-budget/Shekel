"""
Shekel Budget App -- Pension Calculator Service

Pure function service that calculates defined-benefit pension income
based on years of service, the highest-paid months of service, and a
benefit multiplier.

All functions are pure (no DB access) -- data is passed in as arguments.
"""

import logging
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from app.services.payroll_basis import PayrollBasis
from app.utils.dates import MONTHS_PER_YEAR, add_months, months_between
from app.utils.money import round_money

logger = logging.getLogger(__name__)

ZERO = Decimal("0")
TWO_PLACES = Decimal("0.01")


@dataclass(frozen=True)
class ServiceMonth:
    """One whole month of service, and what the job paid a year over it.

    Attributes:
        first: The month's first day.
        last: Its last day.
        yearly_pay: The job's yearly pay over the month's weekdays
            (:meth:`~app.services.payroll_basis.PayrollBasis.yearly_pay_over`),
            unrounded.
    """

    first: date
    last: date
    yearly_pay: Decimal


@dataclass
class PensionBenefit:
    """Result of a pension benefit calculation.

    Attributes:
        years_of_service: Hire date to retirement date, in years.
        high_salary_average: The yearly pay of :attr:`high_months`, averaged.
        annual_benefit: The multiplier times the two above.
        monthly_benefit: A twelfth of it.
        high_months: The run of months averaged, oldest first; empty for a
            service of no whole month.
    """
    years_of_service: Decimal
    high_salary_average: Decimal
    annual_benefit: Decimal
    monthly_benefit: Decimal
    high_months: list[ServiceMonth] = field(default_factory=list)


def calculate_benefit(
    benefit_multiplier: Decimal,
    consecutive_high_years: int,
    hire_date: date,
    planned_retirement_date: date,
    basis: PayrollBasis,
) -> PensionBenefit:
    """Calculate the projected pension benefit.

    The benefit a year is::

        multiplier x years of service x highest average yearly pay

    **The average is the plan's own** (step#7110): over the months of service
    in a row, twelve for each of *consecutive_high_years*, that pay the most.
    20 NCAC 02C .1204 defines the statute's "four consecutive calendar years"
    as "a number of calendar months of creditable service equal to 12 times
    the number of years".  It was calendar years until then, each counted
    whole at its December 1 pay, so the year he retired in held a raise from
    after he had left and every year before it counted a July raise from
    January.

    Args:
        benefit_multiplier: The plan's fraction per year of service (0.0185
            for 1.85%).
        consecutive_high_years: How many years the average is over.
        hire_date: The day service begins.
        planned_retirement_date: The day it has ended: its last day is the
            day before.
        basis: The job's pay walk, under the raises to project.

    Returns:
        The :class:`PensionBenefit`; all zero for a service of no whole month.
    """
    benefit_multiplier = Decimal(str(benefit_multiplier))
    years_of_service = _calculate_years_of_service(hire_date, planned_retirement_date)
    high_avg, high_months = _compute_high_salary_average(
        _service_months(hire_date, planned_retirement_date, basis),
        consecutive_high_years * MONTHS_PER_YEAR,
    )
    annual_benefit = round_money(
        benefit_multiplier * years_of_service * high_avg
    )
    return PensionBenefit(
        years_of_service=years_of_service,
        high_salary_average=high_avg,
        annual_benefit=annual_benefit,
        monthly_benefit=round_money(annual_benefit / 12),
        high_months=high_months,
    )


def _service_months(
    hire_date: date, retirement_date: date, basis: PayrollBasis,
) -> list[ServiceMonth]:
    """Return every whole month of service, each with its yearly pay, oldest first.

    Months are counted BACK from the retirement date, so the last one ends the
    day before it whatever day of the month that is; for a date on the 1st they
    are calendar months.  Each is stepped from the date itself, since a step
    from a clamped month end would keep the shorter day.  Days between the
    hire date and the first whole month are in no month.

    Pay before the job's first recorded entry is that entry's (ruling
    **R-SAL59**), so service from before the app was used is counted.

    Args:
        hire_date: The day service begins.
        retirement_date: The day it has ended.
        basis: The job's pay walk.

    Returns:
        The months, oldest first; empty when no whole month lies between the
        two dates.
    """
    months = []
    end = retirement_date
    for back in range(1, months_between(hire_date, retirement_date) + 1):
        first = add_months(retirement_date, -back)
        if first < hire_date:
            break
        last = end - timedelta(days=1)
        months.append(ServiceMonth(first, last, basis.yearly_pay_over(first, last)))
        end = first
    months.reverse()
    return months


def _calculate_years_of_service(hire_date, retirement_date):
    """Calculate years of service as a Decimal."""
    if not hire_date or not retirement_date:
        return ZERO
    delta_days = (retirement_date - hire_date).days
    if delta_days < 0:
        return ZERO
    return (Decimal(str(delta_days)) / Decimal("365.25")).quantize(
        TWO_PLACES, rounding=ROUND_HALF_UP
    )


def _compute_high_salary_average(
    months: list[ServiceMonth], run_length: int,
) -> tuple[Decimal, list[ServiceMonth]]:
    """Find the run of months in a row with the highest average yearly pay.

    Of runs that pay the same, the LATEST, since the plan's handbook has the
    highest-paid years normally be the last ones.  Runs are compared by
    their exact totals, and the average is rounded once.

    Args:
        months: The months of service, oldest first.
        run_length: How many months to average; all of them when there are
            fewer.

    Returns:
        ``(average, run)``: the average to the cent and the months it is of,
        oldest first; ``(0, [])`` for no months.
    """
    size = min(run_length, len(months))
    if size == 0:
        return ZERO, []
    runs = [months[start:start + size] for start in range(len(months) - size + 1)]
    totals = [sum((month.yearly_pay for month in run), ZERO) for run in runs]
    best = max(range(len(runs)), key=lambda start: (totals[start], start))
    return round_money(totals[best] / size), runs[best]
