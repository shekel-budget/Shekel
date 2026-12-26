"""Savings goal service tests: what a goal is aiming at, and how often its owner is paid."""

from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import GoalModeEnum, IncomeUnitEnum
from app.services.paycheck_calculator import PayLevel
from app.services.savings_goal_service import (
    GoalTargetSpec,
    calculate_savings_metrics,
    resolve_goal_target,
)

from ._helpers import _BIWEEKLY, _WEEKLY, _paying


# ── TestResolveGoalTarget ──────────────────────────────────────


class TestResolveGoalTarget:
    """Tests for resolve_goal_target() -- the income-relative target resolver.

    All tests use ref_cache IDs (not hardcoded integers) for goal modes
    and income units.  Hand-calculated expected values are documented
    in comments.
    """

    def test_resolve_fixed_goal(self):
        """Fixed goal returns target_amount directly, unmodified."""
        fixed_id = ref_cache.goal_mode_id(GoalModeEnum.FIXED)
        result = resolve_goal_target(
            GoalTargetSpec(
                goal_mode_id=fixed_id,
                target_amount=Decimal("5000.00"),
                income_unit_id=None,
                income_multiplier=None,
            ),
            _paying("2000.00", _BIWEEKLY),
        )
        assert result == Decimal("5000.00")

    def test_resolve_fixed_goal_null_target_defensive(self):
        """Fixed goal with target_amount=None returns Decimal("0.00").

        This is a defensive case -- schema validation should prevent
        None target_amount for fixed goals, but the function must not
        crash if it reaches here.
        """
        fixed_id = ref_cache.goal_mode_id(GoalModeEnum.FIXED)
        result = resolve_goal_target(
            GoalTargetSpec(
                goal_mode_id=fixed_id,
                target_amount=None,
                income_unit_id=None,
                income_multiplier=None,
            ),
            _paying("2000.00", _BIWEEKLY),
        )
        assert result == Decimal("0.00")

    def test_resolve_income_relative_paychecks(self):
        """3 paychecks at $2,000/paycheck = $6,000.00.

        Hand-calculation: 3 * 2000 = 6000.
        """
        ir_id = ref_cache.goal_mode_id(GoalModeEnum.INCOME_RELATIVE)
        paychecks_id = ref_cache.income_unit_id(IncomeUnitEnum.PAYCHECKS)
        result = resolve_goal_target(
            GoalTargetSpec(
                goal_mode_id=ir_id,
                target_amount=None,
                income_unit_id=paychecks_id,
                income_multiplier=Decimal("3.00"),
            ),
            _paying("2000.00", _BIWEEKLY),
        )
        assert result == Decimal("6000.00")

    def test_resolve_income_relative_months(self):
        """3 months at $2,000/paycheck = exactly $13,000.00.

        Hand-calculation:
            monthly_net = 2000 * 26 / 12 = 4333.333...
            target = 3 * 4333.333... = 13000.00 (exact)

        This MUST be $13,000.00, NOT $12,999.99.  Premature
        quantization of the intermediate monthly_net would yield
        3 * 4333.33 = 12999.99.
        """
        ir_id = ref_cache.goal_mode_id(GoalModeEnum.INCOME_RELATIVE)
        months_id = ref_cache.income_unit_id(IncomeUnitEnum.MONTHS)
        result = resolve_goal_target(
            GoalTargetSpec(
                goal_mode_id=ir_id,
                target_amount=None,
                income_unit_id=months_id,
                income_multiplier=Decimal("3.00"),
            ),
            _paying("2000.00", _BIWEEKLY),
        )
        assert result == Decimal("13000.00"), (
            f"Expected exactly $13,000.00 but got {result} -- "
            "check for premature quantization of intermediate results"
        )

    def test_resolve_months_odd_net_pay(self):
        """3 months at $1,234.56/paycheck = $8,024.64.

        Hand-calculation:
            1234.56 * 26 = 32098.56
            32098.56 / 12 = 2674.88
            2674.88 * 3 = 8024.64
        """
        ir_id = ref_cache.goal_mode_id(GoalModeEnum.INCOME_RELATIVE)
        months_id = ref_cache.income_unit_id(IncomeUnitEnum.MONTHS)
        result = resolve_goal_target(
            GoalTargetSpec(
                goal_mode_id=ir_id,
                target_amount=None,
                income_unit_id=months_id,
                income_multiplier=Decimal("3.00"),
            ),
            _paying("1234.56", _BIWEEKLY),
        )
        assert result == Decimal("8024.64")

    def test_resolve_fractional_multiplier(self):
        """0.5 paychecks at $2,000/paycheck = $1,000.00.

        Hand-calculation: 0.5 * 2000 = 1000.
        """
        ir_id = ref_cache.goal_mode_id(GoalModeEnum.INCOME_RELATIVE)
        paychecks_id = ref_cache.income_unit_id(IncomeUnitEnum.PAYCHECKS)
        result = resolve_goal_target(
            GoalTargetSpec(
                goal_mode_id=ir_id,
                target_amount=None,
                income_unit_id=paychecks_id,
                income_multiplier=Decimal("0.50"),
            ),
            _paying("2000.00", _BIWEEKLY),
        )
        assert result == Decimal("1000.00")

    def test_resolve_no_salary_returns_zero(self):
        """A salary that comes to nothing is a $0.00 target."""
        ir_id = ref_cache.goal_mode_id(GoalModeEnum.INCOME_RELATIVE)
        paychecks_id = ref_cache.income_unit_id(IncomeUnitEnum.PAYCHECKS)
        result = resolve_goal_target(
            GoalTargetSpec(
                goal_mode_id=ir_id,
                target_amount=None,
                income_unit_id=paychecks_id,
                income_multiplier=Decimal("3.00"),
            ),
            _paying("0.00", _BIWEEKLY),
        )
        assert result == Decimal("0.00")

    def test_resolve_income_relative_missing_fields_raises(self):
        """Income-relative mode with None income_unit_id raises ValueError."""
        ir_id = ref_cache.goal_mode_id(GoalModeEnum.INCOME_RELATIVE)
        with pytest.raises(ValueError, match="income_unit_id"):
            resolve_goal_target(
                GoalTargetSpec(
                    goal_mode_id=ir_id,
                    target_amount=None,
                    income_unit_id=None,
                    income_multiplier=Decimal("3.00"),
                ),
                _paying("2000.00", _BIWEEKLY),
            )

    def test_resolve_income_relative_missing_multiplier_raises(self):
        """Income-relative mode with None income_multiplier raises ValueError."""
        ir_id = ref_cache.goal_mode_id(GoalModeEnum.INCOME_RELATIVE)
        paychecks_id = ref_cache.income_unit_id(IncomeUnitEnum.PAYCHECKS)
        with pytest.raises(ValueError, match="income_multiplier"):
            resolve_goal_target(
                GoalTargetSpec(
                    goal_mode_id=ir_id,
                    target_amount=None,
                    income_unit_id=paychecks_id,
                    income_multiplier=None,
                ),
                _paying("2000.00", _BIWEEKLY),
            )

    def test_resolve_returns_decimal_type(self):
        """Return type is Decimal, never float."""
        ir_id = ref_cache.goal_mode_id(GoalModeEnum.INCOME_RELATIVE)
        paychecks_id = ref_cache.income_unit_id(IncomeUnitEnum.PAYCHECKS)
        result = resolve_goal_target(
            GoalTargetSpec(
                goal_mode_id=ir_id,
                target_amount=None,
                income_unit_id=paychecks_id,
                income_multiplier=Decimal("3.00"),
            ),
            _paying("2000.00", _BIWEEKLY),
        )
        assert isinstance(result, Decimal)

    def test_resolve_six_months_at_3500(self):
        """6 months at $3,500/paycheck = $45,500.00.

        Hand-calculation:
            3500 * 26 = 91000
            91000 / 12 = 7583.333...
            7583.333... * 6 = 45500.00 (exact)
        """
        ir_id = ref_cache.goal_mode_id(GoalModeEnum.INCOME_RELATIVE)
        months_id = ref_cache.income_unit_id(IncomeUnitEnum.MONTHS)
        result = resolve_goal_target(
            GoalTargetSpec(
                goal_mode_id=ir_id,
                target_amount=None,
                income_unit_id=months_id,
                income_multiplier=Decimal("6.00"),
            ),
            _paying("3500.00", _BIWEEKLY),
        )
        assert result == Decimal("45500.00")


