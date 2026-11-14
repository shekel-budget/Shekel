"""The forward projection: project_balance's growth, contributions, annual limit with its New Year
reset and employer contribution, period by period; the engine over an owner's own pay calendar,
one row per axis period and as many contributions a year as the owner's cadence pays; and the
inclusive day count each period's growth rate is priced on, a span shorter than one day refused.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.enums import EmployerContributionTypeEnum
from app.services.growth_engine import (
    ProjectedBalance,
    growth_rate_for_days,
    project_balance,
    span_return_rate,
    ZERO,
)
from app.services.pay_calendar import PayCalendar, PayCalendarError, PeriodWindow
from app.utils.money import round_money

from tests._test_helpers import biweekly_window, derived_window, eras_of, window_head

from ._helpers import _emp_type_id


# ── Tests: project_balance ──────────────────────────────────────


class TestProjectBalance:
    def test_basic_growth_no_contributions(self, biweekly_periods):
        """Balance grows at assumed rate with no contributions.

        biweekly_periods span 14 inclusive calendar days
        (start .. start + 13), so period_days = (end - start).days + 1 = 14.
        period_return = (1.07)^(14/365) - 1
        growth = (10000 * period_return).quantize(0.01) = 25.98
        end_balance = 10000 + 25.98 = 10025.98
        """
        result = project_balance(
            current_balance=Decimal("10000"),
            assumed_annual_return=Decimal("0.07"),
            periods=window_head(biweekly_periods, 1),
        )
        assert len(result) == 1
        assert result[0].contribution == ZERO
        assert result[0].employer_contribution == ZERO
        # (1.07)^(14/365) - 1 ~= 0.0025984; 10000 * 0.0025984 = 25.98
        assert result[0].growth == Decimal("25.98"), (
            f"Period 0 growth: expected 25.98, got {result[0].growth}"
        )
        assert result[0].end_balance == Decimal("10025.98"), (
            f"Period 0 end_balance: expected 10025.98, "
            f"got {result[0].end_balance}"
        )

    def test_growth_compounds_over_periods(self, biweekly_periods):
        """Growth compounds across multiple periods."""
        result = project_balance(
            current_balance=Decimal("10000"),
            assumed_annual_return=Decimal("0.07"),
            periods=biweekly_periods,
        )
        assert len(result) == 10
        # Each period's end_balance should be the next period's start.
        for i in range(1, len(result)):
            assert result[i].start_balance == result[i - 1].end_balance

    def test_with_periodic_contributions(self, biweekly_periods):
        """Contributions added each period.

        Each period spans 14 inclusive days, so period_return =
        (1.07)^(14/365) - 1 ~= 0.0025984.  Growth compounds on the starting
        balance, then the $500 contribution is added.
        P0: 10000 + round(10000*0.0025984)=25.98 + 500 = 10525.98
        P1: 10525.98 + round(10525.98*0.0025984)=27.35 + 500 = 11053.33
        P2: 11053.33 + round(11053.33*0.0025984)=28.72 + 500 = 11582.05
        """
        result = project_balance(
            current_balance=Decimal("10000"),
            assumed_annual_return=Decimal("0.07"),
            periods=window_head(biweekly_periods, 3),
            periodic_contribution=Decimal("500"),
        )
        for pb in result:
            assert pb.contribution == Decimal("500"), (
                f"Expected contribution 500, got {pb.contribution}"
            )
        # Period 0: growth on 10000
        assert result[0].growth == Decimal("25.98"), (
            f"P0 growth: expected 25.98, got {result[0].growth}"
        )
        assert result[0].end_balance == Decimal("10525.98"), (
            f"P0 end: expected 10525.98, got {result[0].end_balance}"
        )
        # Period 1: growth on 10525.98
        assert result[1].growth == Decimal("27.35"), (
            f"P1 growth: expected 27.35, got {result[1].growth}"
        )
        assert result[1].end_balance == Decimal("11053.33"), (
            f"P1 end: expected 11053.33, got {result[1].end_balance}"
        )
        # Period 2: growth on 11053.33
        assert result[2].growth == Decimal("28.72"), (
            f"P2 growth: expected 28.72, got {result[2].growth}"
        )
        assert result[2].end_balance == Decimal("11582.05"), (
            f"P2 end: expected 11582.05, got {result[2].end_balance}"
        )

    def test_contribution_limit_caps_contributions(self, biweekly_periods):
        """Contributions capped at annual limit."""
        result = project_balance(
            current_balance=Decimal("10000"),
            assumed_annual_return=Decimal("0.07"),
            periods=biweekly_periods,
            periodic_contribution=Decimal("5000"),
            annual_contribution_limit=Decimal("7000"),
        )
        total_contributions = sum(pb.contribution for pb in result)
        assert total_contributions == Decimal("7000")

    def test_year_boundary_resets_limit(self, cross_year_periods):
        """Annual limit resets at year boundary."""
        result = project_balance(
            current_balance=Decimal("10000"),
            assumed_annual_return=Decimal("0.07"),
            periods=cross_year_periods,
            periodic_contribution=Decimal("3000"),
            annual_contribution_limit=Decimal("5000"),
        )
        # First 2 periods in 2026: $3000 + $2000 (capped at $5000)
        # Period 3 in 2027: $3000 (limit reset)
        # Period 4 in 2027: $2000 (capped)
        total = sum(pb.contribution for pb in result)
        assert total == Decimal("10000")

    def test_employer_flat_percentage(self, biweekly_periods):
        """Employer flat percentage added each period."""
        employer_params = {
            "type_id": _emp_type_id(EmployerContributionTypeEnum.FLAT_PERCENTAGE),
            "flat_percentage": Decimal("0.05"),
            "gross_biweekly": Decimal("2500"),
        }
        result = project_balance(
            current_balance=Decimal("10000"),
            assumed_annual_return=Decimal("0.07"),
            periods=window_head(biweekly_periods, 1),
            periodic_contribution=Decimal("200"),
            employer_params=employer_params,
        )
        assert result[0].employer_contribution == Decimal("125.00")

    def test_employer_match(self, biweekly_periods):
        """Employer match calculated correctly."""
        employer_params = {
            "type_id": _emp_type_id(EmployerContributionTypeEnum.MATCH),
            "match_percentage": Decimal("1.0"),
            "match_cap_percentage": Decimal("0.06"),
            "gross_biweekly": Decimal("2500"),
        }
        result = project_balance(
            current_balance=Decimal("10000"),
            assumed_annual_return=Decimal("0.07"),
            periods=window_head(biweekly_periods, 1),
            periodic_contribution=Decimal("150"),
            employer_params=employer_params,
        )
        assert result[0].employer_contribution == Decimal("150.00")

    def test_zero_return_rate(self, biweekly_periods):
        """Only contributions grow the balance."""
        result = project_balance(
            current_balance=Decimal("10000"),
            assumed_annual_return=Decimal("0"),
            periods=window_head(biweekly_periods, 3),
            periodic_contribution=Decimal("500"),
        )
        for pb in result:
            assert pb.growth == ZERO
        assert result[-1].end_balance == Decimal("11500.00")

    def test_zero_contribution(self, biweekly_periods):
        """Only growth, no contributions."""
        result = project_balance(
            current_balance=Decimal("10000"),
            assumed_annual_return=Decimal("0.07"),
            periods=window_head(biweekly_periods, 3),
            periodic_contribution=ZERO,
        )
        for pb in result:
            assert pb.contribution == ZERO

    def test_empty_periods(self):
        """Empty periods list returns empty result."""
        result = project_balance(
            current_balance=Decimal("10000"),
            assumed_annual_return=Decimal("0.07"),
            periods=[],
        )
        assert result == []

    def test_starting_ytd_reduces_limit(self, biweekly_periods):
        """Mid-year start with existing contributions."""
        result = project_balance(
            current_balance=Decimal("10000"),
            assumed_annual_return=Decimal("0.07"),
            periods=biweekly_periods,
            periodic_contribution=Decimal("1000"),
            annual_contribution_limit=Decimal("7000"),
            ytd_contributions_start=Decimal("5000"),
        )
        # Only $2000 remaining limit.
        total = sum(pb.contribution for pb in result)
        assert total == Decimal("2000")

    def test_negative_return_rate(self, biweekly_periods):
        """Balance decreases with negative return.

        14 inclusive days: period_return = (0.90)^(14/365) - 1
        growth = (10000 * period_return).quantize(0.01) = -40.33
        end_balance = 10000 - 40.33 = 9959.67
        """
        result = project_balance(
            current_balance=Decimal("10000"),
            assumed_annual_return=Decimal("-0.10"),
            periods=window_head(biweekly_periods, 1),
        )
        # (0.90)^(14/365) - 1 ~= -0.0040331; 10000 * -0.0040331 = -40.33
        assert result[0].growth == Decimal("-40.33"), (
            f"Expected growth -40.33, got {result[0].growth}"
        )
        assert result[0].end_balance == Decimal("9959.67"), (
            f"Expected end_balance 9959.67, got {result[0].end_balance}"
        )

    def test_employer_does_not_count_against_limit(self, biweekly_periods):
        """Employer contributions don't reduce employee contribution limit."""
        employer_params = {
            "type_id": _emp_type_id(EmployerContributionTypeEnum.FLAT_PERCENTAGE),
            "flat_percentage": Decimal("0.05"),
            "gross_biweekly": Decimal("2500"),
        }
        result = project_balance(
            current_balance=Decimal("10000"),
            assumed_annual_return=Decimal("0"),
            periods=window_head(biweekly_periods, 2),
            periodic_contribution=Decimal("3000"),
            employer_params=employer_params,
            annual_contribution_limit=Decimal("5000"),
        )
        # Employee: $3000 + $2000 = $5000 (capped)
        # Employer: $125 + $125 = $250 (not capped)
        total_emp = sum(pb.contribution for pb in result)
        total_employer = sum(pb.employer_contribution for pb in result)
        assert total_emp == Decimal("5000")
        assert total_employer == Decimal("250.00")

    def test_no_limit_brokerage(self, biweekly_periods):
        """Brokerage accounts have no contribution limit."""
        result = project_balance(
            current_balance=Decimal("10000"),
            assumed_annual_return=Decimal("0.07"),
            periods=biweekly_periods,
            periodic_contribution=Decimal("5000"),
            annual_contribution_limit=None,
        )
        total = sum(pb.contribution for pb in result)
        assert total == Decimal("50000")

    def test_contribution_limit_exactly_hit(self, biweekly_periods):
        """Last contribution partially applied to hit limit exactly."""
        result = project_balance(
            current_balance=Decimal("10000"),
            assumed_annual_return=Decimal("0"),
            periods=window_head(biweekly_periods, 3),
            periodic_contribution=Decimal("2500"),
            annual_contribution_limit=Decimal("7000"),
        )
        # Period 1: $2500, Period 2: $2500, Period 3: $2000 (capped)
        assert result[0].contribution == Decimal("2500")
        assert result[1].contribution == Decimal("2500")
        assert result[2].contribution == Decimal("2000")

    def test_ytd_contributions_tracked(self, biweekly_periods):
        """ytd_contributions increments correctly."""
        result = project_balance(
            current_balance=Decimal("10000"),
            assumed_annual_return=Decimal("0"),
            periods=window_head(biweekly_periods, 3),
            periodic_contribution=Decimal("500"),
        )
        assert result[0].ytd_contributions == Decimal("500")
        assert result[1].ytd_contributions == Decimal("1000")
        assert result[2].ytd_contributions == Decimal("1500")

    def test_period_days_affect_growth(self):
        """Longer periods produce more growth.

        Hand calculation (Commit 32 / MED-07 pinning of directional check),
        counting the end date INCLUSIVELY (period_days = (end-start).days + 1):
          short: Jan 2 - Jan 8 inclusive = 7 days
            return = (1.07)^(7/365) - 1; growth = 10000 * return
            quantized HALF_UP -> 12.98
          long:  Jan 2 - Jan 29 inclusive = 28 days
            return = (1.07)^(28/365) - 1; growth = 10000 * return
            quantized HALF_UP -> 52.04
        """
        short = derived_window([date(2026, 1, 2)], 7)
        long = derived_window([date(2026, 1, 2)], 28)

        short_result = project_balance(
            Decimal("10000"), Decimal("0.07"), short,
        )
        long_result = project_balance(
            Decimal("10000"), Decimal("0.07"), long,
        )
        assert short_result[0].growth == Decimal("12.98"), (
            f"Expected 12.98, got {short_result[0].growth}"
        )
        assert long_result[0].growth == Decimal("52.04"), (
            f"Expected 52.04, got {long_result[0].growth}"
        )

    def test_same_day_period_is_one_day_of_growth(self):
        """A same-day period (start == end) is exactly ONE day of growth.

        With inclusive day-counting, period_days = (end - start).days + 1,
        so start == end gives (0).days + 1 = 1.  A same-day period therefore
        credits a single day of growth -- it does NOT fall back to the 14-day
        cadence.  Nothing does since plan step C2-e deleted that fallback,
        which inverted periods took: an inverted span is refused
        (``test_an_inverted_span_is_REFUSED_not_priced_at_14_days``).

        Hand calculation for balance 10000 at 7%, 1 day:
          return = (1.07)^(1/365) - 1 ~= 0.00018538; growth = 10000 * return
          quantized HALF_UP -> 1.85
        """
        same_day = derived_window([date(2026, 1, 2)], 1)
        real_14_day = biweekly_window(date(2026, 1, 2), 1)

        same_day_growth = project_balance(
            Decimal("10000"), Decimal("0.07"), same_day,
        )[0].growth
        # A real biweekly period runs start .. start + 13 (14 inclusive days).
        real_growth = project_balance(
            Decimal("10000"), Decimal("0.07"), real_14_day,
        )[0].growth

        assert same_day_growth == Decimal("1.85"), (
            f"Expected 1.85, got {same_day_growth}"
        )
        assert real_growth == Decimal("25.98"), (
            f"Expected 25.98, got {real_growth}"
        )
        # One day of growth is strictly less than a full 14-day period.
        assert same_day_growth < real_growth

    def test_an_inverted_span_is_REFUSED_not_priced_at_14_days(self):
        """A span that ends before it starts raises instead of returning a rate.

        **This test pinned the opposite behaviour until plan step C2-e**, and
        the change is the developer's (2026-08-14).  The rate function used to
        clamp a non-positive day count to 14 and hand back the biweekly rate,
        so a caller whose dates were crossed was given a believable number
        rather than an error -- and ``$10,000`` at 7% quietly grew ``$25.98``
        over a span of negative length.  Nothing in ``app/`` can reach it now
        (every span comes from a ``DerivedPeriod``, whose end is either the next
        payday minus a day or ``start + cadence - 1``, or from a caller that
        has already selected strictly forward dates), so the branch was a
        silent substitution guarding a state that cannot occur.

        Both doors refuse: the day count directly, and the date pair through
        it.
        """
        with pytest.raises(ValueError, match="at least one calendar day"):
            span_return_rate(
                Decimal("0.07"), date(2026, 1, 16), date(2026, 1, 15),
            )
        with pytest.raises(ValueError, match="at least one calendar day"):
            growth_rate_for_days(Decimal("0.07"), 0)
        with pytest.raises(ValueError, match="at least one calendar day"):
            growth_rate_for_days(Decimal("0.07"), -1)

    def test_an_inverted_span_is_unconstructible_as_a_period(self):
        """The derivation cannot produce the period that used to reach it.

        The firing control for the test above: a window's periods run
        ``payday .. next payday - 1`` (and the last ``payday + cadence - 1``),
        so no payday set derives a period whose end precedes its own start.
        Two paydays a day apart give the earlier one a ONE-day span, the
        shortest a calendar can hold, and one day is the smallest the rate
        function accepts.
        """
        window = derived_window([date(2026, 1, 15), date(2026, 1, 16)], 14)
        assert window[0].start_date == window[0].end_date == date(2026, 1, 15)
        assert span_return_rate(
            Decimal("0.07"), window[0].start_date, window[0].end_date,
        ) == growth_rate_for_days(Decimal("0.07"), 1)


