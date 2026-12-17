"""The employer's contribution and the annual limit: calculate_employer_contribution by type, flat
percentage and match, on the constant gross or a per-period override; project_balance growing
the flat employer base by a per-period salary basis; and cap_contribution_at_limit, the one cap
the engine's loop and the dashboard's employer card share, so the card, the chart and the
year-end total read one number.
"""

from datetime import date
from decimal import Decimal

from app.enums import EmployerContributionTypeEnum
from app.services.growth_engine import (
    calculate_employer_contribution,
    cap_contribution_at_limit,
    project_balance,
    ZERO,
)

from tests._test_helpers import biweekly_window, derived_window, window_head

from ._helpers import _emp_type_id


# ── Tests: calculate_employer_contribution ──────────────────────


class TestEmployerContribution:
    def test_none_type_returns_zero(self):
        params = {"type_id": _emp_type_id(EmployerContributionTypeEnum.NONE), "gross_biweekly": Decimal("2500")}
        assert calculate_employer_contribution(params, Decimal("200")) == ZERO

    def test_flat_percentage(self):
        params = {
            "type_id": _emp_type_id(EmployerContributionTypeEnum.FLAT_PERCENTAGE),
            "flat_percentage": Decimal("0.05"),
            "gross_biweekly": Decimal("2500"),
        }
        result = calculate_employer_contribution(params, Decimal("0"))
        assert result == Decimal("125.00")

    def test_match_full(self):
        """Employee contributes >= matchable amount."""
        params = {
            "type_id": _emp_type_id(EmployerContributionTypeEnum.MATCH),
            "match_percentage": Decimal("1.0"),
            "match_cap_percentage": Decimal("0.06"),
            "gross_biweekly": Decimal("2500"),
        }
        # Employee contributes $150 (6% of $2500), match 100% up to 6%
        result = calculate_employer_contribution(params, Decimal("150"))
        assert result == Decimal("150.00")

    def test_match_partial(self):
        """Employee contributes less than matchable amount."""
        params = {
            "type_id": _emp_type_id(EmployerContributionTypeEnum.MATCH),
            "match_percentage": Decimal("1.0"),
            "match_cap_percentage": Decimal("0.06"),
            "gross_biweekly": Decimal("2500"),
        }
        # Employee contributes only $100 (less than $150 cap)
        result = calculate_employer_contribution(params, Decimal("100"))
        assert result == Decimal("100.00")

    def test_match_zero_employee(self):
        """No employee contribution → no match."""
        params = {
            "type_id": _emp_type_id(EmployerContributionTypeEnum.MATCH),
            "match_percentage": Decimal("1.0"),
            "match_cap_percentage": Decimal("0.06"),
            "gross_biweekly": Decimal("2500"),
        }
        result = calculate_employer_contribution(params, Decimal("0"))
        assert result == ZERO

    def test_none_params_returns_zero(self):
        assert calculate_employer_contribution(None, Decimal("200")) == ZERO


class TestEmployerGrossOverride:
    """P1b / fork F3: the optional per-period gross override."""

    def test_gross_override_replaces_constant_flat_base(self):
        """An override drives the flat-percentage employer base for the period.

        The params carry a $2500 constant gross; the override supplies
        $4000, so a 5% flat employer contribution is 5% of the override:
        4000 * 0.05 = 200.00 (not 2500 * 0.05 = 125.00).
        """
        params = {
            "type_id": _emp_type_id(
                EmployerContributionTypeEnum.FLAT_PERCENTAGE),
            "flat_percentage": Decimal("0.05"),
            "gross_biweekly": Decimal("2500"),
        }
        assert calculate_employer_contribution(
            params, Decimal("0"), Decimal("4000"),
        ) == Decimal("200.00")

    def test_none_override_keeps_constant_base(self):
        """Omitting the override keeps the byte-identical constant-base value.

        2500 * 0.05 = 125.00, unchanged from the pre-P1b path.
        """
        params = {
            "type_id": _emp_type_id(
                EmployerContributionTypeEnum.FLAT_PERCENTAGE),
            "flat_percentage": Decimal("0.05"),
            "gross_biweekly": Decimal("2500"),
        }
        assert calculate_employer_contribution(
            params, Decimal("0"),
        ) == Decimal("125.00")


