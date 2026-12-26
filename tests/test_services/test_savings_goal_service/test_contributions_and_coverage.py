"""Savings goal service tests: the contribution a goal needs, how long savings last, the paydays
left.
"""

from datetime import date
from decimal import Decimal, InvalidOperation
from types import SimpleNamespace

import pytest

from app.services.savings_goal_service import (
    calculate_required_contribution,
    calculate_savings_metrics,
    count_periods_until,
)

from ._helpers import _BIWEEKLY


# ── TestCalculateRequiredContribution ────────────────────────────


class TestCalculateRequiredContribution:
    """Per-period contribution needed to reach a savings goal."""

    def test_gap_exists_returns_per_period_amount(self):
        """Standard case: divide remaining gap by periods."""
        result = calculate_required_contribution(
            current_balance=Decimal("1000"),
            target_amount=Decimal("2000"),
            remaining_periods=5,
        )
        assert result == Decimal("200.00")

    def test_already_met_returns_zero(self):
        """Balance already exceeds target -- no contribution needed."""
        result = calculate_required_contribution(
            current_balance=Decimal("5000"),
            target_amount=Decimal("3000"),
            remaining_periods=5,
        )
        assert result == Decimal("0.00")

    def test_remaining_periods_zero_returns_none(self):
        """Zero remaining periods -- past due, return None."""
        result = calculate_required_contribution(
            current_balance=Decimal("1000"),
            target_amount=Decimal("2000"),
            remaining_periods=0,
        )
        assert result is None

    def test_remaining_periods_negative_returns_none(self):
        """Negative remaining periods -- past due, return None."""
        result = calculate_required_contribution(
            current_balance=Decimal("1000"),
            target_amount=Decimal("2000"),
            remaining_periods=-1,
        )
        assert result is None

    def test_decimal_precision_round_half_up(self):
        """Repeating decimal is quantized to 2 places with ROUND_HALF_UP."""
        # 100 / 3 = 33.333... → 33.33
        result = calculate_required_contribution(
            current_balance=Decimal("0"),
            target_amount=Decimal("100"),
            remaining_periods=3,
        )
        assert result == Decimal("33.33")


# ── TestCalculateSavingsMetrics ──────────────────────────────────