class TestTheEngineOverARealAxis:
    """What the engine does when the axis is the owner's own pay calendar.

    These replace ``TestGenerateProjectionPeriods``, which graded a producer
    plan step **C2-e** DELETED: ``growth_engine`` fabricated its own periods,
    numbered from 1 in the same integer namespace as real
    ``budget.pay_periods.id`` (ledger row **P17**) and hardcoded to a 14-day
    cadence no call site overrode (row **P20**).  The axis every projecting
    surface now hands the engine is ``PayCalendar.projection_axis``, the
    clamped companion of the strict ``PayCalendar.axis``.  Two of the
    properties those tests asserted about the fabricated list are the
    calendar's, graded in ``test_pay_calendar_value/test_windows_and_axes.py``
    by ``TestTheAxisReplacesTheSyntheticProjection``: it tiles, and its
    ordinals run in order.  The third did not carry over.  The deleted list
    answered empty for a range ending before it started, where both axes now
    REFUSE a crossed range, and ``axis`` refuses one opening below the first
    payday too (ledger row **P23**, ``TestTheAxisRefusesARangeItCanOnlyHalfCover``).
    The empty answer is ``projection_axis``'s, for a range wholly behind the
    first payday (``TestTheClampedProjectionAxis``), and both axes' for a
    calendar with no payday.  What belongs HERE is what the ENGINE does with
    such an axis, which is what these grade.
    """

    def test_the_engine_emits_one_row_per_axis_period_carrying_that_period(self):
        """Ledger row **P21**: the row's identity is the period, not a copy of one.

        ``ProjectedBalance`` carried ``period_id: int``, taken off the axis
        period's ``.id`` -- and every period past an owner's saved horizon is a
        PROJECTION whose id is ``None``, so a map keyed on it collapsed the
        whole projected tail onto one entry.  Here every row resolves to a
        DISTINCT period.
        """
        # ONE calendar with two SAVED paydays, asked for an axis that runs
        # well past its horizon -- the production shape, where the tail is
        # projected and carries no id.  Here the axis is 25 periods, of which
        # only the first two are saved.
        calendar = PayCalendar.from_paydays([(11, date(2026, 1, 2)), (12, date(2026, 1, 16))], eras_of([(11, date(2026, 1, 2)), (12, date(2026, 1, 16))], 14), user_id=1,
            history_opens_on=None,
        )
        whole = calendar.axis(date(2026, 1, 2), date(2026, 12, 4))
        result = project_balance(
            current_balance=Decimal("10000"),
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

    def test_the_projection_replays_against_an_independent_loop(self):
        """One calendar year of biweekly periods, recomputed outside the engine.

        Independent computation replicating the growth engine formula.
        For each period (14 INCLUSIVE days,
        ``period_days = (end - start).days + 1``):
          period_return = (1 + 0.07)^(period_days / 365) - 1
          growth = round_money(balance * period_return)
          balance = balance + growth + 500
        Starting from balance = 10,000 over 27 periods.
        """
        periods = biweekly_window(date(2026, 1, 1), 27)
        result = project_balance(
            current_balance=Decimal("10000"),
            assumed_annual_return=Decimal("0.07"),
            periods=periods,
            periodic_contribution=Decimal("500"),
        )
        assert len(result) == len(periods) == 27

        expected_balance = Decimal("10000")
        for period in periods:
            period_days = (period.end_date - period.start_date).days + 1
            rate = (
                (1 + Decimal("0.07"))
                ** (Decimal(str(period_days)) / Decimal("365"))
                - 1
            )
            growth = round_money(expected_balance * rate)
            expected_balance = expected_balance + growth + Decimal("500")

        assert result[-1].end_balance == expected_balance

    def test_an_empty_axis_projects_nothing(self):
        """A window with no periods yields no rows -- an answer, not an error.

        The state a retirement date already in the past produces
        (``retirement_projection.resolve_projection_axis`` returns an empty
        window for it before asking ``PayCalendar.projection_axis``, which
        refuses that crossed range), and what the lever page's
        ``past_horizon`` verdict is built on.
        """
        assert project_balance(
            current_balance=Decimal("10000"),
            assumed_annual_return=Decimal("0.07"),
            periods=PeriodWindow(periods=()),
            periodic_contribution=Decimal("500"),
        ) == []

    def test_the_owners_cadence_decides_how_many_contributions_a_year(self):
        """Ledger row **P20**, priced at ``$588,959.22`` over twenty years.

        The deleted producer applied ``periodic_contribution`` -- a per-PAYCHECK
        figure -- once per 14-day period whatever the owner's real cadence, so
        a monthly-paid owner was credited ``365/14`` contributions a year
        instead of 12.  With the axis derived from their own paydays the count
        is theirs: at 0% return the year's contributions are exactly
        ``periodic * len(axis)``, and the two cadences differ by more than a
        factor of two.
        """
        monthly = derived_window(
            [date(2026, 1, 1) + timedelta(days=30 * step) for step in range(12)],
            30,
        )
        biweekly = biweekly_window(date(2026, 1, 1), 26)
        monthly_end = project_balance(
            current_balance=ZERO,
            assumed_annual_return=ZERO,
            periods=monthly,
            periodic_contribution=Decimal("1000"),
        )[-1].end_balance
        biweekly_end = project_balance(
            current_balance=ZERO,
            assumed_annual_return=ZERO,
            periods=biweekly,
            periodic_contribution=Decimal("1000"),
        )[-1].end_balance
        assert monthly_end == Decimal("12000.00")
        assert biweekly_end == Decimal("26000.00")

    def test_year_boundaries_are_read_off_the_periods_own_start(self):
        """An axis crossing New Year carries both years, which resets the limit."""
        periods = biweekly_window(date(2026, 12, 20), 4)
        years = {period.start_date.year for period in periods}
        assert years == {2026, 2027}


# ── Inclusive day-count regression (D1, developer-approved 2026-07-02) ──


class TestInclusiveDayCountRegression:
    """Pin the corrected inclusive-end day-count convention directly.

    Pay periods carry an INCLUSIVE end_date, so a standard 14-calendar-day
    period runs ``start`` .. ``start + 13`` and the span is
    ``(end - start).days + 1`` (14), not ``(end - start).days`` (13).  The
    prior exclusive count dropped one calendar day per period; because
    consecutive periods tile the calendar with no gaps, that lost 1 day in
    14 (~26 days a year) of compounding -- a configured 10.5% return behaved
    as only ~9.69% effective.  These tests lock the fix so a revert to the
    exclusive count re-breaks them.
    """

    def test_fourteen_day_period_counts_days_inclusively(self):
        """A 14-inclusive-day period compounds (1 + r)^(14/365) - 1 exactly.

        period runs Jan 1 .. Jan 14 (start + 13) = 14 inclusive calendar
        days, so span_return_rate must use 14/365 -- NOT the old 13/365.
        The rate is a pure (unrounded) Decimal, so this is an exact equality
        with zero tolerance.
        """
        r = Decimal("0.105")
        period = biweekly_window(date(2027, 1, 1), 1)[0]
        # 14 inclusive days: (Jan 14 - Jan 1).days + 1 == 13 + 1 == 14.
        assert (period.end_date - period.start_date).days + 1 == 14

        expected = (Decimal("1") + r) ** (Decimal("14") / Decimal("365")) - Decimal("1")
        actual = span_return_rate(r, period.start_date, period.end_date)
        assert actual == expected
        # The date door and the day-count door are the same formula.
        assert actual == growth_rate_for_days(r, 14)

        # The corrected rate is strictly larger than the old 13/365 rate the
        # exclusive count produced, so a revert cannot pass silently.
        old_buggy = (Decimal("1") + r) ** (Decimal("13") / Decimal("365")) - Decimal("1")
        assert actual != old_buggy
        assert actual > old_buggy

    def test_same_day_period_counts_one_day(self):
        """A same-day period (start == end) compounds exactly 1/365.

        (end - start).days + 1 == 0 + 1 == 1, so a same-day period is one
        day of growth (it does not fall back to the 14-day cadence).
        """
        r = Decimal("0.105")
        same_day = derived_window([date(2027, 6, 1)], 1)[0]
        expected = (Decimal("1") + r) ** (Decimal("1") / Decimal("365")) - Decimal("1")
        assert span_return_rate(
            r, same_day.start_date, same_day.end_date,
        ) == expected

    def test_consecutive_periods_over_one_year_compound_to_annual_rate(self):
        """Gap-free periods tiling exactly one year compound to (1 + r).

        Twenty-six 14-inclusive-day periods (364 days) plus a final one-day
        period tile 2027 (a non-leap year, 365 days) with no gap or overlap.
        The inclusive spans therefore sum to exactly 365, so the product of
        the per-period factors (1 + r)^(d_i / 365) is
        (1 + r)^(sum d_i / 365) = (1 + r)^(365/365) = (1 + r).

        Under the old exclusive count the spans would have summed to only
        365 - 27 = 338 (one day lost per period), compounding to
        (1 + r)^(338/365) < (1 + r).  The product carries a sub-1e-26 Decimal
        rounding residual, so the equality is asserted after quantizing well
        above that residual (not a loosened financial assertion -- the
        identity is exact in real arithmetic).
        """
        r = Decimal("0.105")
        year_start = date(2027, 1, 1)
        year_end = date(2027, 12, 31)  # 2027 is not a leap year: 365 days.

        # Twenty-six paydays every 14 days, then one more on the year's last
        # day -- so the derivation gives period 26 its 14-day span and the
        # final period the single day left over, with no gap between them.
        paydays = [year_start + timedelta(days=14 * step) for step in range(26)]
        paydays.append(year_end)
        periods = derived_window(paydays, 1)

        # Inclusive spans tile the year with no gap: they sum to 365, and
        # each period starts the day after the previous one ends.
        total_days = sum(
            (p.end_date - p.start_date).days + 1 for p in periods
        )
        assert total_days == 365
        ordered = list(periods)
        for prev, nxt in zip(ordered, ordered[1:]):
            assert nxt.start_date == prev.end_date + timedelta(days=1)

        product = Decimal("1")
        for period in periods:
            product *= Decimal("1") + span_return_rate(
                r, period.start_date, period.end_date,
            )

        quantum = Decimal("1E-12")
        assert product.quantize(quantum) == (Decimal("1") + r).quantize(quantum)

    def test_canonical_520_period_reproduction_corrected(self):
        """The documented 520-period reproduction ends at the corrected value.

        A biweekly axis opening 2026-07-02 and running to 2046-06-01 is 520
        periods.  Projecting 27332.33 at 10.5% with no contributions:

          corrected: end = 200237.80
            200237.80 / 27332.33 = 7.3260 = (1.105)^(520*14/365)
              (14 inclusive days per period)
          old (buggy): end = 173688.32
            173688.32 / 27332.33 = 6.3547 = (1.105)^(520*13/365)
              (13 exclusive days per period)

        The engine quantizes growth to cents each period, so 200237.80 sits 6
        cents under the single-shot theoretical 27332.33*(1.105)^(520*14/365)
        = 200237.86 (accumulated per-period rounding over 520 periods).
        """
        periods = biweekly_window(date(2026, 7, 2), 520)
        assert periods[-1].start_date <= date(2046, 6, 1)
        assert len(periods) == 520

        result = project_balance(
            current_balance=Decimal("27332.33"),
            assumed_annual_return=Decimal("0.105"),
            periods=periods,
            periodic_contribution=Decimal("0"),
        )
        assert result[-1].end_balance == Decimal("200237.80")

        # The corrected endpoint is well above the old exclusive-count value.
        assert result[-1].end_balance > Decimal("173688.32")