class TestSalaryBasisEmployerBase:
    """P1b / fork F3: project_balance grows the employer base per period."""

    def _flat_params(self):
        """A 5%-flat employer-params dict with a $1000 constant base."""
        return {
            "type_id": _emp_type_id(
                EmployerContributionTypeEnum.FLAT_PERCENTAGE),
            "flat_percentage": Decimal("0.05"),
            "gross_biweekly": Decimal("1000"),
        }

    def test_salary_basis_grows_flat_employer_per_period(self):
        """The per-period salary basis lifts the flat-employer base each year.

        Two single-period years with growth zeroed (to isolate the
        employer contribution).  The basis returns $1000 gross for 2030 and
        $2000 for 2031, so the 5% flat employer contribution is 50.00 then
        100.00 -- the base tracks the projected salary rather than freezing.
        """
        # One period per year at a 365-day cadence, so the two years are
        # ADJACENT rather than a year apart: a projection axis tiles, and two
        # periods with a year of nothing between them is a state no calendar
        # can hold.  Growth is zeroed below, so the span does not enter the
        # figures under test.
        periods = derived_window([date(2030, 1, 1), date(2031, 1, 1)], 365)
        gross_by_year = {2030: Decimal("1000.00"), 2031: Decimal("2000.00")}
        result = project_balance(
            current_balance=Decimal("0"),
            assumed_annual_return=Decimal("0"),
            periods=periods,
            employer_params=self._flat_params(),
            salary_basis=lambda period: gross_by_year[period.start_date.year],
        )
        # 1000 * 0.05 = 50.00; 2000 * 0.05 = 100.00.
        assert result[0].employer_contribution == Decimal("50.00")
        assert result[1].employer_contribution == Decimal("100.00")

    def test_no_salary_basis_keeps_constant_employer_base(self):
        """Without a basis every period uses the constant employer gross.

        Same two years; the constant $1000 base yields 50.00 both periods
        (1000 * 0.05) -- the behavior every non-retirement consumer keeps.
        """
        # One period per year at a 365-day cadence, so the two years are
        # ADJACENT rather than a year apart: a projection axis tiles, and two
        # periods with a year of nothing between them is a state no calendar
        # can hold.  Growth is zeroed below, so the span does not enter the
        # figures under test.
        periods = derived_window([date(2030, 1, 1), date(2031, 1, 1)], 365)
        result = project_balance(
            current_balance=Decimal("0"),
            assumed_annual_return=Decimal("0"),
            periods=periods,
            employer_params=self._flat_params(),
        )
        assert result[0].employer_contribution == Decimal("50.00")
        assert result[1].employer_contribution == Decimal("50.00")


# ── Tests: cap_contribution_at_limit (HIGH-07) ──────────────────


