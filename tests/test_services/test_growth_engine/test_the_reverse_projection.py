"""The reverse projection: reverse_project_balance deriving a starting balance back from an anchor,
recovering what the forward projection started from, with an employer match and at a zero
return, in forward chronological order; and replaying the annual limit as the forward projection
capped it, across New Year and from a year already part contributed, where dropping the limit
derives a starting balance too low.
"""

from datetime import date
from decimal import Decimal

from app.enums import EmployerContributionTypeEnum
from app.services.growth_engine import project_balance, reverse_project_balance, ZERO
from app.utils.money import round_money

from tests._test_helpers import biweekly_window

from ._helpers import _emp_type_id


# ── Reverse Projection Tests ────────────────────────────────────


def _grown_from_paydays(start_balance, annual_return, schedule):
    """Walk *start_balance* forward with each period's money on its PAYDAY.

    The forward half the reverse walk inverts (plan task plan#4844), written
    out here rather than read off ``project_balance``, which adds a period's
    money after the period's growth: the balance, the contribution and the
    employer's share grow together for the period's 14 days,
    ``end = (start + contribution + employer) * (1 + r) ** (14/365)``.

    Args:
        start_balance: The balance before the first payday.
        annual_return: The annual return fraction.
        schedule: ``project_balance``'s rows, read for each period's CAPPED
            contribution and employer share alone, which no balance and no
            landing day moves.

    Returns:
        The balance at the end of the last period.
    """
    growth = (1 + annual_return) ** (Decimal("14") / Decimal("365"))
    balance = start_balance
    for row in schedule:
        balance = round_money(
            (balance + row.contribution + row.employer_contribution) * growth
        )
    return balance


