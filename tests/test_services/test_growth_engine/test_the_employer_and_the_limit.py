"""The employer's contribution and the annual limit: calculate_employer_contribution by type, flat
percentage and match, of the gross it is given, and refused without one; and
cap_contribution_at_limit, the one cap the balance seam's contribution walk applies, with the
match sized on what it lets in.
"""

from decimal import Decimal

import pytest

from app.enums import EmployerContributionTypeEnum
from app.services.growth_engine import (
    calculate_employer_contribution,
    cap_contribution_at_limit,
    ZERO,
)

from ._helpers import _emp_type_id


# ── Tests: calculate_employer_contribution ──────────────────────


class TestEmployerContribution:
    """What an employer adds, by the kind of contribution they make."""

    def test_none_type_returns_zero(self):
        """An employer who adds nothing adds ``$0.00`` to a ``$200`` contribution."""
        params = {"type_id": _emp_type_id(EmployerContributionTypeEnum.NONE)}
        assert calculate_employer_contribution(
            params, Decimal("200"), Decimal("2500"),
        ) == ZERO

    def test_flat_percentage(self):
        """5% of a ``$2,500`` gross is ``$125.00``, with the employee putting in nothing."""
        params = {
            "type_id": _emp_type_id(EmployerContributionTypeEnum.FLAT_PERCENTAGE),
            "flat_percentage": Decimal("0.05"),
        }
        result = calculate_employer_contribution(
            params, Decimal("0"), Decimal("2500"),
        )
        assert result == Decimal("125.00")

    def test_match_full(self):
        """Employee contributes >= matchable amount."""
        params = {
            "type_id": _emp_type_id(EmployerContributionTypeEnum.MATCH),
            "match_percentage": Decimal("1.0"),
            "match_cap_percentage": Decimal("0.06"),
        }
        # Employee contributes $150 (6% of $2500), match 100% up to 6%
        result = calculate_employer_contribution(
            params, Decimal("150"), Decimal("2500"),
        )
        assert result == Decimal("150.00")

    def test_match_partial(self):
        """Employee contributes less than matchable amount."""
        params = {
            "type_id": _emp_type_id(EmployerContributionTypeEnum.MATCH),
            "match_percentage": Decimal("1.0"),
            "match_cap_percentage": Decimal("0.06"),
        }
        # Employee contributes only $100 (less than $150 cap)
        result = calculate_employer_contribution(
            params, Decimal("100"), Decimal("2500"),
        )
        assert result == Decimal("100.00")

    def test_match_zero_employee(self):
        """No employee contribution → no match."""
        params = {
            "type_id": _emp_type_id(EmployerContributionTypeEnum.MATCH),
            "match_percentage": Decimal("1.0"),
            "match_cap_percentage": Decimal("0.06"),
        }
        result = calculate_employer_contribution(
            params, Decimal("0"), Decimal("2500"),
        )
        assert result == ZERO

    def test_none_params_returns_zero(self):
        """No contribution is configured, so there is no gross to state."""
        assert calculate_employer_contribution(
            None, Decimal("200"), None,
        ) == ZERO

    @pytest.mark.parametrize("rule", [
        {"flat_percentage": Decimal("0.05")},
        {
            "match_percentage": Decimal("0.5"),
            "match_cap_percentage": Decimal("0.06"),
        },
    ])
    def test_a_configured_contribution_with_no_gross_is_refused(self, rule):
        """finding#1787: no pay to take a percentage of is not $0.00 of pay.

        On a $2,000.00 paycheck with a 50% match of up to 6%, a caller that
        forgot the gross lost 2000 * 0.06 * 0.5 = $60.00 a paycheck and was
        told nothing.
        """
        member = (
            EmployerContributionTypeEnum.FLAT_PERCENTAGE
            if "flat_percentage" in rule else EmployerContributionTypeEnum.MATCH
        )
        with pytest.raises(ValueError, match="this one was given none"):
            calculate_employer_contribution(
                {"type_id": _emp_type_id(member), **rule}, Decimal("200"), None,
            )


# ── Tests: cap_contribution_at_limit (HIGH-07) ──────────────────


