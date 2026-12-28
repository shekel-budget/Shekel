"""
Shekel Budget App -- Unit Tests for Pension Calculator

Tests the pension benefit calculation: years of service, the months of
service, the highest-paid run of them, and the pay each is counted at.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.services.pension_calculator import (
    ServiceMonth,
    calculate_benefit,
    _calculate_years_of_service,
    _compute_high_salary_average,
    _service_months,
    ZERO,
)
from app.utils.dates import add_months
from tests._test_helpers import biweekly_window, payroll_basis


# ── Fake Objects ─────────────────────────────────────────────────


class FakeRaise:
    """A raise-shaped value carrying exactly what the walk reads.

    **It has no raise type ID, and the absence is the point** (plan step
    salary:S3-c, ruling R-SAL11).  It carried a ``raise_type_id`` resolved
    through the ref cache while the projection discriminated cola-type
    raises from merit and custom ones to decide which the merit horizon
    stopped.  Nothing discriminates now -- every raise stops at its own
    stored ``terminal_year`` -- so a type on this double would assert a
    distinction the producer can no longer make, which is how a test starts
    describing a rule that is not there.

    *It carries a type's display NAME since plan step salary:X-av-3a*, which
    projects the salary path through the paycheck engine's walk: that walk
    reads a raise set as :class:`~app.services.salary_raises.RaiseTerms`
    values, and ``RaiseTerms.of`` copies ``raise_type_name`` for the pay
    banner's label.  Nothing on the salary path reads it.
    """

    def __init__(self, percentage=None, flat_amount=None,
                 effective_date=date(2026, 3, 1),
                 is_recurring=False, terminal_year=None):
        """A raise of *percentage* or *flat_amount*, starting on *effective_date*."""
        self.percentage = Decimal(str(percentage)) if percentage else None
        self.flat_amount = Decimal(str(flat_amount)) if flat_amount else None
        #: The day the raise starts (plan step salary step#3048).
        self.effective_date = effective_date
        self.is_recurring = is_recurring
        #: The last year this raise is believed to happen, ``None`` for
        #: indefinitely.  Read directly by ``salary_raises._applications``.
        self.terminal_year = terminal_year
        #: Display only: the banner's label (see the class docstring).
        self.raise_type_name = "merit"


#: The payday every fake pay list below is recorded from: one biweekly
#: paycheck before 2026-01-02, so it precedes the first landing of every raise
#: in this module (the earliest here 2026-01-01).  An entry REPLACES every
#: forecast raise landing on or before the first day its paycheck pays for
#: (ruling#3091, amending R-SAL59), 2025-11-30 for this one, so an entry
#: dated after a raise's landing would hold that raise rather than exercise it.
_ENTRY_PAYDAY = date(2025, 12, 19)


@dataclass(frozen=True)
class FakePayEntry:
    """A pay entry carrying exactly what the walk reads: its payday and its pay."""

    payday: date
    amount: Decimal


class FakeProfile:
    """A salary profile carrying exactly what the pension's months of service read.

    A PAY LIST (plan step salary:X-av-3a): one entry paying *pay* (one
    paycheck's gross) from :data:`_ENTRY_PAYDAY`, and any *later* entries, each
    a ``(payday, pay)``; raised by *raises*.  Its ``user_id`` owns the calendar
    ``payroll_basis`` derives for it; no user row has that id, and nothing here
    reads one.
    """

    def __init__(self, pay, raises, *, later=(), user_id=1):
        """Pay *pay* from the first payday, and each figure in *later* from its own."""
        self.user_id = user_id
        self.pay_entries = [
            FakePayEntry(payday, Decimal(amount))
            for payday, amount in ((_ENTRY_PAYDAY, pay), *later)
        ]
        self.raises = raises
        #: The job's pay periods end six days before payday (ruling#3096),
        #: as every profile the suite builds states.
        self.period_end_days_before_payday = 6


def _job(pay, raises=(), *, later=(), every=14):
    """The pay walk of a job paid *pay* from :data:`_ENTRY_PAYDAY`, *every* so many days."""
    return payroll_basis(
        FakeProfile(pay, list(raises), later=later), biweekly_window(_ENTRY_PAYDAY, 1),
        cadence_days=every,
    )


def _december_pay(pay, raises, start_year, end_year):
    """``(year, yearly pay)`` over each December, for a job paid *pay* a paycheck.

    December is after every landing in this module but those a case names, so
    each figure is the walk's pay with that year's raises in it, times 26
    paychecks (ruling R-SAL59: the yearly figure is pay x paychecks a year,
    never divided back out), each raise step rounded to the cent as a stub
    prints it (ruling R-SAL60).
    """
    basis = _job(pay, raises)
    return [
        (year, basis.yearly_pay_over(date(year, 12, 1), date(year, 12, 31)))
        for year in range(start_year, end_year + 1)
    ]


def _months(*yearly_pay):
    """Months of service in a row from January 2040, one for each figure given."""
    return [
        ServiceMonth(
            add_months(date(2040, 1, 1), index),
            add_months(date(2040, 1, 1), index + 1) - timedelta(days=1),
            Decimal(pay),
        )
        for index, pay in enumerate(yearly_pay)
    ]


# ── Tests ────────────────────────────────────────────────────────


class TestCalculateBenefit:
    """The benefit: multiplier x years of service x the plan's highest average."""

    def test_basic_benefit(self):
        """A flat job: the average is its yearly pay.

        3,200.00 x 26 = 83,200.00.  2018-07-01 to 2043-07-01 is 9,131 days
        / 365.25 = 24.999... -> 25.00 years.
        0.0185 x 25.00 x 83,200.00 = 38,480.00 a year; / 12 = 3,206.666...
        """
        result = calculate_benefit(
            benefit_multiplier=Decimal("0.0185"),
            consecutive_high_years=4,
            hire_date=date(2018, 7, 1),
            planned_retirement_date=date(2043, 7, 1),
            basis=_job("3200.00"),
        )
        assert result.years_of_service == Decimal("25.00")
        assert result.high_salary_average == Decimal("83200.00")
        assert result.annual_benefit == Decimal("38480.00")
        assert result.monthly_benefit == Decimal("3206.67")

    def test_a_job_paid_weekly_is_averaged_at_52_paychecks_a_year(self):
        """$1,000.00 a week and 10% from Thursday 2027-04-15, one high year to May 1.

        1,000.00 x 52 = 52,000.00 for eleven months, and April's 22 weekdays
        are 10 at that and 12 at 1,100.00 x 52 = 57,200.00:
        1,206,400.00 / 22 = 54,836.3636...  626,836.3636... / 12 =
        52,236.363... -> 52,236.36.
        """
        result = calculate_benefit(
            benefit_multiplier=Decimal("0.0185"),
            consecutive_high_years=1,
            hire_date=date(2016, 6, 1),
            planned_retirement_date=date(2027, 5, 1),
            basis=_job("1000.00", [
                FakeRaise(percentage="0.10", effective_date=date(2027, 4, 15)),
            ], every=7),
        )
        assert result.high_months[0].yearly_pay == Decimal("52000.00")
        assert result.high_salary_average == Decimal("52236.36")

    def test_only_pay_earned_before_the_retirement_date_is_averaged(self):
        """The last 48 months before a June retirement, and no raise after it.

        step#7110's own case.  $4,000.00 a paycheck and 3% each July 1 from
        2042, retiring 2046-06-01.  Each step to the cent, x 26:

          to June 2042   4,000.00 -> 104,000.00
          July 2042      4,120.00 -> 107,120.00
          July 2043      4,243.60 -> 110,333.60
          July 2044      4,370.91 -> 113,643.66
          July 2045      4,502.04 -> 117,053.04
          July 2046      4,637.10 -> 120,564.60, after he has left

        June 2042 through May 2046 is one month at the first, twelve at each
        of the next three and eleven at the fifth:
          104,000.00 + 1,285,440.00 + 1,324,003.20 + 1,363,723.92
          + 1,287,583.44 = 5,364,750.56; / 48 = 111,765.636... -> 111,765.64

        Whole calendar years at their December pay, 2043 to 2046, read
        115,398.73: the figure this must not be.  2016-06-01 to 2046-06-01 is
        10,957 days / 365.25 -> 30.00 years, so
        0.0185 x 30.00 x 111,765.64 = 62,029.930... a year, / 12 = 5,169.16.

        The raise of July 2046 is in the walk and moves nothing: ending the
        raises in 2045 answers the same to the cent.
        """
        for last_year in (None, 2045):
            result = calculate_benefit(
                benefit_multiplier=Decimal("0.0185"),
                consecutive_high_years=4,
                hire_date=date(2016, 6, 1),
                planned_retirement_date=date(2046, 6, 1),
                basis=_job("4000.00", [FakeRaise(
                    percentage="0.03", effective_date=date(2042, 7, 1),
                    is_recurring=True, terminal_year=last_year,
                )]),
            )
            assert len(result.high_months) == 48
            assert result.high_months[0].first == date(2042, 6, 1)
            assert result.high_months[-1].last == date(2046, 5, 31)
            assert result.high_salary_average == Decimal("111765.64")
            assert result.years_of_service == Decimal("30.00")
            assert result.annual_benefit == Decimal("62029.93")
            assert result.monthly_benefit == Decimal("5169.16")

    def test_a_month_a_raise_starts_inside_counts_each_weekday_at_its_pay(self):
        """5% from Thursday 2027-04-15, retiring 2027-05-01, one high year.

        April's 22 weekdays are 10 before the 15th at 52,000.00 a year and 12
        from it at 54,600.00: 1,175,200.00 / 22 = 53,418.1818..., which no
        month rounds.  The twelve months are eleven at 52,000.00 and April:
        625,418.1818... / 12 = 52,118.181... -> 52,118.18.
        """
        basis = _job("2000.00", [
            FakeRaise(percentage="0.05", effective_date=date(2027, 4, 15)),
        ])
        assert basis.yearly_pay_over(
            date(2027, 4, 1), date(2027, 4, 30),
        ) == Decimal("1175200.00") / 22

        result = calculate_benefit(
            benefit_multiplier=Decimal("0.0185"),
            consecutive_high_years=1,
            hire_date=date(2016, 6, 1),
            planned_retirement_date=date(2027, 5, 1),
            basis=basis,
        )
        assert result.high_salary_average == Decimal("52118.18")

    def test_the_highest_months_may_be_earlier_than_the_last(self):
        """A pay cut: the run averaged ends before it, the latest that does.

        $3,000.00 a paycheck, then $2,000.00 recorded from Friday 2027-06-04.
        That paycheck pays 2027-05-16 through 05-29, two weeks ending six days
        before it, so May 2027 is part at the new pay and April is the last
        month wholly at the old.  One high year: May 2026 through April 2027
        at 3,000.00 x 26 = 78,000.00.
        """
        result = calculate_benefit(
            benefit_multiplier=Decimal("0.0185"),
            consecutive_high_years=1,
            hire_date=date(2016, 6, 1),
            planned_retirement_date=date(2030, 6, 1),
            basis=_job("3000.00", later=[(date(2027, 6, 4), "2000.00")]),
        )
        assert result.high_salary_average == Decimal("78000.00")
        assert result.high_months[0].first == date(2026, 5, 1)
        assert result.high_months[-1].last == date(2027, 4, 30)

    def test_service_before_the_first_recorded_pay_is_counted_at_it(self):
        """Hired in 2016, pay recorded from the end of 2025, retiring 2026-12-01.

        $2,000.00 a paycheck and 10% from 2026-07-01.  The 48 months are
        December 2022 through November 2026: 43 at 52,000.00, the 36 before
        2025-11-30 at the first entry's pay (ruling R-SAL59), and 5 at
        57,200.00.  (2,236,000.00 + 286,000.00) / 48 = 52,541.666...
        """
        result = calculate_benefit(
            benefit_multiplier=Decimal("0.0185"),
            consecutive_high_years=4,
            hire_date=date(2016, 6, 1),
            planned_retirement_date=date(2026, 12, 1),
            basis=_job("2000.00", [
                FakeRaise(percentage="0.10", effective_date=date(2026, 7, 1)),
            ]),
        )
        assert result.high_months[0].first == date(2022, 12, 1)
        assert result.high_salary_average == Decimal("52541.67")

    def test_very_short_service(self):
        """Five months of service: all five are averaged.

        days = (2026-06-01 - 2026-01-01) = 151
        years = (151 / 365.25).quantize(0.01) = 0.41
        average = 3,076.92 x 26 = 79,999.92 (January through May)
        annual = 0.0185 * 0.41 * 79,999.92 = 606.799... -> 606.80
        monthly = 606.80 / 12 = 50.57
        """
        result = calculate_benefit(
            benefit_multiplier=Decimal("0.0185"),
            consecutive_high_years=4,
            hire_date=date(2026, 1, 1),
            planned_retirement_date=date(2026, 6, 1),
            basis=_job("3076.92"),
        )
        assert len(result.high_months) == 5
        assert result.years_of_service == Decimal("0.41")
        assert result.high_salary_average == Decimal("79999.92")
        assert result.annual_benefit == Decimal("606.80")
        assert result.monthly_benefit == Decimal("50.57")

    @pytest.mark.parametrize("retires", [date(2026, 7, 5), date(2026, 6, 1)])
    def test_no_whole_month_of_service_is_no_benefit(self, retires):
        """Hired 2026-06-10: gone in 25 days, or a date before the hire date."""
        result = calculate_benefit(
            benefit_multiplier=Decimal("0.0185"),
            consecutive_high_years=4,
            hire_date=date(2026, 6, 10),
            planned_retirement_date=retires,
            basis=_job("3076.92"),
        )
        assert not result.high_months
        assert result.high_salary_average == ZERO
        assert result.annual_benefit == ZERO
        assert result.monthly_benefit == ZERO


class TestServiceMonths:
    """Months are counted back from the retirement date, whole ones only."""

    def test_months_end_the_day_before_the_date_and_leave_no_gap(self):
        """Retiring on the 31st: each month steps from the date, short ones clamped.

        2027-03-31 back to a hire on 2026-12-15: 02-28, 01-31 and 12-31 begin
        the three whole months, and 12-15 to 12-30 is in none.
        """
        months = _service_months(
            date(2026, 12, 15), date(2027, 3, 31), _job("2000.00"),
        )
        assert [(month.first, month.last) for month in months] == [
            (date(2026, 12, 31), date(2027, 1, 30)),
            (date(2027, 1, 31), date(2027, 2, 27)),
            (date(2027, 2, 28), date(2027, 3, 30)),
        ]

    def test_a_month_beginning_on_the_hire_date_is_whole(self):
        """Hired 2026-01-15, retiring 2026-03-15: two months; hired a day later, one."""
        basis = _job("2000.00")
        retires = date(2026, 3, 15)
        assert len(_service_months(date(2026, 1, 15), retires, basis)) == 2
        assert len(_service_months(date(2026, 1, 16), retires, basis)) == 1


class TestYearsOfService:
    """The years between being hired and retiring."""

    def test_exact_years(self):
        """2000-01-01 to 2025-01-01 is ``25.00`` years."""
        result = _calculate_years_of_service(date(2000, 1, 1), date(2025, 1, 1))
        assert result == Decimal("25.00")

    def test_zero_service(self):
        """Retiring on the day of hire is no service."""
        result = _calculate_years_of_service(date(2026, 1, 1), date(2026, 1, 1))
        assert result == ZERO

    def test_negative_service(self):
        """Retiring before the day of hire is no service, never a negative count."""
        result = _calculate_years_of_service(date(2026, 1, 1), date(2025, 1, 1))
        assert result == ZERO

    def test_none_dates(self):
        """With either day unknown there is no service."""
        assert _calculate_years_of_service(None, date(2040, 1, 1)) == ZERO
        assert _calculate_years_of_service(date(2020, 1, 1), None) == ZERO


class TestHighSalaryAverage:
    """The highest-paid run of months in a row, and its average."""

    def test_highest_at_end(self):
        """The best two of a rising four are the last: (80,000 + 90,000) / 2."""
        months = _months("60000", "70000", "80000", "90000")
        avg, run = _compute_high_salary_average(months, 2)
        assert avg == Decimal("85000.00")
        assert run == months[2:]

    def test_highest_in_the_middle(self):
        """(80,000 + 90,000 + 85,000) / 3 = 85,000, with lower pay on both sides."""
        months = _months("60000", "70000", "80000", "90000", "85000", "50000")
        avg, run = _compute_high_salary_average(months, 3)
        assert avg == Decimal("85000.00")
        assert run == months[2:5]

    def test_fewer_months_than_the_run_averages_them_all(self):
        """Two months for a run of 48: (80,000 + 85,000) / 2 = 82,500."""
        months = _months("80000", "85000")
        assert _compute_high_salary_average(months, 48) == (
            Decimal("82500.00"), months,
        )

    def test_of_equal_runs_the_latest_is_named(self):
        """Flat pay: every run averages the same, and the last one is his last months."""
        months = _months("80000", "80000", "80000")
        avg, run = _compute_high_salary_average(months, 2)
        assert avg == Decimal("80000.00")
        assert run == months[1:]

    def test_runs_a_fraction_of_a_cent_apart_are_told_apart(self):
        """50,000.004 beats 50,000.003, though both average to 50,000.00."""
        months = _months("50000.004", "50000.003")
        avg, run = _compute_high_salary_average(months, 1)
        assert avg == Decimal("50000.00")
        assert run == months[:1]


class TestTheYearlyPayAMonthIsCountedAt:
    """The yearly pay a month of service is counted at, year after year.

    Read over each December (:func:`_december_pay`), so each figure is the
    pay in force once that year's raises have landed.  The pay is one
    paycheck's, ``round-half-up(yearly / 26)``, so each yearly figure is the
    pay-times-count product (ruling R-SAL59) with each raise step rounded to
    the cent (ruling R-SAL60).
    """

    def test_no_raises(self):
        """No raise: every year is the entry's pay times 26.

        $80,000 a year is 3,076.92 a paycheck (80,000 / 26 = 3,076.923...);
        3,076.92 x 26 = 79,999.92.
        """
        result = _december_pay("3076.92", [], 2026, 2028)
        assert len(result) == 3
        for _year, salary in result:
            assert salary == Decimal("79999.92")

    def test_with_recurring_raise(self):
        """Recurring 3% raise with no end year compounds each year.

        Each year is read over December, so the March application always
        applies.  From 3,076.92 a paycheck, one cent-rounded step per
        year:
        2026: 3,076.92 x 1.03 = 3,169.2276 -> 3,169.23; x 26 = 82,399.98
        2027: 3,169.23 x 1.03 = 3,264.3069 -> 3,264.31; x 26 = 84,872.06
        2028: 3,264.31 x 1.03 = 3,362.2393 -> 3,362.24; x 26 = 87,418.24
        """
        raises = [
            FakeRaise(percentage="0.03", effective_date=date(2026, 3, 1),
                      is_recurring=True),
        ]
        result = _december_pay("3076.92", raises, 2026, 2028)
        # 3,169.23 x 26
        assert result[0][1] == Decimal("82399.98"), (
            f"2026 salary: expected 82399.98, got {result[0][1]}"
        )
        # 3,264.31 x 26
        assert result[1][1] == Decimal("84872.06"), (
            f"2027 salary: expected 84872.06, got {result[1][1]}"
        )
        # 3,362.24 x 26
        assert result[2][1] == Decimal("87418.24"), (
            f"2028 salary: expected 87418.24, got {result[2][1]}"
        )

    def test_recurring_raise_highest_years_near_retirement(self):
        """A raise with no end year extrapolates to retirement.

        A 2.5% recurring raise believed indefinitely from 2026 to 2046, on
        3,461.54 a paycheck ($90,000 / 26), makes the last 48 months the
        highest, which is the run the average must then be of.
        """
        raises = [
            FakeRaise(percentage="0.025", effective_date=date(2026, 1, 1),
                      is_recurring=True),
        ]
        result = calculate_benefit(
            benefit_multiplier=Decimal("0.0185"),
            consecutive_high_years=4,
            hire_date=date(2006, 6, 1),
            planned_retirement_date=date(2046, 6, 1),
            basis=_job("3461.54", raises),
        )
        # The highest 48 months in a row are the last 48.
        assert result.high_months[0].first == date(2042, 6, 1)
        assert result.high_months[-1].last == date(2046, 5, 31)


class TestTheEndYearOnEachRaise:
    """How long each raise is believed, read off the raise (**R-SAL11**).

    **Translated from ``TestMeritHorizon`` at plan step salary:S3-c**, which
    reproduced that class's walk to the cent; **re-stated on the pay list's
    walk at plan step salary:X-av-3a**, where the stored fact became one
    paycheck (3,846.15 for $100,000 / 26) and each raise step rounds to the
    cent (ruling R-SAL60), so every figure below is the walk's per-paycheck
    pay in December times 26 and each case lists its steps.  The rules are
    unchanged: an end year stops a raise, no end year compounds, a raise is
    never pulled before its start, applications walk in date order.

    Each year is read over December (:func:`_december_pay`), so the month a
    raise lands in never keeps it out of its own year.
    """

    def test_a_raise_with_an_end_year_stops_while_one_without_continues(self):
        """Two 10% raises, one ending 2028 and one believed indefinitely.

        3,846.15 a paycheck; both recurring from 2026, one effective January
        and ending 2028, the other effective July with no end year.  Each
        step x 1.10, rounded to the cent:
          2026-01 4,230.77   2026-07 4,653.85  -> 2026: x 26 = 121,000.10
          2027-01 5,119.24   2027-07 5,631.16
          2028-01 6,194.28   2028-07 6,813.71  -> 2028: x 26 = 177,156.46
        After 2028 the ended raise contributes nothing further and only the
        July one compounds:
          2029-07 7,495.08  -> 2029: x 26 = 194,872.08  (NOT 8,244.59 x 26 =
                               214,359.34, which is both-continue)
          2030-07 8,244.59   2031-07 9,069.05 -> 2031: x 26 = 235,795.30
        """
        raises = [
            FakeRaise(percentage="0.10", effective_date=date(2026, 1, 1),
                      is_recurring=True,
                      terminal_year=2028),
            FakeRaise(percentage="0.10", effective_date=date(2026, 7, 1),
                      is_recurring=True),
        ]
        result = dict(_december_pay("3846.15", raises, 2026, 2031))
        # 4,653.85 x 26 (both raises applied once)
        assert result[2026] == Decimal("121000.10")
        # 6,813.71 x 26 (both raises still applying)
        assert result[2028] == Decimal("177156.46")
        # 7,495.08 x 26 (the ended raise contributes nothing)
        assert result[2029] == Decimal("194872.08")
        # 9,069.05 x 26
        assert result[2031] == Decimal("235795.30")

    def test_a_raise_with_no_end_year_compounds_uninterrupted(self):
        """A raise believed indefinitely drops and repeats no occurrence.

        3,846.15 a paycheck; 10% (July) recurring from 2026 with no end
        year, one step a year:
          2026: 4,230.77 x 26 = 110,000.02
          2027: 4,653.85
          2028: 5,119.24 x 26 = 133,100.24
          2029: 5,631.16 x 26 = 146,410.16
          2030: 6,194.28 x 26 = 161,051.28
        """
        raises = [
            FakeRaise(percentage="0.10", effective_date=date(2026, 7, 1),
                      is_recurring=True),
        ]
        result = dict(_december_pay("3846.15", raises, 2026, 2030))
        assert result[2026] == Decimal("110000.02")   # 4,230.77 x 26
        assert result[2028] == Decimal("133100.24")   # 5,119.24 x 26
        assert result[2029] == Decimal("146410.16")   # 5,631.16 x 26
        assert result[2030] == Decimal("161051.28")   # 6,194.28 x 26

    def test_a_month_is_the_pay_in_force_over_it_never_a_paycheck(self):
        """5% from Monday 2026-11-30: December pays 2,100.00 x 26 = 54,600.00.

        task#3100: a month of service is counted at the pay in force on its
        days times the paychecks a year
        (:meth:`~app.services.payroll_basis.PayrollBasis.pay_rate_on`).  The
        paycheck dated nearest it, 12-04, pays 11-15..11-28, every day before
        the raise, so its base and its rate are both 2,000.00, and either
        times 26, 52,000.00, would miss a raise in force all December.
        """
        raises = [FakeRaise(percentage="0.05", effective_date=date(2026, 11, 30))]
        assert _december_pay("2000.00", raises, 2026, 2026) == [
            (2026, Decimal("54600.00")),
        ]

    def test_the_salary_plateaus_after_the_only_raises_end_year(self):
        """One 10% raise ending 2028, and nothing else moves the salary.

        3,846.15 a paycheck; recurring from 2026, ending 2028:
          2026: 4,230.77 x 26 = 110,000.02
          2027: 4,653.85
          2028: 5,119.24 x 26 = 133,100.24
          2029: 133,100.24 (nothing applies)
          2030: 133,100.24 (nothing applies)
        """
        raises = [
            FakeRaise(percentage="0.10", effective_date=date(2026, 1, 1),
                      is_recurring=True,
                      terminal_year=2028),
        ]
        result = dict(_december_pay("3846.15", raises, 2026, 2030))
        assert result[2026] == Decimal("110000.02")   # 4,230.77 x 26
        assert result[2028] == Decimal("133100.24")   # 5,119.24 x 26
        assert result[2029] == Decimal("133100.24")   # plateau
        assert result[2030] == Decimal("133100.24")   # plateau

    def test_a_future_scheduled_raise_is_not_pulled_before_its_start(self):
        """A raise effective 2031 first applies in ITS year, never earlier (H1).

        3,846.15 a paycheck; a 10% recurring raise effective 2031, no end
        year:
          2026-2030: 3,846.15 x 26 = 99,999.90  (it does not exist yet)
          2031: 4,230.77 x 26 = 110,000.02  (first application)
          2032: 4,653.85 x 26 = 121,000.10

        H1 was the defect this guards: the merit horizon plan step S3-c
        deleted expressed itself by RE-ANCHORING a raise's effective year past
        a cutoff so a second compounding pass counted only the occurrences
        beyond it, and a plain reset pulled this 2031 raise back to 2029.  It
        needed a ``max(own, anchor)`` floor to stop that.  Nothing has moved
        an effective year since plan step salary:S3-a, so the floor has no
        subject; the case is kept because a future implementation could
        reintroduce one.
        """
        raises = [
            FakeRaise(percentage="0.10", effective_date=date(2031, 7, 1),
                      is_recurring=True),
        ]
        result = dict(_december_pay("3846.15", raises, 2026, 2032))
        assert result[2028] == Decimal("99999.90")   # not live yet
        assert result[2029] == Decimal("99999.90")   # NOT pulled to 2029 (H1)
        assert result[2030] == Decimal("99999.90")
        assert result[2031] == Decimal("110000.02")  # 4,230.77 x 26
        assert result[2032] == Decimal("121000.10")  # 4,653.85 x 26

    def test_mixed_flat_and_percentage_raises_walk_chronologically(self):
        """Flat and percentage raises compound in the order the money arrives.

        3,846.15 a paycheck; a flat $1,000-a-year recurring raise (1,000 / 26
        = 38.4615... a paycheck, ruling R-SAL65) + a 10% recurring one, both
        effective January 2026 and neither ending.  The walk applies each
        APPLICATION on the date it lands, flat before percentage within a
        date (M-01), each step rounded to the cent:

          2026: 3,884.61, then x 1.10 = 4,273.07 -> x 26 = 111,099.82
          2027: 4,311.53, then x 1.10 = 4,742.68 -> x 26 = 123,309.68
          2028: 4,781.14, then x 1.10 = 5,259.25 -> x 26 = 136,740.50
          2029: 5,297.71, then x 1.10 = 5,827.48 -> x 26 = 151,514.48
          2030: 5,865.94, then x 1.10 = 6,452.53 -> x 26 = 167,765.78

        The two VALUE pins are what this grades: a walk grouping each raise's
        run (every flat step before every percentage one) answers 5,272.80
        (137,092.80) at 2028 and 6,503.97 (169,103.22) at 2030, computed by
        hand -- off by 352.30 and 1,337.44.

        **It used to assert an INVARIANCE as well**, running the same
        raises at ``merit_horizon_years`` 10 and 2 and asserting the two
        answered identically -- which graded that a recurring cola was not
        given a terminal year.  Plan step salary:S3-c deleted the parameter
        and the type test with it, so both calls became the same call and
        the assertion became a tautology.  It is dropped rather than
        rewritten: the direction it half-covered -- that a raise WITH an end
        year really stops -- is graded by
        ``test_a_raise_with_an_end_year_stops_while_one_without_continues``
        and ``test_the_salary_plateaus_after_the_only_raises_end_year``,
        each of which a no-op end year fails.
        """
        raises = [
            FakeRaise(flat_amount="1000", effective_date=date(2026, 1, 1),
                      is_recurring=True),
            FakeRaise(percentage="0.10", effective_date=date(2026, 1, 1),
                      is_recurring=True),
        ]
        result = dict(_december_pay("3846.15", raises, 2026, 2030))
        # Third year of the walk above: 5,259.25 x 26.
        assert result[2028] == Decimal("136740.50")
        # Fifth year of the walk above: 6,452.53 x 26.
        assert result[2030] == Decimal("167765.78")

    def test_a_one_time_raise_dated_late_now_actually_happens(self):
        """A late one-time raise is not dropped.

        **Plan step salary:S3-c's behaviour change**, and measurement 3 of
        ruling **R-SAL11** is the defect it names.  Under the deleted merit
        horizon every one-time raise was handed the global cutoff as its
        terminal year, so a promotion the owner had recorded for a year past
        it applied ZERO times and the projection silently never showed it.
        A one-time raise carries no end year at all
        (``ck_salary_raises_terminal_year_only_on_a_recurring_raise``), so a
        recorded raise happens.

        Three runs against the same 3% January recurring raise on 3,846.15 a
        paycheck, asked at 2035; the one-time raises are $2,000 a year, which
        is 2,000 / 26 = 76.923... a paycheck:

          the recurring raise alone      -> 5,168.91 x 26 = 134,391.66
          + one-time $2,000 in May 2028  -> 5,263.51 x 26 = 136,851.26
                                            (4,202.79 + 76.92... = 4,279.71
                                            in May 2028, then seven more 3%)
          + one-time $2,000 in May 2035  -> 5,245.83 x 26 = 136,391.58
                                            (5,168.91 + 76.92... = 5,245.83,
                                            after that year's January step)

        The 2028 one fell inside the old cutoff of 2031, and it is kept here
        as the control: a build that dropped every one-time raise, or one that
        applied the late one twice, fails one of the three.
        """
        recurring = FakeRaise(percentage="0.03", effective_date=date(2026, 1, 1),
                              is_recurring=True)
        within = FakeRaise(flat_amount="2000", effective_date=date(2028, 5, 1),
                           is_recurring=False)
        late = FakeRaise(flat_amount="2000", effective_date=date(2035, 5, 1),
                         is_recurring=False)
        pay = "3846.15"
        alone = dict(_december_pay(pay, [recurring], 2026, 2035))
        with_within = dict(_december_pay(pay, [recurring, within], 2026, 2035))
        with_late = dict(_december_pay(pay, [recurring, late], 2026, 2035))

        # Ten cent-rounded 3% steps from 3,846.15: 5,168.91 x 26.
        assert alone[2035] == Decimal("134391.66")
        # It lands in May 2035, after that year's January application, and
        # nothing follows it: 5,245.83 x 26.
        assert with_late[2035] == Decimal("136391.58")
        assert with_late[2035] > alone[2035]
        # Seven later 3% applications compound it, which is why it answers
        # more than the late one: 5,263.51 x 26.
        assert with_within[2035] == Decimal("136851.26")
        assert with_within[2035] > with_late[2035]

    def test_an_ended_raise_does_not_compound_later_flat_dollars(self):
        """A raise that stopped in 2031 must not grow 2040's flat money.

        The regression that parked the first attempt at plan step S4.  A
        recurring flat $1,500-a-year raise (1,500 / 26 = 57.6923... a
        paycheck, which rounds each step to +57.69) with no end year and a
        recurring 4% one ending 2031, on 3,846.15 a paycheck.  Each January
        through 2031 adds the flat step then the 4% one (flat first on one
        date, M-01), reaching 5,264.56 in 2031.  Once the 4% raise ends,
        each later year may only add the flat step -- its multiplier has no
        claim on money that arrives after it stopped:

          2031: 5,264.56 x 26 = 136,878.56
          2032: 5,322.25 x 26 = 138,378.50   (+57.69 a paycheck, 1,499.94)
          2033: 5,379.94 x 26 = 139,878.44   (+57.69 a paycheck, 1,499.94)
          2040: 5,783.77 x 26 = 150,378.02   (+57.69 seven more times)

        The attempt applied the ended raise to those additions, because it
        removed the two-phase split while the walk still grouped applications
        by raise.  On the yearly engine it answered ``155,001.58`` at 2040
        against the ``150,379.34`` then asserted -- **+4,622.24** -- and
        1,040.43 of the gap was already present at 2031, so the divergence
        was never purely post-cutoff.  It reads correctly here only because
        the walk orders by date, so this case pins BOTH rules at once.
        """
        flat = FakeRaise(flat_amount="1500", effective_date=date(2026, 1, 1),
                         is_recurring=True)
        ending = FakeRaise(percentage="0.04", effective_date=date(2026, 1, 1),
                           is_recurring=True,
                           terminal_year=2031)
        result = dict(_december_pay("3846.15", [flat, ending], 2026, 2040))
        assert result[2031] == Decimal("136878.56")
        assert result[2032] == Decimal("138378.50")
        assert result[2033] == Decimal("139878.44")
        assert result[2040] == Decimal("150378.02")
        # Stated as the increment, because that is the defect's shape:
        # the flat step alone, 57.69 x 26.
        assert result[2032] - result[2031] == Decimal("1499.94")
        assert result[2033] - result[2032] == Decimal("1499.94")

    def test_real_shaped_pair_one_ending_and_one_not(self):
        """3% July raise with no end year + 2.5% January one ending 2031.

        3,846.15 a paycheck; both recurring from 2026; projected
        2026..2035.  The 2.5% raise applies six times (each January
        2026..2031); the 3% one is never believed to stop and applies each
        July.  Each step rounded to the cent, independently of the producer:

          2026: 3,942.30 (Jan), 4,060.57 (Jul) -> x 26 = 105,574.82
          2031: 5,170.76 (Jan), 5,325.88 (Jul) -> x 26 = 138,472.88
                (its last year)
          2032: 5,485.66 (Jul only)           -> x 26 = 142,627.16
          2033: 5,650.23                      -> x 26 = 146,905.98
          2035: 5,994.33                      -> x 26 = 155,852.58

        **The oracle is absolute, not relative.**  This test used to assert
        ``result[2032] == round_money(result[2031] * 1.03)`` -- it read a
        year back out of the producer and re-compounded it, and an oracle
        built from the value under test cannot catch an error that moves
        both years together.
        """
        raises = [
            FakeRaise(percentage="0.03", effective_date=date(2026, 7, 1),
                      is_recurring=True),
            FakeRaise(percentage="0.025", effective_date=date(2026, 1, 1),
                      is_recurring=True,
                      terminal_year=2031),
        ]
        result = dict(_december_pay("3846.15", raises, 2026, 2035))
        # 4,060.57 x 26 (both apply)
        assert result[2026] == Decimal("105574.82")
        # Its last believed year: six of each.  5,325.88 x 26.
        assert result[2031] == Decimal("138472.88")
        # Past it the 2.5% raise STOPS while the 3% one continues.
        assert result[2032] == Decimal("142627.16")
        assert result[2033] == Decimal("146905.98")
        assert result[2035] == Decimal("155852.58")
        # And it is genuinely stopped: had it kept applying, 2032 would walk
        # 5,325.88 x 1.025 = 5,459.03 (Jan), then x 1.03 = 5,622.80 (Jul),
        # and 5,622.80 x 26 = 146,192.80, which is strictly more.
        assert result[2032] < Decimal("146192.80")
