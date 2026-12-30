"""Goals and debt-to-income read a year of pay, so no payday moves them (step#3129, ruling#7125).

Graded through the page's own producers over real rows.  ``seed_periods`` saves ten paydays
every 14 days from Friday 2026-01-02, the last on 2026-05-08.  January's third payday is
2026-01-30 and July's is 2026-07-31, past the saved schedule; a line taken twice a month skips
both.  Every figure is made up, and no tax is withheld.
"""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

import pytest

from app import ref_cache
from app.enums import GoalModeEnum, IncomeUnitEnum, PaycheckLineKindEnum
from app.extensions import db
from app.models.savings_goal import SavingsGoal
from app.services import savings_dashboard_service
from app.services.balance_at import BalanceContext
from tests._test_helpers import (
    NO_TAX_LAW,
    make_flat_paycheck_line,
    make_line_cadence_rule,
    make_salary_profile,
)

from ._helpers import _create_small_loan

#: The payday before a third paycheck, the third, and the next month's first:
#: once inside the saved schedule and once past it.
_AROUND_A_THIRD_PAYCHECK = [
    date(2026, 1, 16), date(2026, 1, 30), date(2026, 2, 13),
    date(2026, 7, 17), date(2026, 7, 31), date(2026, 8, 14),
]


@pytest.fixture(autouse=True)
def _no_tax(tax_law):
    """Every paycheck is its pay and its lines, so each figure is worked by hand."""
    tax_law(NO_TAX_LAW)


def _job(seed_user, *, pay="2000.00", line=None, name="Main Job"):
    """A job paying *pay* a paycheck, with a $120.00 line of kind *line* taken twice a month."""
    profile = make_salary_profile(seed_user, db.session, name=name, pay=Decimal(pay))
    if line is not None:
        make_line_cadence_rule(
            make_flat_paycheck_line(profile, "Twice a month", "120.00", line), 24,
        )
    db.session.commit()


def _goal(seed_user, unit, multiplier="3.00", **said):
    """A goal of *multiplier* of *unit* of salary, on the seed owner's checking account."""
    db.session.add(SavingsGoal(
        user_id=seed_user["user"].id,
        account_id=seed_user["account"].id,
        name=f"Goal in {unit.name.lower()}",
        goal_mode_id=ref_cache.goal_mode_id(GoalModeEnum.INCOME_RELATIVE),
        income_unit_id=ref_cache.income_unit_id(unit),
        income_multiplier=Decimal(multiplier),
        is_active=True,
        **said,
    ))
    db.session.commit()


def _targets(seed_user, day):
    """Each goal's target as the savings page and the dashboard's track read it on *day*.

    Both producers are asked, over a pass of their own as two pages are, and
    must agree.
    """
    user_id = seed_user["user"].id
    page = savings_dashboard_service.compute_dashboard_data(
        BalanceContext.build(user_id, as_of=day),
    )["goal_data"]
    track = savings_dashboard_service.compute_goal_progress(
        BalanceContext.build(user_id, as_of=day),
    )
    targets = [goal.resolved_target for goal in page]
    assert [goal.resolved_target for goal in track] == targets
    assert all(goal.has_salary_data for goal in page)
    return targets


@pytest.mark.usefixtures("seed_periods")
class TestAGoalHoldsAcrossAThirdPaycheck:
    """$2,000.00 every two weeks with $120.00 before tax twice a month.

    A year is 52,000.00 - 24 x 120.00 = $49,120.00.
    """

    @pytest.mark.parametrize("day", _AROUND_A_THIRD_PAYCHECK)
    def test_three_months_and_three_paychecks(self, seed_user, day):
        """49,120.00 / 4 = $12,280.00, and 3 x 49,120.00 / 26 = $5,667.69, on every day.

        Read from the current paycheck, three months were 3 x 1,880.00 x 26 /
        12 = $12,220.00 and, on the third paycheck, $13,000.00; three
        paychecks $5,640.00 and $6,000.00.
        """
        _job(seed_user, line=PaycheckLineKindEnum.PRE_TAX_DEDUCTION)
        _goal(seed_user, IncomeUnitEnum.MONTHS)
        _goal(seed_user, IncomeUnitEnum.PAYCHECKS, takes_the_rest=False)

        assert sorted(_targets(seed_user, day)) == [Decimal("5667.69"), Decimal("12280.00")]

    def test_two_jobs_are_added_up(self, seed_user):
        """A second job of $1,000.00 with no lines: (49,120.00 + 26,000.00) / 4 = $18,780.00."""
        _job(seed_user, line=PaycheckLineKindEnum.PRE_TAX_DEDUCTION)
        _job(seed_user, pay="1000.00", name="Second Job")
        _goal(seed_user, IncomeUnitEnum.MONTHS)

        assert _targets(seed_user, date(2026, 1, 30)) == [Decimal("18780.00")]

    def test_before_the_first_payday_it_is_the_first_paychecks_year(self, seed_user):
        """On 2025-12-20, thirteen days before the first payday: $12,280.00.

        The page read no salary there, and a $0.00 target, where the
        Recurring page already read the first paycheck (ruling R-SAL79).
        """
        _job(seed_user, line=PaycheckLineKindEnum.PRE_TAX_DEDUCTION)
        _goal(seed_user, IncomeUnitEnum.MONTHS)

        assert _targets(seed_user, date(2025, 12, 20)) == [Decimal("12280.00")]


@pytest.mark.usefixtures("seed_periods")
class TestDebtToIncomeHoldsAcrossAThirdPaycheck:
    """$2,000.00 every two weeks with a $120.00 taxed allowance twice a month.

    A year's gross is 52,000.00 + 24 x 120.00 = $54,880.00, $4,573.33 a month.
    """

    @pytest.mark.parametrize("day", _AROUND_A_THIRD_PAYCHECK)
    def test_the_denominator(self, seed_user, day):
        """The debt payments over $4,573.33 on every day.

        Read from the current paycheck it was 2,120.00 x 26 / 12 = $4,593.33,
        and $4,333.33 on the third.  The loan is a made-up $500,000.00 over
        two years, so the ratio is several hundred percent and its one decimal
        tells the three apart.
        """
        _job(seed_user, line=PaycheckLineKindEnum.TAXABLE_EARNING)
        _create_small_loan(seed_user, db.session, principal=Decimal("500000.00"))
        db.session.commit()

        summary = savings_dashboard_service.compute_debt_summary(
            BalanceContext.build(seed_user["user"].id, as_of=day),
        )

        def ratio_over(gross_monthly):
            return (
                summary.total_monthly_payments / Decimal(gross_monthly) * Decimal("100")
            ).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)

        assert summary.dti.ratio == ratio_over("4573.33")
        assert len({ratio_over(g) for g in ("4573.33", "4593.33", "4333.33")}) == 3
