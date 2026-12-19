"""The reverse projection: reverse_project_balance deriving what must be held back from a target,
each contribution on its payday, recovering what a forward walk started from, at a zero return
too, in forward chronological order, one row per period of the axis and never below zero.
"""

from datetime import date
from decimal import Decimal

from app.services.growth_engine import reverse_project_balance, ZERO
from app.services.pay_calendar import PayCalendar, PeriodWindow

from tests._test_helpers import (
    balances_grown_by_period,
    biweekly_window,
    eras_of,
)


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
        end_balance = balances_grown_by_period(
            start_balance, annual_return, periods, contribution,
        )[-1]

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

    def test_a_start_the_target_needs_nothing_for_is_held_at_zero(self):
        """$200.00 a payday reaches $300.00 by itself, so the start is $0.00.

        Period 2 needs 300 - 200 = 100.00 before its payday.  Period 1 needs
        100 - 200 = -100.00, which is nothing, not a debt.
        """
        reversed_proj = reverse_project_balance(
            anchor_balance=Decimal("300.00"),
            assumed_annual_return=Decimal("0"),
            periods=biweekly_window(date(2026, 1, 2), 2),
            periodic_contribution=Decimal("200.00"),
        )
        assert reversed_proj[1].start_balance == Decimal("100.00")
        assert reversed_proj[0].start_balance == ZERO

    def test_one_row_per_axis_period_carrying_that_period(self):
        """Ledger row **P21**: the row's identity is the period, not a copy of one.

        The rows carried ``period_id: int``, taken off the axis period's
        ``.id`` -- and every period past an owner's saved horizon is a
        PROJECTION whose id is ``None``, so a map keyed on it collapsed the
        whole projected tail onto one entry.  Here every row resolves to a
        DISTINCT period.
        """
        # ONE calendar with two SAVED paydays, asked for an axis that runs
        # well past its horizon -- the production shape, where the tail is
        # projected and carries no id.  Here the axis is 25 periods, of which
        # only the first two are saved.
        paydays = [(11, date(2026, 1, 2)), (12, date(2026, 1, 16))]
        calendar = PayCalendar.from_paydays(
            paydays, eras_of(paydays, 14), user_id=1, history_opens_on=None,
        )
        whole = calendar.axis(date(2026, 1, 2), date(2026, 12, 4))
        result = reverse_project_balance(
            anchor_balance=Decimal("100000"),
            assumed_annual_return=Decimal("0.07"),
            periods=whole,
            periodic_contribution=Decimal("500"),
        )
        assert len(result) == len(whole) == 25
        # 23 of the 25 periods share ``period_id is None``; the ORDINAL is what
        # stays unique across a mixed saved/projected axis.
        assert [row.period.period_id for row in result][:3] == [11, 12, None]
        assert len({row.period.period_id for row in result}) == 3
        assert len({row.period.period_index for row in result}) == 25
        assert [row.period for row in result] == list(whole)

    def test_an_empty_axis_projects_nothing(self):
        """A window with no periods yields no rows -- an answer, not an error."""
        assert reverse_project_balance(
            anchor_balance=Decimal("10000"),
            assumed_annual_return=Decimal("0.07"),
            periods=PeriodWindow(periods=()),
            periodic_contribution=Decimal("500"),
        ) == []