class TestCapContributionAtLimit:
    """Shared helper that caps a per-period contribution at the remaining
    annual limit.  HIGH-07 / F-043 / F-055: the engine's per-period loop
    and the investment dashboard's per-period employer card both call
    this so the card, chart, and year-end summary agree on one number.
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

    def test_three_surface_equality_at_binding_limit(self, biweekly_periods):
        """HIGH-07: card / chart / year-end employer match agree when the
        annual contribution limit binds.

        Worked example from F-043:
          annual_limit = 23000, ytd_start = 22800, remaining = 200.
          periodic_contribution proposed = 1500 (uncapped employee).
          match 50% up to 6% of biweekly gross 8000:
            matchable_salary = 8000 * 0.06 = 480.

        Pre-fix card (uncapped employee feeds the matcher):
          matched = min(1500, 480) = 480; employer = 480 * 0.5 = 240.
        Engine-internal cap (chart and year-end):
          capped = min(1500, 200) = 200;
          matched = min(200, 480) = 200; employer = 200 * 0.5 = 100.

        Post-fix card calls the same helper as the engine, so all three
        surfaces read 100.
        """
        employer_params = {
            "type_id": _emp_type_id(EmployerContributionTypeEnum.MATCH),
            "match_percentage": Decimal("0.5"),
            "match_cap_percentage": Decimal("0.06"),
            "gross_biweekly": Decimal("8000"),
        }
        periodic = Decimal("1500")
        annual_limit = Decimal("23000")
        ytd_start = Decimal("22800")

        # Surface A -- card: helper + sole producer.
        capped = cap_contribution_at_limit(periodic, annual_limit, ytd_start)
        card_employer = calculate_employer_contribution(employer_params, capped)

        # Surface B -- chart's first-period employer line (engine internal cap).
        chart_projection = project_balance(
            current_balance=Decimal("100000"),
            assumed_annual_return=Decimal("0"),
            periods=window_head(biweekly_periods, 1),
            periodic_contribution=periodic,
            employer_params=employer_params,
            annual_contribution_limit=annual_limit,
            ytd_contributions_start=ytd_start,
        )
        chart_employer = chart_projection[0].employer_contribution

        # Surface C -- year-end per-period employer total (single binding
        # period in the year: only the first period contributes since the
        # rest are capped to zero).
        year_periods = biweekly_periods
        year_projection = project_balance(
            current_balance=Decimal("100000"),
            assumed_annual_return=Decimal("0"),
            periods=year_periods,
            periodic_contribution=periodic,
            employer_params=employer_params,
            annual_contribution_limit=annual_limit,
            ytd_contributions_start=ytd_start,
        )
        year_first_employer = year_projection[0].employer_contribution
        # Subsequent periods hit the now-zero remaining limit: capped to 0,
        # match on 0 is 0.
        for pb in year_projection[1:]:
            assert pb.employer_contribution == ZERO

        # All three surfaces agree -- the divergence is closed.
        assert card_employer == Decimal("100.00")
        assert chart_employer == Decimal("100.00")
        assert year_first_employer == Decimal("100.00")
        assert card_employer == chart_employer == year_first_employer

    def test_below_limit_no_regression(self, biweekly_periods):
        """HIGH-07 regression guard: well below limit, the helper does
        not alter the contribution and the employer match is unchanged.

        annual_limit 23000, ytd_start 0, periodic 200, match 100% to 6%
        of gross 2500 (matchable_salary = 150):
          capped = min(200, 23000) = 200;
          matched = min(200, 150) = 150; employer = 150 * 1.0 = 150.
        """
        employer_params = {
            "type_id": _emp_type_id(EmployerContributionTypeEnum.MATCH),
            "match_percentage": Decimal("1.0"),
            "match_cap_percentage": Decimal("0.06"),
            "gross_biweekly": Decimal("2500"),
        }
        capped = cap_contribution_at_limit(
            Decimal("200"), Decimal("23000"), Decimal("0"),
        )
        card_employer = calculate_employer_contribution(employer_params, capped)
        chart_projection = project_balance(
            current_balance=Decimal("10000"),
            assumed_annual_return=Decimal("0"),
            periods=window_head(biweekly_periods, 1),
            periodic_contribution=Decimal("200"),
            employer_params=employer_params,
            annual_contribution_limit=Decimal("23000"),
            ytd_contributions_start=Decimal("0"),
        )
        assert capped == Decimal("200")
        assert card_employer == Decimal("150.00")
        assert chart_projection[0].employer_contribution == Decimal("150.00")

    def test_engine_loop_uses_helper(self):
        """``project_balance`` per-period cap routes through the helper.

        Single inputs (annual_limit=7000, ytd_start=5000, periodic 1000):
        engine first-period cap must equal the helper's output.
        """
        # remaining = max(7000 - 5000, 0) = 2000; min(1000, 2000) = 1000
        result = project_balance(
            current_balance=Decimal("10000"),
            assumed_annual_return=Decimal("0"),
            periods=biweekly_window(date(2026, 6, 4), 1),
            periodic_contribution=Decimal("1000"),
            annual_contribution_limit=Decimal("7000"),
            ytd_contributions_start=Decimal("5000"),
        )
        helper_value = cap_contribution_at_limit(
            Decimal("1000"), Decimal("7000"), Decimal("5000"),
        )
        assert result[0].contribution == helper_value == Decimal("1000")
