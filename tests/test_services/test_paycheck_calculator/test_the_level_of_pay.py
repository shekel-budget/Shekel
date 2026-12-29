"""What a job pays, as a year of its paychecks at one paycheck's terms (step#3129, ruling#7125).

:func:`~app.services.paycheck_calculator.year_at_terms_of` names the first N paychecks of the next
calendar year and holds the asked paycheck's terms over them, and
:func:`~app.services.paycheck_calculator.pay_level` adds them up; a month of pay is a twelfth.
Every case asserts the YEAR's total, to the cent, and states the month it makes.

**The job** (:func:`~._helpers.job_basis`): $2,000.00 every 14 days from Friday 2026-01-02, so 26
paychecks and $52,000.00 a year, on no tax law unless a case names one.  2027 holds 27 of its
paydays, 2027-01-01 to 12-31, and two months of three: January and July.  Every figure is made up,
worked by hand from the terms, and no date is read from a clock.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.enums import BusinessDayShiftEnum
from app.services.pay_rhythm import Era, Monthly, Rhythm
from app.services.paycheck_calculator import (
    calculate_paycheck,
    pay_level,
    project_salary,
    year_at_terms_of,
)
from tests._tax_configs import hand_built_law, payroll_on
from tests.test_services._paycheck_stand_ins import FakeDeduction, FakeFicaRules, FakeRaise

from ._helpers import (
    JOB_OPENS,
    fixed_days_era,
    job_basis,
    job_calendar,
    twelve_rule,
    twenty_four_rule,
)


def _law(year, fica=None):
    """*year*'s law: no income tax, and *fica*'s Social Security and Medicare or none."""
    return hand_built_law(year, bracket_set=None, state_config=None, fica_config=fica)


def _priced_level(payroll, payday):
    """The level at *payday*'s terms, priced as ``ProfilePaychecks.level`` prices it."""
    return pay_level(project_salary(*year_at_terms_of(payroll, payday)))


def _level(basis, payday, fica=None):
    """The level at *payday*'s terms, on the law of its own year alone.

    Only *payday*'s own year is handed a law, so a level reading the year it
    prices, the next one, is refused rather than answered.
    """
    return _priced_level(payroll_on(basis, {payday.year: _law(payday.year, fica)}), payday)


def _one_paycheck(basis, payday):
    """What *payday*'s own paycheck takes home, on no tax."""
    return calculate_paycheck(
        payroll_on(basis, {payday.year: _law(payday.year)}),
        basis.calendar.span_containing(payday),
    ).earnings.net_pay


def _twice_a_month(amount="120.00", **kwargs):
    """A line taken from two paychecks of a month at most, from the job's first."""
    return FakeDeduction(amount=amount, recurrence_rule=twenty_four_rule(JOB_OPENS), **kwargs)