class TestReverseProjectBalance:
    """Tests for reverse_project_balance -- backward growth derivation."""

    def test_roundtrip_recovers_starting_balance(self):
        """Walk forward, then reverse-project -- original balance recovered.

        The reverse of the forward formula should recover the starting
        balance within rounding tolerance ($0.01 per period).
        """
        periods = biweekly_window(date(2026, 1, 2), 5)
        start_balance = Decimal("10000.00")
        annual_return = Decimal("0.07")
        contribution = Decimal("200.00")

        # Walk forward from the known starting balance.
        forward = project_balance(
            current_balance=start_balance,
            assumed_annual_return=annual_return,
            periods=periods,
            periodic_contribution=contribution,
        )
        end_balance = _grown_from_paydays(
            start_balance, annual_return, forward,
        )

        # Reverse project from the ending balance.
        reversed_proj = reverse_project_balance(
            anchor_balance=end_balance,
            assumed_annual_return=annual_return,
            periods=periods,
            periodic_contribution=contribution,
        )

        # The start_balance of the first reversed period should match
        # the original starting balance within rounding tolerance.
        recovered = reversed_proj[0].start_balance
        tolerance = Decimal("0.01") * len(periods)
        assert abs(recovered - start_balance) <= tolerance, (
            f"Roundtrip failed: start={start_balance}, "
            f"recovered={recovered}, diff={abs(recovered - start_balance)}"
        )

    def test_roundtrip_with_employer_match(self):
        """Forward then reverse with employer match -- balance recovered.

        Employer match complicates the formula; verify the inverse
        still works.
        """
        periods = biweekly_window(date(2026, 1, 2), 3)
        start_balance = Decimal("25000.00")
        annual_return = Decimal("0.105")
        contribution = Decimal("300.00")
        employer = {
            "type_id": _emp_type_id(EmployerContributionTypeEnum.FLAT_PERCENTAGE),
            "flat_percentage": Decimal("0.05"),
            "gross_biweekly": Decimal("3000.00"),
        }

        forward = project_balance(
            current_balance=start_balance,
            assumed_annual_return=annual_return,
            periods=periods,
            periodic_contribution=contribution,
            employer_params=employer,
        )
        end_balance = _grown_from_paydays(
            start_balance, annual_return, forward,
        )

        reversed_proj = reverse_project_balance(
            anchor_balance=end_balance,
            assumed_annual_return=annual_return,
            periods=periods,
            periodic_contribution=contribution,
            employer_params=employer,
        )

        recovered = reversed_proj[0].start_balance
        tolerance = Decimal("0.01") * len(periods)
        assert abs(recovered - start_balance) <= tolerance

    def test_zero_return_subtracts_contributions(self):
        """With 0% return, reverse should just subtract contributions.

        No growth to reverse -- each period's start is the end minus
        the contribution and employer amounts.
        """
        periods = biweekly_window(date(2026, 1, 2), 2)
        anchor_balance = Decimal("1000.00")
        contribution = Decimal("200.00")

        reversed_proj = reverse_project_balance(
            anchor_balance=anchor_balance,
            assumed_annual_return=Decimal("0"),
            periods=periods,
            periodic_contribution=contribution,
        )

        # With 0% return: start = end - contribution
        # Period 2: end=1000, start=1000-200=800
        # Period 1: end=800, start=800-200=600
        assert reversed_proj[0].start_balance == Decimal("600.00")
        assert reversed_proj[0].end_balance == Decimal("800.00")
        assert reversed_proj[1].start_balance == Decimal("800.00")
        assert reversed_proj[1].end_balance == Decimal("1000.00")
        # Growth should be zero.
        for pb in reversed_proj:
            assert pb.growth == ZERO

    def test_returns_forward_chronological_order(self):
        """Result list is in forward chronological order."""
        periods = biweekly_window(date(2026, 1, 2), 3)
        reversed_proj = reverse_project_balance(
            anchor_balance=Decimal("5000.00"),
            assumed_annual_return=Decimal("0.07"),
            periods=periods,
        )
        assert len(reversed_proj) == 3
        assert [row.period for row in reversed_proj] == list(periods)

    @staticmethod
    def _year_2026_periods(count):
        """Build ``count`` consecutive 14-day periods all starting in 2026."""
        return biweekly_window(date(2026, 1, 2), count)

    def test_roundtrip_with_binding_annual_limit(self):
        """DH-#28: reverse caps each period like forward, so a maxed-out
        account's start balance is recovered EXACTLY (not derived too low).

        IRA limit $7,000, periodic $1,000 with a 50% employer match capped
        at 6% of a $3,000 gross.  At 0% return over 8 periods the cap binds
        after period 7:
          periods 1-7: contribution=1000, match=min(1000, 3000*0.06=180)*0.5=90
          period 8:    contribution=0 (limit hit), match=min(0,180)*0.5=0
        Forward end = 25000 + 7*1000 + 7*90 = 25000 + 7000 + 630 = 32630.00.
        Reverse from 32630 with the SAME limit replays that capped schedule
        and recovers 25000.00 exactly.
        """
        periods = self._year_2026_periods(8)
        start_balance = Decimal("25000.00")
        limit = Decimal("7000.00")
        periodic = Decimal("1000.00")
        employer = {
            "type_id": _emp_type_id(EmployerContributionTypeEnum.MATCH),
            "match_percentage": Decimal("0.5"),
            "match_cap_percentage": Decimal("0.06"),
            "gross_biweekly": Decimal("3000.00"),
        }

        forward = project_balance(
            current_balance=start_balance,
            assumed_annual_return=Decimal("0"),
            periods=periods,
            periodic_contribution=periodic,
            employer_params=employer,
            annual_contribution_limit=limit,
        )
        assert forward[-1].end_balance == Decimal("32630.00")

        reversed_proj = reverse_project_balance(
            anchor_balance=forward[-1].end_balance,
            assumed_annual_return=Decimal("0"),
            periods=periods,
            periodic_contribution=periodic,
            employer_params=employer,
            annual_contribution_limit=limit,
        )

        # Exact recovery -- the cap was replayed, not over-subtracted.
        assert reversed_proj[0].start_balance == start_balance

        # Per-period capped contribution + employer match mirror the forward
        # (period 8 is capped to 0, with 0 employer match on it).
        for rev, fwd in zip(reversed_proj, forward):
            assert rev.contribution == fwd.contribution
            assert rev.employer_contribution == fwd.employer_contribution
        assert reversed_proj[7].contribution == ZERO
        assert reversed_proj[7].employer_contribution == ZERO

        # The reverse rows now carry the real replayed limit state, not the
        # old hardcoded ZERO / None.
        assert reversed_proj[6].ytd_contributions == Decimal("7000.00")
        assert reversed_proj[6].contribution_limit_remaining == ZERO

    def test_binding_limit_roundtrip_at_nonzero_return(self):
        """The capped reverse still inverts the growth divisor at 7%.

        Same binding IRA scenario as the 0% case but at a 7% annual return;
        the forward end balance is recovered within the per-period $0.01
        rounding tolerance.
        """
        periods = self._year_2026_periods(8)
        start_balance = Decimal("25000.00")
        limit = Decimal("7000.00")
        periodic = Decimal("1000.00")
        employer = {
            "type_id": _emp_type_id(EmployerContributionTypeEnum.MATCH),
            "match_percentage": Decimal("0.5"),
            "match_cap_percentage": Decimal("0.06"),
            "gross_biweekly": Decimal("3000.00"),
        }
        annual_return = Decimal("0.07")

        forward = project_balance(
            current_balance=start_balance,
            assumed_annual_return=annual_return,
            periods=periods,
            periodic_contribution=periodic,
            employer_params=employer,
            annual_contribution_limit=limit,
        )
        reversed_proj = reverse_project_balance(
            anchor_balance=_grown_from_paydays(
                start_balance, annual_return, forward,
            ),
            assumed_annual_return=annual_return,
            periods=periods,
            periodic_contribution=periodic,
            employer_params=employer,
            annual_contribution_limit=limit,
        )

        recovered = reversed_proj[0].start_balance
        tolerance = Decimal("0.01") * len(periods)
        assert abs(recovered - start_balance) <= tolerance

    def test_without_limit_over_subtracts_when_cap_binds(self):
        """Revert-proof: dropping the limit reproduces the DH-#28 bug.

        On the exact binding scenario, calling the reverse WITHOUT the
        annual limit (the old behaviour) subtracts the full $1,000 in the
        post-cap period that actually contributed $0, deriving a start
        balance STRICTLY LOWER than the true one:
          uncapped reverse = 32630 - 8*(1000 + 90) = 32630 - 8720 = 23910.00.
        So a revert that drops the limit threading re-breaks this assertion.
        """
        periods = self._year_2026_periods(8)
        start_balance = Decimal("25000.00")
        limit = Decimal("7000.00")
        periodic = Decimal("1000.00")
        employer = {
            "type_id": _emp_type_id(EmployerContributionTypeEnum.MATCH),
            "match_percentage": Decimal("0.5"),
            "match_cap_percentage": Decimal("0.06"),
            "gross_biweekly": Decimal("3000.00"),
        }

        forward = project_balance(
            current_balance=start_balance,
            assumed_annual_return=Decimal("0"),
            periods=periods,
            periodic_contribution=periodic,
            employer_params=employer,
            annual_contribution_limit=limit,
        )
        reversed_no_limit = reverse_project_balance(
            anchor_balance=forward[-1].end_balance,
            assumed_annual_return=Decimal("0"),
            periods=periods,
            periodic_contribution=periodic,
            employer_params=employer,
            # annual_contribution_limit omitted -- the pre-fix uncapped path.
        )

        assert reversed_no_limit[0].start_balance == Decimal("23910.00")
        assert reversed_no_limit[0].start_balance < start_balance

    def test_roundtrip_binding_limit_across_year_boundary(self):
        """The reverse replays the year-boundary YTD reset.

        limit $3,000, periodic $1,500, no employer, 0% return, over 5 periods
        that straddle a calendar-year boundary (3 in 2026, 2 in 2027):
          2026: 1500, 1500, then 0 (limit hit at $3,000)
          2027 (YTD resets to 0): 1500, 1500
        Forward end = 20000 + (1500+1500+0+1500+1500) = 26000.00.
        Reverse recovers 20000.00 exactly, proving the reset is replayed.
        """
        periods = biweekly_window(date(2026, 12, 1), 5)
        start_balance = Decimal("20000.00")
        limit = Decimal("3000.00")
        periodic = Decimal("1500.00")

        forward = project_balance(
            current_balance=start_balance,
            assumed_annual_return=Decimal("0"),
            periods=periods,
            periodic_contribution=periodic,
            annual_contribution_limit=limit,
        )
        assert forward[-1].end_balance == Decimal("26000.00")
        # Period 3 (2026) capped to 0; period 4 (2027) resets back to 1500.
        assert forward[2].contribution == ZERO
        assert forward[3].contribution == Decimal("1500.00")

        reversed_proj = reverse_project_balance(
            anchor_balance=forward[-1].end_balance,
            assumed_annual_return=Decimal("0"),
            periods=periods,
            periodic_contribution=periodic,
            annual_contribution_limit=limit,
        )
        assert reversed_proj[0].start_balance == start_balance
        assert reversed_proj[2].contribution == ZERO
        assert reversed_proj[3].contribution == Decimal("1500.00")

    def test_roundtrip_with_nonzero_ytd_start(self):
        """ytd_contributions_start threads symmetrically into the reverse.

        With $2,000 already contributed this year, limit $7,000, periodic
        $1,000, 0% return, the cap binds after period 5 (not 7):
          periods 1-5: 1000 each (YTD 3000->7000); periods 6-8: 0.
        Forward end = 30000 + 5000 = 35000.00; reverse fed the same
        ytd_contributions_start=2000 recovers 30000.00 exactly.
        """
        periods = self._year_2026_periods(8)
        start_balance = Decimal("30000.00")
        limit = Decimal("7000.00")
        periodic = Decimal("1000.00")
        ytd_start = Decimal("2000.00")

        forward = project_balance(
            current_balance=start_balance,
            assumed_annual_return=Decimal("0"),
            periods=periods,
            periodic_contribution=periodic,
            annual_contribution_limit=limit,
            ytd_contributions_start=ytd_start,
        )
        assert forward[-1].end_balance == Decimal("35000.00")

        reversed_proj = reverse_project_balance(
            anchor_balance=forward[-1].end_balance,
            assumed_annual_return=Decimal("0"),
            periods=periods,
            periodic_contribution=periodic,
            annual_contribution_limit=limit,
            ytd_contributions_start=ytd_start,
        )
        assert reversed_proj[0].start_balance == start_balance
        assert reversed_proj[5].contribution == ZERO
