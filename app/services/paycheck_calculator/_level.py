"""
Shekel Budget App -- Paycheck engine: the LEVEL of a job's pay, one year of its paychecks.

**One paycheck is not a month's pay** (step#3129, ruling#7125).  A
deduction taken from two paychecks of a month at most is not taken from the
third of a month that has one, and an allowance paid once a month is on one of
them: so today's paycheck multiplied out to a month read a different salary on
almost every payday, with no change in what the job pays.  What a job pays is a
YEAR of its paychecks, and a month is a twelfth of it.

**This leaf prices nothing.**  :func:`year_at_terms_of` says which paychecks the
year is and what to price them from, and :func:`pay_level` adds the priced ones
up; :meth:`~app.services.income_service.ProfilePaychecks.level` runs the engine
between the two, through the one call of :func:`~._pricing.project_salary` the
app has (``tests/test_arch/test_the_calendar_wide_projection_has_one_spelling
.py``).  It imports :mod:`._breakdown` and :mod:`._stubs`, and nothing in the
package imports it.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import islice

from app.services.pay_calendar import DerivedPeriod, PayCadence

from ._breakdown import PaycheckBreakdown
from ._stubs import Payroll


@dataclass(frozen=True)
class PayLevel:
    """What a job pays, as a year of its paychecks added up to the cent.

    **Yearly totals and no monthly or per-paycheck figure**, so a reader
    multiplies first, divides once and rounds once.  Three months of a year
    paying ``12,000.10`` is ``12,000.10 x 3 / 12 = 3,000.025``, which rounds
    to ``3,000.03``; a month divided out first and then tripled is
    ``3,000.02499...``, which rounds to ``3,000.02``.

    Attributes:
        annual_net: The year's take-home pay.
        annual_gross: The year's gross.
        cadence: The rhythm the year was priced at, whose count is how many
            paychecks are in it: what a figure per paycheck divides by.
    """

    annual_net: Decimal
    annual_gross: Decimal
    cadence: PayCadence


def year_at_terms_of(
    payroll: Payroll, payday: date,
) -> tuple[Payroll, list[DerivedPeriod]]:
    """Return a year of paychecks at *payday*'s terms: what prices them, and which they are.

    The first N paydays on or after January 1 of the year after *payday*, N
    the rhythm's paychecks a year.

    * **At payday's terms**: the pay, the rhythm, the lines in force and
      their inflation, and the pay stubs dated by then
      (:meth:`~app.services.payroll_basis.PayrollBasis.hold_terms_on`), and
      the tax law of *payday*'s year, so nothing that has not happened yet is
      in the figure.  A pay stub of an earlier year is still priced on its
      own payday's law (ruling **R-SAL77**).
    * **A calendar year from its first payday**: a yearly cap and the Social
      Security limit start again on January 1, so a year read from there
      holds each exactly once, and it is the same year from every day of this
      one.  Next year and not this one, because this one's early paychecks
      were paid at whatever the terms were then.  A line taken every third
      or fourth paycheck, or every second year, is in more paychecks of one
      year than of the next, and moves the figure by that much each January.
    * **N paydays, not every payday of that year**: about one biweekly year
      in eleven holds 27, and a job does not pay more a month in it.

    Args:
        payroll: The job's :class:`~._stubs.Payroll`, on its own terms: they
            are held here, so no caller can price a year on terms not held.
        payday: The payday whose terms are read, one of the calendar's,
            saved or projected past the record.

    Returns:
        ``(held, periods)``: the :class:`~._stubs.Payroll` to price them
        from, and the paychecks, ascending, each past the record.
    """
    held = Payroll(
        payroll.basis.hold_terms_on(payday),
        lambda year: payroll.law(min(year, payday.year)),
    )
    calendar = held.basis.calendar
    opens = date(payday.year + 1, 1, 1)
    # The axis opens on the paycheck COVERING its first day, which December
    # may have paid, so that one is passed over; it runs a year past the one
    # wanted because N paydays can reach past its end (every ten days: 37 of
    # them, up to January 5).
    paydays = (
        period
        for period in calendar.projection_axis(opens, date(opens.year + 1, 12, 31))
        if period.start_date >= opens
    )
    return held, list(islice(paydays, int(calendar.cadence.periods_per_year)))


def pay_level(year: Sequence[PaycheckBreakdown]) -> PayLevel:
    """Return the :class:`PayLevel` a year of priced paychecks adds up to.

    Args:
        year: The paychecks :func:`year_at_terms_of` names, priced from the
            value it hands with them.  Never empty: every rhythm pays at
            least once a year.

    Returns:
        Their net and gross, summed, and the one rhythm they share.
    """
    return PayLevel(
        annual_net=sum((paid.earnings.net_pay for paid in year), Decimal("0")),
        annual_gross=sum((paid.earnings.gross_biweekly for paid in year), Decimal("0")),
        cadence=year[0].period.cadence,
    )