class TestCapContributionAtLimit:
    """What is left of a year's contribution limit caps a contribution.

    HIGH-07 / F-043 / F-055.  Its one caller is the balance seam's contribution
    walk, which every page showing a contribution reads.
    """

    def test_no_limit_returns_amount(self):
        """``None`` annual limit means brokerage-style uncapped."""
        # 1500 (no cap) -> 1500
        assert (
            cap_contribution_at_limit(Decimal("1500"), None, Decimal("0"))
            == Decimal("1500")
        )

    def test_no_limit_negative_clamped_to_zero(self):
        """Negative contributions always clamp to zero, limit or not."""
        # max(-5, 0) = 0
        assert (
            cap_contribution_at_limit(Decimal("-5"), None, Decimal("0"))
            == ZERO
        )

    def test_well_below_limit_returns_amount(self):
        """Limit non-binding: helper returns the contribution unchanged."""
        # remaining = max(23000 - 5000, 0) = 18000; min(1000, 18000) = 1000
        assert (
            cap_contribution_at_limit(
                Decimal("1000"),
                Decimal("23000"),
                Decimal("5000"),
            )
            == Decimal("1000")
        )

    def test_limit_binding_returns_remaining(self):
        """Limit binds: capped to ``annual_limit - ytd``.

        HIGH-07 / F-043 worked example: annual_limit 23000, ytd 22800,
        remaining = 200; proposed contribution 1500 -> cap to 200.
        """
        # remaining = max(23000 - 22800, 0) = 200; min(1500, 200) = 200
        assert (
            cap_contribution_at_limit(
                Decimal("1500"),
                Decimal("23000"),
                Decimal("22800"),
            )
            == Decimal("200")
        )

    def test_ytd_exceeds_limit_returns_zero(self):
        """Already over the limit: remaining clamped to zero."""
        # remaining = max(23000 - 24000, 0) = 0; min(1500, 0) = 0
        assert (
            cap_contribution_at_limit(
                Decimal("1500"),
                Decimal("23000"),
                Decimal("24000"),
            )
            == ZERO
        )

    def test_zero_limit_returns_zero(self):
        """Stored zero cap means "no contributions allowed this year"
        (E-12: zero is a value, not missing)."""
        # remaining = max(0 - 0, 0) = 0; min(500, 0) = 0
        assert (
            cap_contribution_at_limit(
                Decimal("500"),
                Decimal("0"),
                Decimal("0"),
            )
            == ZERO
        )

    def test_a_match_is_sized_on_what_the_limit_lets_in(self):
        """HIGH-07: the capped contribution is what the employer matches.

        Worked example from F-043:
          annual_limit = 23000, ytd = 22800, remaining = 200.
          contribution proposed = 1500 (uncapped employee).
          match 50% up to 6% of biweekly gross 8000:
            matchable_salary = 8000 * 0.06 = 480.

        Sized on the uncapped amount:
          matched = min(1500, 480) = 480; employer = 480 * 0.5 = 240.
        Sized on what the limit lets in:
          capped = min(1500, 200) = 200;
          matched = min(200, 480) = 200; employer = 200 * 0.5 = 100.
        """
        employer_params = {
            "type_id": _emp_type_id(EmployerContributionTypeEnum.MATCH),
            "match_percentage": Decimal("0.5"),
            "match_cap_percentage": Decimal("0.06"),
        }
        capped = cap_contribution_at_limit(
            Decimal("1500"), Decimal("23000"), Decimal("22800"),
        )
        assert calculate_employer_contribution(
            employer_params, capped, Decimal("8000"),
        ) == Decimal("100.00")

    def test_below_limit_no_regression(self):
        """HIGH-07 regression guard: well below limit, the helper does
        not alter the contribution and the employer match is unchanged.

        annual_limit 23000, ytd 0, contribution 200, match 100% to 6%
        of gross 2500 (matchable_salary = 150):
          capped = min(200, 23000) = 200;
          matched = min(200, 150) = 150; employer = 150 * 1.0 = 150.
        """
        employer_params = {
            "type_id": _emp_type_id(EmployerContributionTypeEnum.MATCH),
            "match_percentage": Decimal("1.0"),
            "match_cap_percentage": Decimal("0.06"),
        }
        capped = cap_contribution_at_limit(
            Decimal("200"), Decimal("23000"), Decimal("0"),
        )
        assert capped == Decimal("200")
        assert calculate_employer_contribution(
            employer_params, capped, Decimal("2500"),
        ) == Decimal("150.00")