class TestCalculateSavingsMetrics:
    """How long savings would cover monthly expenses."""

    def test_returns_months_paychecks_years(self):
        """Standard case: $12k balance / $2k expenses."""
        result = calculate_savings_metrics(
            pay_cadence=_BIWEEKLY,
            savings_balance=Decimal("12000"),
            average_monthly_expenses=Decimal("2000"),
        )
        assert result.months_covered == Decimal("6.0")
        assert result.paychecks_covered == Decimal("13.0")
        assert result.years_covered == Decimal("0.5")

    def test_paychecks_formula(self):
        """Paychecks = months * 26 / 12."""
        result = calculate_savings_metrics(
            pay_cadence=_BIWEEKLY,
            savings_balance=Decimal("24000"),
            average_monthly_expenses=Decimal("3000"),
        )
        # months = 8.0, paychecks = 8.0 * 26 / 12 = 17.333... → 17.3
        assert result.months_covered == Decimal("8.0")
        assert result.paychecks_covered == Decimal("17.3")

    def test_years_formula(self):
        """Years = months / 12."""
        result = calculate_savings_metrics(
            pay_cadence=_BIWEEKLY,
            savings_balance=Decimal("36000"),
            average_monthly_expenses=Decimal("1000"),
        )
        # months = 36.0, years = 36 / 12 = 3.0
        assert result.months_covered == Decimal("36.0")
        assert result.years_covered == Decimal("3.0")

    def test_expenses_zero_returns_all_zeros(self):
        """Zero expenses -- can't divide, return zeros."""
        result = calculate_savings_metrics(
            pay_cadence=_BIWEEKLY,
            savings_balance=Decimal("10000"),
            average_monthly_expenses=Decimal("0"),
        )
        assert result.months_covered == Decimal("0")
        assert result.paychecks_covered == Decimal("0")
        assert result.years_covered == Decimal("0")

    # ``test_expenses_none_returns_all_zeros`` went at plan step X-z4 (ruling
    # R-CS) with the ``None`` arm it exercised.  Neither parameter is nullable:
    # the one production caller passes two producers that return a ``Decimal``
    # on every path, and nothing anywhere passed a ``None`` balance.  A branch
    # whose only consumer is the test written for it is the shape X-s3 deleted
    # ``DtiMetrics.gross_monthly_income`` for.

    def test_a_non_divisible_ratio_converts_from_the_raw_months(self):
        """Each unit is rounded ONCE from the raw ratio, not from the months.

        **The shape none of the cases above could see** (plan step X-z5, ruling
        R-CS, finding N-120).  Every ratio asserted anywhere in this repository
        divided EXACTLY -- 12000/2000, 24000/3000, 36000/1000 and 0/2000 here,
        100000/0.01 in ``TestNegativeAndBoundaryPaths`` -- so the rounded months
        equalled the raw ratio and both rounding rules gave byte-identical
        answers.  The whole class was invisible to this file (Section 7.4: the
        fixture matrix must contain the shape the feature exists for).  (Ruling
        R-CS called these "all five ``TestCalculateSavingsMetrics`` cases"; the
        class had six and one of the five is in the other class.  Corrected at
        plan step X-z8 -- a count in a docstring is a claim.)

        The developer's own prod-shape figures, worked by hand:

            raw months     = 4076.92 / 5667.63 = 0.7193342...
            months_covered = 0.7193... -> 0.7
            paychecks      = 0.7193... * 26 / 12 = 1.55855... -> 1.6
            years          = 0.7193... / 12      = 0.05994...  -> 0.1

        Under the old rule the paychecks figure came from the ROUNDED 0.7
        (0.7 * 26 / 12 = 1.51666... -> 1.5), which is the tenth this test
        exists to hold.
        """
        result = calculate_savings_metrics(
            pay_cadence=_BIWEEKLY,
            savings_balance=Decimal("4076.92"),
            average_monthly_expenses=Decimal("5667.63"),
        )
        assert result.months_covered == Decimal("0.7")
        assert result.paychecks_covered == Decimal("1.6")
        assert result.years_covered == Decimal("0.1")

    def test_years_covered_also_converts_from_the_raw_months(self):
        """``years_covered`` has its own discriminating shape.

        **Nothing gated it until plan step X-z8** (ruling R-CV), which is the
        gap X-z's adversarial correctness review measured: every (savings,
        expenses) pair asserted anywhere in this repository gave the IDENTICAL
        ``years_covered`` under both rounding rules, so

            years_covered=_to_coverage_grain(
                _to_coverage_grain(months) / MONTHS_PER_YEAR)

        passed all 7,668 tests.  X-z5 added the discriminating shape for
        ``paychecks_covered`` and not for the unit beside it, while ruling
        R-CS's own sweep had measured ``years_covered`` diverging in 4.2% of
        shapes.

            raw months     = 550 / 1000 = 0.55
            months_covered = 0.55 -> 0.6      (half-up)
            years          = 0.55 / 12 = 0.04583... -> 0.0

        The double-rounded route gives 0.6 / 12 = 0.05 -> 0.1, so this case
        renders a tenth of a year of runway that the money does not support.
        """
        result = calculate_savings_metrics(
            pay_cadence=_BIWEEKLY,
            savings_balance=Decimal("550"),
            average_monthly_expenses=Decimal("1000"),
        )
        assert result.months_covered == Decimal("0.6")
        assert result.years_covered == Decimal("0.0")
        # paychecks: 0.55 * 26 / 12 = 1.19166... -> 1.2 (1.3 double-rounded).
        assert result.paychecks_covered == Decimal("1.2")

    def test_the_worst_measured_double_rounding_gap(self):
        """The 0.2-paycheck case from the 40,817-shape sweep.

        Small balances are where double-rounding bites hardest, because the
        months figure rounds up by nearly a full half-tenth and the ``26/12``
        conversion then multiplies that error by 2.17:

            raw months     = 250 / 1000 = 0.25
            months_covered = 0.25 -> 0.3   (half-up)
            paychecks      = 0.25 * 26 / 12 = 0.54166... -> 0.5

        The old rule gave 0.3 * 26 / 12 = 0.65 -> 0.7, a 40% overstatement of
        how many pay periods the money actually covers.  This is a VALUE
        assertion on the arithmetic, not a shape check: a wrong implementation
        returns 0.7 here and 0.5 is the only right answer.
        """
        result = calculate_savings_metrics(
            pay_cadence=_BIWEEKLY,
            savings_balance=Decimal("250"),
            average_monthly_expenses=Decimal("1000"),
        )
        assert result.months_covered == Decimal("0.3")
        assert result.paychecks_covered == Decimal("0.5")
        assert result.years_covered == Decimal("0.0")

    def test_balance_zero_returns_all_zeros(self):
        """Zero balance -- nothing to cover expenses with."""
        result = calculate_savings_metrics(
            pay_cadence=_BIWEEKLY,
            savings_balance=Decimal("0"),
            average_monthly_expenses=Decimal("2000"),
        )
        assert result.months_covered == Decimal("0.0")
        assert result.paychecks_covered == Decimal("0.0")
        assert result.years_covered == Decimal("0.0")


# ── TestCountPeriodsUntil ────────────────────────────────────────