class TestItReadsTheSameEveryDay:
    """The figure is the job's, whichever paycheck is today's."""

    def test_every_payday_of_a_year_answers_one_figure(self):
        """$120.00 taken twice a month: 52,000.00 - 24 x 120.00 = $49,120.00, $4,093.33 a month.

        Asked at each of the 26 paydays of 2026.  The paycheck itself is
        $1,880.00, or $2,000.00 where it is a month's third, as 2026-07-31's
        is: times 26 / 12 those are $4,073.33 and $4,333.33 a month, which
        is the figure this replaced.
        """
        basis = job_basis(lines=[_twice_a_month()])
        paydays = [JOB_OPENS + timedelta(days=14 * step) for step in range(26)]
        assert paydays[-1] == date(2026, 12, 18)
        assert {_one_paycheck(basis, payday) for payday in paydays} == {
            Decimal("1880.00"), Decimal("2000.00"),
        }
        assert {_level(basis, payday).annual_net for payday in paydays} == {
            Decimal("49120.00"),
        }

    def test_a_year_of_27_paydays_counts_26(self):
        """Asked in 2026 it prices 2027, which holds 27 paydays; asked in 2027, 2028's 26."""
        basis = job_basis(lines=[_twice_a_month()])
        in_2027 = [
            payday for step in range(26, 80)
            if (payday := JOB_OPENS + timedelta(days=14 * step)).year == 2027
        ]
        assert len(in_2027) == 27
        assert _level(basis, date(2026, 12, 18)).annual_net == Decimal("49120.00")
        assert {_level(basis, payday).annual_net for payday in in_2027} == {
            Decimal("49120.00"),
        }

    def test_the_year_opens_on_its_first_payday_not_on_decembers_last(self):
        """Paid every 14 days from Tuesday 2026-01-13, with $120.00 taken twice a month.

        2027's first payday is 01-12, and 2026-12-29's paycheck covers New
        Year's Day.  12-29 is December 2026's third payday, and the year's
        last, 2027-12-28, is that December's second: a year opened on 12-29
        and ended a paycheck early would take the $120.00 23 times,
        $49,240.00.
        """
        opens = date(2026, 1, 13)
        basis = job_basis(
            lines=[FakeDeduction(amount="120.00", recurrence_rule=twenty_four_rule(opens))],
            calendar=job_calendar(paydays=(opens,), eras=(fixed_days_era(opens, 14),)),
        )
        covering = basis.calendar.span_containing(date(2027, 1, 1))
        assert covering.start_date == date(2026, 12, 29)
        assert _level(basis, date(2026, 12, 15)).annual_net == Decimal("49120.00")

    def test_an_allowance_paid_once_a_month_is_twelve_of_them(self):
        """And $45.00 on each month's first paycheck: 49,120.00 + 12 x 45.00 = $49,660.00.

        $4,138.33 a month.  July 2026's three paychecks are its first, second
        and third, and each answers it.  The gross is 52,000.00 + 540.00 =
        $52,540.00: an allowance is pay, and a deduction takes nothing off it.
        """
        basis = job_basis(lines=[
            _twice_a_month(),
            FakeDeduction(
                amount="45.00", recurrence_rule=twelve_rule(date(2026, 1, 1)),
                paycheck_line_kind="taxable_earning",
            ),
        ])
        for payday in (date(2026, 7, 3), date(2026, 7, 17), date(2026, 7, 31)):
            level = _level(basis, payday)
            assert level.annual_net == Decimal("49660.00"), payday
            assert level.annual_gross == Decimal("52540.00"), payday

    @pytest.mark.parametrize("payday", [date(2026, 1, 16), date(2026, 12, 18)])
    def test_a_yearly_cap_is_taken_once(self, payday):
        """$500.00 a paycheck to $6,000.00 a year: 52,000.00 - 6,000.00 = $46,000.00.

        $3,833.33 a month in January, when it is being taken, and in
        December, when this year's $6,000.00 went by March.
        """
        basis = job_basis(lines=[FakeDeduction(amount="500.00", annual_cap="6000.00")])
        assert _level(basis, payday).annual_net == Decimal("46000.00")

    @pytest.mark.parametrize("payday", [date(2026, 1, 16), date(2026, 11, 20)])
    def test_the_social_security_limit_is_met_once(self, payday):
        """$5,000.00 a paycheck, 6.2% to $100,000.00 and 1.45% on all of it.

        130,000.00 - 6,200.00 - 1,885.00 = $121,915.00, $10,159.58 a month,
        in January and in November, when this year's limit is met.
        """
        fica = FakeFicaRules(ss_wage_base="100000")
        level = _level(job_basis(pay="5000.00"), payday, fica)
        assert level.annual_net == Decimal("121915.00")
        assert level.annual_gross == Decimal("130000.00")