# ── TestCadenceIsTheOwners ───────────────────────────────────────


class TestCadenceIsTheOwners:
    """Paycheck-to-month conversions read the OWNER's cadence (R7a-2a).

    Each case pairs a biweekly answer with a weekly one on identical dollars.
    The pair is the control: a single weekly assertion would pass against a
    hardcoded 52 just as it does against the derivation, while the pair can
    only pass if the cadence is genuinely an input.
    """

    def test_months_of_salary_target_doubles_for_a_weekly_owner(self):
        """3 months of salary at $2,000 a paycheck: $26,000 weekly, $13,000 biweekly.

        Hand-computed.  Weekly: 2000 * 52 / 12 = 8666.666... a month, times 3
        = 26,000.00 exactly.  Biweekly: 2000 * 26 / 12 = 4333.333..., times 3
        = 13,000.00 exactly.  Before this step BOTH owners were told $13,000 --
        so the weekly owner's emergency-fund target was half what three months
        of their salary actually is.
        """
        ir_id = ref_cache.goal_mode_id(GoalModeEnum.INCOME_RELATIVE)
        months_id = ref_cache.income_unit_id(IncomeUnitEnum.MONTHS)
        spec = GoalTargetSpec(
            goal_mode_id=ir_id,
            target_amount=None,
            income_unit_id=months_id,
            income_multiplier=Decimal("3.00"),
        )
        weekly = resolve_goal_target(spec, _paying("2000.00", _WEEKLY))
        biweekly = resolve_goal_target(spec, _paying("2000.00", _BIWEEKLY))
        assert weekly == Decimal("26000.00")
        assert biweekly == Decimal("13000.00")

    def test_a_paychecks_target_does_not_move_with_the_cadence(self):
        """3 PAYCHECKS of salary is 3 paychecks however often they arrive.

        The control for the case above: the PAYCHECKS unit never leaves
        paycheck space, so it must be cadence-independent.  Without this, a
        conversion accidentally applied to both units would still pass the
        months test.
        """
        ir_id = ref_cache.goal_mode_id(GoalModeEnum.INCOME_RELATIVE)
        paychecks_id = ref_cache.income_unit_id(IncomeUnitEnum.PAYCHECKS)
        spec = GoalTargetSpec(
            goal_mode_id=ir_id,
            target_amount=None,
            income_unit_id=paychecks_id,
            income_multiplier=Decimal("3.00"),
        )
        assert resolve_goal_target(
            spec, _paying("2000.00", _WEEKLY),
        ) == Decimal("6000.00")
        assert resolve_goal_target(
            spec, _paying("2000.00", _BIWEEKLY),
        ) == Decimal("6000.00")

    def test_a_years_months_and_a_years_paychecks_are_one_target(self):
        """12 months and 26 paychecks of a job whose paychecks are NOT all alike.

        Made-up: $2,000.00 every two weeks with $120.00 taken twice a month
        is 52,000.00 - 24 x 120.00 = $49,120.00 a year.  Twelve months of it
        and 26 paychecks of it are that year; three months are
        49,120.00 / 4 = $12,280.00, and three paychecks 3 x 49,120.00 / 26 =
        $5,667.69 (5,667.6923...), an average paycheck and no actual one.
        """
        salary = PayLevel(
            annual_net=Decimal("49120.00"), annual_gross=Decimal("52000.00"),
            cadence=_BIWEEKLY,
        )
        for unit, count, target in (
            (IncomeUnitEnum.MONTHS, "12.00", "49120.00"),
            (IncomeUnitEnum.PAYCHECKS, "26.00", "49120.00"),
            (IncomeUnitEnum.MONTHS, "3.00", "12280.00"),
            (IncomeUnitEnum.PAYCHECKS, "3.00", "5667.69"),
        ):
            assert self._target(unit, count, salary) == Decimal(target), (unit, count)

    def test_the_year_is_multiplied_before_it_is_divided(self):
        """3 months of a $12,000.10 year: 36,000.30 / 12 = 3,000.025, so $3,000.03.

        A month divided out first is 1,000.008333..., and three of them are
        3,000.02499..., a cent less.
        """
        salary = PayLevel(
            annual_net=Decimal("12000.10"), annual_gross=Decimal("12000.10"),
            cadence=_BIWEEKLY,
        )
        assert self._target(IncomeUnitEnum.MONTHS, "3.00", salary) == Decimal("3000.03")

    @pytest.mark.parametrize("unit", list(IncomeUnitEnum))
    def test_no_salary_is_no_target(self, unit):
        """An owner with no salary configured: $0.00, which the goal's card explains."""
        assert self._target(unit, "3.00", None) == Decimal("0.00")

    @staticmethod
    def _target(unit, count, salary):
        """The target of a goal of *count* of *unit* of *salary*."""
        return resolve_goal_target(
            GoalTargetSpec(
                goal_mode_id=ref_cache.goal_mode_id(GoalModeEnum.INCOME_RELATIVE),
                target_amount=None,
                income_unit_id=ref_cache.income_unit_id(unit),
                income_multiplier=Decimal(count),
            ),
            salary,
        )

    def test_a_fixed_target_does_not_move_with_the_cadence(self):
        """A FIXED goal states dollars, so no cadence can touch it."""
        fixed_id = ref_cache.goal_mode_id(GoalModeEnum.FIXED)
        spec = GoalTargetSpec(
            goal_mode_id=fixed_id,
            target_amount=Decimal("5000.00"),
            income_unit_id=None,
            income_multiplier=None,
        )
        assert resolve_goal_target(
            spec, _paying("2000.00", _WEEKLY),
        ) == Decimal("5000.00")
        assert resolve_goal_target(
            spec, _paying("2000.00", _BIWEEKLY),
        ) == Decimal("5000.00")

    def test_paychecks_covered_doubles_for_a_weekly_owner(self):
        """$12,000 against $2,000/mo covers 6 months: 26 paychecks, or 13.

        Hand-computed: months = 12000 / 2000 = 6.0 for both owners, because a
        month is a month.  Paychecks = 6 * 52 / 12 = 26.0 weekly and
        6 * 26 / 12 = 13.0 biweekly.  The MONTHS figure is the control -- it
        must not move -- and the paychecks figure is the one the cadence owns.
        """
        weekly = calculate_savings_metrics(
            pay_cadence=_WEEKLY,
            savings_balance=Decimal("12000"),
            average_monthly_expenses=Decimal("2000"),
        )
        biweekly = calculate_savings_metrics(
            pay_cadence=_BIWEEKLY,
            savings_balance=Decimal("12000"),
            average_monthly_expenses=Decimal("2000"),
        )
        assert weekly.months_covered == Decimal("6.0")
        assert biweekly.months_covered == Decimal("6.0")
        assert weekly.paychecks_covered == Decimal("26.0")
        assert biweekly.paychecks_covered == Decimal("13.0")
        assert weekly.years_covered == biweekly.years_covered == Decimal("0.5")