class TestCountPeriodsUntil:
    """Count pay periods between today and a target date."""

    def test_counts_periods_from_today_to_target(self):
        """Paydays between the pass's day and the target are counted.

        **No clock patch** since pay-calendar plan step C2-f2d-3: the day is a
        PARAMETER now, so the case states it instead of monkeypatching the
        module's ``date``.  A test that had to patch the producer's clock was
        the tell that the producer read one.
        """
        periods = [
            SimpleNamespace(start_date=date(2026, 1, 1)),   # before as_of
            SimpleNamespace(start_date=date(2026, 1, 15)),  # before as_of
            SimpleNamespace(start_date=date(2026, 2, 1)),   # >= as_of, <= target
            SimpleNamespace(start_date=date(2026, 2, 15)),  # >= as_of, <= target
            SimpleNamespace(start_date=date(2026, 3, 1)),   # >= as_of, <= target
        ]
        result = count_periods_until(
            date(2026, 3, 15), periods, date(2026, 2, 1),
        )
        assert result == 3

    def test_target_date_none_returns_none(self):
        """None target date -- return None."""
        result = count_periods_until(None, [], date(2026, 2, 1))
        assert result is None

    def test_target_date_in_past_returns_zero(self):
        """Target date before the pass's day -- no periods can qualify."""
        periods = [
            SimpleNamespace(start_date=date(2026, 1, 1)),
            SimpleNamespace(start_date=date(2026, 1, 15)),
            SimpleNamespace(start_date=date(2026, 2, 1)),
            SimpleNamespace(start_date=date(2026, 2, 15)),
        ]
        result = count_periods_until(
            date(2026, 1, 15), periods, date(2026, 2, 1),
        )
        assert result == 0


# ── TestNegativeAndBoundaryPaths ───────────────────────────────


class TestNegativeAndBoundaryPaths:
    """Negative-path and boundary-condition tests for savings goal calculations.

    Covers: None inputs, negative expenses, very small expenses, exact-match
    balance/target, empty period lists, and one-penny gaps.
    """

    def test_required_contribution_none_balance(self):
        """None current_balance is treated as Decimal("0.00") by the None guard.

        A new account with no transactions has None balance. The goal
        calculator must not crash.
        """
        result = calculate_required_contribution(
            current_balance=None,
            target_amount=Decimal("5000"),
            remaining_periods=10,
        )
        # gap = 5000 - 0 = 5000, contribution = 5000 / 10 = 500.00
        assert result == Decimal("500.00")

    def test_required_contribution_none_target_amount(self):
        """None target_amount causes Decimal(str(None)) which raises InvalidOperation.

        A goal with no target set (user saved without filling it in) hits an
        unguarded code path: Decimal("None") is not a valid decimal string.
        """
        with pytest.raises(InvalidOperation):
            calculate_required_contribution(
                current_balance=Decimal("1000"),
                target_amount=None,
                remaining_periods=10,
            )

    def test_metrics_negative_expenses(self):
        """Negative expenses trigger the <= 0 guard and return all-zero metrics.

        Negative expenses are logically impossible but could result from a data
        bug. The metrics must not produce negative months or division errors.
        """
        result = calculate_savings_metrics(
            pay_cadence=_BIWEEKLY,
            savings_balance=Decimal("10000"),
            average_monthly_expenses=Decimal("-100"),
        )
        assert result.months_covered == Decimal("0")
        assert result.paychecks_covered == Decimal("0")
        assert result.years_covered == Decimal("0")

    def test_metrics_very_small_expenses(self):
        """Very small expenses produce very large coverage numbers without overflow.

        Decimal arithmetic must not produce floating-point artifacts.
        """
        result = calculate_savings_metrics(
            pay_cadence=_BIWEEKLY,
            savings_balance=Decimal("100000"),
            average_monthly_expenses=Decimal("0.01"),
        )
        # months = 100000 / 0.01 = 10000000.0
        assert result.months_covered == Decimal("10000000.0")
        # paychecks = 10000000.0 * 26 / 12 = 21666666.666... → 21666666.7
        assert result.paychecks_covered == Decimal("21666666.7")
        # years = 10000000.0 / 12 = 833333.333... → 833333.3
        assert result.years_covered == Decimal("833333.3")

    def test_required_contribution_exact_match(self):
        """When balance exactly equals target, contribution is Decimal("0.00").

        Must not return a tiny positive contribution due to Decimal comparison bugs.
        """
        result = calculate_required_contribution(
            current_balance=Decimal("5000"),
            target_amount=Decimal("5000"),
            remaining_periods=10,
        )
        assert result == Decimal("0.00")

    def test_count_periods_until_no_periods_in_range(self):
        """Empty periods list returns 0, not an exception.

        A user with no pay periods generated should see 0, not a crash.
        """
        result = count_periods_until(
            target_date=date(2030, 1, 1),
            periods=[],
            as_of=date(2026, 2, 1),
        )
        assert result == 0

    def test_required_contribution_one_penny_gap(self):
        """One-penny gap (smallest possible) still produces correct contribution.

        The smallest possible gap must still produce a correct contribution,
        not be rounded to zero.
        """
        result = calculate_required_contribution(
            current_balance=Decimal("999.99"),
            target_amount=Decimal("1000.00"),
            remaining_periods=1,
        )
        # gap = 0.01, contribution = 0.01 / 1 = 0.01
        assert result == Decimal("0.01")