class TestItMovesWhenThePayDoes:
    """A raise, a line and a rhythm each move it on the paycheck they reach, and not before."""

    def test_a_raise_moves_it_from_the_paycheck_it_starts_in(self):
        """5% from Wednesday 2027-03-03 and 10% from 2027-07-01, paid from Thursday 2026-03-26.

        52,000.00 at 02-25, whose last paid day is 02-19.  03-11 pays
        02-20..03-05, the raise inside it, and answers the new pay: 2,100.00 x
        26 = $54,600.00, $4,550.00 a month.  Its own $2,030.00 paycheck,
        seven days of old pay and three of new, would make $52,780.00.  07-15 is the first whose
        last paid day, 07-09, has the second: 2,310.00 x 26 = $60,060.00.
        """
        calendar = job_calendar(
            paydays=(date(2026, 3, 26),), eras=(fixed_days_era(date(2026, 3, 26), 14),),
        )
        basis = job_basis(calendar=calendar, raises=[
            FakeRaise("0.05", effective_date=date(2027, 3, 3)),
            FakeRaise("0.10", effective_date=date(2027, 7, 1)),
        ])
        assert _one_paycheck(basis, date(2027, 3, 11)) == Decimal("2030.00")
        for payday, annual in (
            (date(2027, 2, 25), "52000.00"),
            (date(2027, 3, 11), "54600.00"),
            (date(2027, 3, 25), "54600.00"),
            (date(2027, 7, 1), "54600.00"),
            (date(2027, 7, 15), "60060.00"),
        ):
            assert _level(basis, payday).annual_net == Decimal(annual), payday

    def test_pay_recorded_from_a_payday_moves_it_on_that_payday(self):
        """$2,300.00 recorded from 2027-01-29: 52,000.00 at 01-15, and 59,800.00 at 01-29."""
        basis = job_basis(entries=[(date(2027, 1, 29), "2300.00")])
        assert _level(basis, date(2027, 1, 15)).annual_net == Decimal("52000.00")
        assert _level(basis, date(2027, 1, 29)).annual_net == Decimal("59800.00")

    def test_a_deduction_moves_it_when_it_starts_and_when_it_ends(self):
        """$120.00 twice a month to 2026-12-31, and $200.00 a paycheck from 2027-02-12.

        49,120.00 at 12-18, the first's last paycheck; 52,000.00 at
        2027-01-01 and 01-29, with neither; 52,000.00 - 26 x 200.00 =
        $46,800.00 at 02-12, the second's first.
        """
        ending = _twice_a_month()
        ending.recurrence_rule.end_date = date(2026, 12, 31)
        starting = FakeDeduction(
            amount="200.00", recurrence_rule=twenty_four_rule(date(2027, 2, 12)),
        )
        starting.recurrence_rule.max_per_month = None
        basis = job_basis(lines=[ending, starting])
        for payday, annual in (
            (date(2026, 12, 18), "49120.00"),
            (date(2027, 1, 1), "52000.00"),
            (date(2027, 1, 29), "52000.00"),
            (date(2027, 2, 12), "46800.00"),
        ):
            assert _level(basis, payday).annual_net == Decimal(annual), payday

    def test_a_deduction_replaced_moves_it_once_by_the_difference(self):
        """$620.00 twice a month to 2027-01-31, and $640.00 in its place from 02-01.

        52,000.00 - 24 x 620.00 = $37,120.00, $3,093.33 a month, through
        01-29, January's third paycheck, which takes neither; 52,000.00 - 24 x
        640.00 = $36,640.00, $3,053.33, from 02-12.  With neither counted at
        01-29 the month would read $4,333.33 for two weeks.
        """
        ending = _twice_a_month("620.00")
        ending.recurrence_rule.end_date = date(2027, 1, 31)
        starting = FakeDeduction(
            amount="640.00", recurrence_rule=twenty_four_rule(date(2027, 2, 1)),
        )
        basis = job_basis(lines=[ending, starting])
        assert _one_paycheck(basis, date(2027, 1, 29)) == Decimal("2000.00")
        for payday, annual in (
            (date(2027, 1, 15), "37120.00"),
            (date(2027, 1, 29), "37120.00"),
            (date(2027, 2, 12), "36640.00"),
            (date(2027, 2, 26), "36640.00"),
        ):
            assert _level(basis, payday).annual_net == Decimal(annual), payday

    def test_a_bonus_paid_once_never_moves_it(self):
        """$1,000.00 on 2026-12-18 alone: that paycheck pays $3,000.00 and the year $52,000.00."""
        rule = twenty_four_rule(date(2026, 12, 18))
        rule.max_occurrences = 1
        basis = job_basis(lines=[FakeDeduction(
            amount="1000.00", recurrence_rule=rule, paycheck_line_kind="taxable_earning",
        )])
        assert _one_paycheck(basis, date(2026, 12, 18)) == Decimal("3000.00")
        assert _level(basis, date(2026, 12, 18)).annual_net == Decimal("52000.00")

    def test_a_deduction_that_rises_each_january_moves_it_then(self):
        """$100.00 a paycheck rising 10% each January.

        52,000.00 - 26 x 100.00 = $49,400.00 through 2026, though the year
        priced is 2027; 52,000.00 - 26 x 110.00 = $49,140.00 from 2027-01-01,
        $4,095.00 a month.
        """
        basis = job_basis(lines=[FakeDeduction(
            amount="100.00", inflation_enabled=True, inflation_rate="0.10",
            inflation_effective_month=1,
        )])
        assert _level(basis, date(2026, 7, 17)).annual_net == Decimal("49400.00")
        assert _level(basis, date(2027, 1, 1)).annual_net == Decimal("49140.00")

    def test_a_new_rhythm_moves_it_and_its_count_on_its_first_paycheck(self):
        """Weekly from Friday 2026-09-11, $1,000.00 a week, with $50.00 a paycheck.

        26 x (2,000.00 - 50.00) = $50,700.00 at 08-28, $4,225.00 a month; 52
        x (1,000.00 - 50.00) = $49,400.00 at 09-11, $4,116.67 a month.
        """
        basis = job_basis(
            lines=[FakeDeduction(amount="50.00")],
            calendar=job_calendar(
                eras=(fixed_days_era(JOB_OPENS, 14), fixed_days_era(date(2026, 9, 11), 7)),
            ),
        )
        before = _level(basis, date(2026, 8, 28))
        assert before.annual_net == Decimal("50700.00")
        assert before.cadence.periods_per_year == Decimal("26")
        weekly = _level(basis, date(2026, 9, 11))
        assert weekly.annual_net == Decimal("49400.00")
        assert weekly.cadence.periods_per_year == Decimal("52")

    def test_a_years_law_moves_it_on_that_years_first_paycheck(self):
        """6.2% Social Security in 2026 and 7.2% in 2027, with 1.45% Medicare.

        26 x (2,000.00 - 124.00 - 29.00) = $48,022.00 through 2026, though
        the year priced is 2027; 26 x (2,000.00 - 144.00 - 29.00) =
        $47,502.00 from 2027-01-01.  $4,001.83 and $3,958.50 a month.
        """
        payroll = payroll_on(job_basis(), {
            2026: _law(2026, FakeFicaRules()),
            2027: _law(2027, FakeFicaRules(ss_rate="0.072")),
        })
        assert _priced_level(payroll, date(2026, 12, 18)).annual_net == Decimal("48022.00")
        assert _priced_level(payroll, date(2027, 1, 1)).annual_net == Decimal("47502.00")


def test_a_monthly_job_pays_twelve():
    """$1,000.00 on the 1st of each month: 12 paychecks, $12,000.00 a year."""
    opens = date(2026, 1, 1)
    monthly = Era(effective_from=opens, rhythm=Rhythm(Monthly(1), BusinessDayShiftEnum.NONE))
    level = _level(
        job_basis(pay="1000.00", calendar=job_calendar(paydays=(opens,), eras=(monthly,))),
        date(2026, 5, 1),
    )
    assert level.annual_net == Decimal("12000.00")
    assert level.cadence.periods_per_year == Decimal("12")
