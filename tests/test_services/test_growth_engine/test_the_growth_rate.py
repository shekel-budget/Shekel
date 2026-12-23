"""The growth rate: the one compound-growth formula over a span of days, counted with both ends
in, a span shorter than one day refused, and a year of adjoining pay periods compounding to the
annual return.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.services.growth_engine import growth_rate_for_days, span_return_rate
from app.utils.money import round_money

from tests._test_helpers import biweekly_window, derived_window


def _growth_of(balance, annual_return, period):
    """Return what *balance* earns over *period*, to the cent."""
    return round_money(balance * span_return_rate(
        annual_return, period.start_date, period.end_date,
    ))


class TestGrowthOverASpan:
    """What a period's length earns, and the spans that are refused."""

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

        short_growth = _growth_of(Decimal("10000"), Decimal("0.07"), short[0])
        long_growth = _growth_of(Decimal("10000"), Decimal("0.07"), long[0])
        assert short_growth == Decimal("12.98"), (
            f"Expected 12.98, got {short_growth}"
        )
        assert long_growth == Decimal("52.04"), (
            f"Expected 52.04, got {long_growth}"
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

        same_day_growth = _growth_of(
            Decimal("10000"), Decimal("0.07"), same_day[0],
        )
        # A real biweekly period runs start .. start + 13 (14 inclusive days).
        real_growth = _growth_of(
            Decimal("10000"), Decimal("0.07"), real_14_day[0],
        )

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

        Growth is rounded to cents each period, so 200237.80 sits 6
        cents under the single-shot theoretical 27332.33*(1.105)^(520*14/365)
        = 200237.86 (accumulated per-period rounding over 520 periods).
        """
        periods = biweekly_window(date(2026, 7, 2), 520)
        assert periods[-1].start_date <= date(2046, 6, 1)
        assert len(periods) == 520

        balance = Decimal("27332.33")
        for period in periods:
            balance += _growth_of(balance, Decimal("0.105"), period)
        assert balance == Decimal("200237.80")

        # The corrected endpoint is well above the old exclusive-count value.
        assert balance > Decimal("173688.32")
