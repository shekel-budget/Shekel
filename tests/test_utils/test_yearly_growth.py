"""Unit tests for the yearly growth leaf (step#2384, task#6123).

Pure-function tests (no database) for :mod:`app.utils.yearly_growth`: what a
yearly rate makes of an amount, and which days it steps on.  Every expected
figure is worked by hand in the test that asserts it.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.utils.money import round_money
from app.utils.yearly_growth import grown, rise_days

OCTOBER = 10


class TestGrown:
    """An amount after a number of whole yearly rises, unrounded."""

    @pytest.mark.parametrize(("rises", "expected"), [
        # No rise: the amount itself.
        (0, Decimal("300.00")),
        # 300.00 * 1.03
        (1, Decimal("309.00")),
        # 309.00 * 1.03
        (2, Decimal("318.27")),
        # 318.27 * 1.03 = 318.27 + 9.5481, kept past the cent
        (3, Decimal("327.8181")),
    ])
    def test_each_rise_compounds_on_the_one_before(self, rises, expected):
        """$300.00 at 3% a year: the card's own example, then a third rise."""
        assert grown(Decimal("300.00"), Decimal("0.03"), rises) == expected

    def test_a_rate_of_nothing_moves_nothing(self):
        """0% over any number of rises is the amount: 300.00 * 1 * 1 * 1."""
        assert grown(Decimal("300.00"), Decimal("0"), 3) == Decimal("300.00")

    def test_nothing_is_rounded_between_rises(self):
        """The caller rounds once, so a sub-cent carries from rise to rise.

        10.10 * 1.03 = 10.403, * 1.03 = 10.71509, which rounds to 10.72.
        Rounding the first rise to 10.40 would give 10.40 * 1.03 = 10.712,
        which rounds to 10.71: a cent short.
        """
        amount = grown(Decimal("10.10"), Decimal("0.03"), 2)
        assert amount == Decimal("10.71509")
        assert round_money(amount) == Decimal("10.72")


class TestRiseDays:
    """The 1sts of the stated month after one day and on or before another."""

    def test_the_day_before_the_1st_has_not_risen(self):
        """Stated 2026-10-14, priced 2027-09-30: October 2027 is a day away."""
        assert not rise_days(OCTOBER, date(2026, 10, 14), date(2027, 9, 30))

    def test_the_1st_itself_has_risen(self):
        """Stated 2026-10-14, priced 2027-10-01: the rise lands that day."""
        assert rise_days(OCTOBER, date(2026, 10, 14), date(2027, 10, 1)) == (
            date(2027, 10, 1),
        )

    def test_an_amount_stated_on_the_1st_does_not_rise_that_day(self):
        """The amount stated ON a rise day is what the cost is from that day."""
        assert not rise_days(OCTOBER, date(2026, 10, 1), date(2026, 10, 1))
        assert not rise_days(OCTOBER, date(2026, 10, 1), date(2027, 9, 30))
        assert rise_days(OCTOBER, date(2026, 10, 1), date(2027, 10, 1)) == (
            date(2027, 10, 1),
        )

    def test_an_amount_stated_the_day_before_the_1st_rises_the_next_day(self):
        """Stated 2026-09-30, priced 2026-10-01: one day apart, one rise."""
        assert rise_days(OCTOBER, date(2026, 9, 30), date(2026, 10, 1)) == (
            date(2026, 10, 1),
        )

    def test_one_a_year_oldest_first(self):
        """Stated 2026-10-14, priced 2029-10-14: 2027, 2028 and 2029."""
        assert rise_days(OCTOBER, date(2026, 10, 14), date(2029, 10, 14)) == (
            date(2027, 10, 1), date(2028, 10, 1), date(2029, 10, 1),
        )

    def test_a_december_amount_rises_a_month_later_in_january(self):
        """Stated 2026-12-31 for a January rise: the new year's first day."""
        assert rise_days(1, date(2026, 12, 31), date(2027, 1, 1)) == (
            date(2027, 1, 1),
        )

    def test_across_a_leap_day(self):
        """2028 has a February 29: the rise is March's 1st, not a day early.

        Stated on the leap day, a March rise lands the next day; priced on the
        leap day, it has not landed.  A February rise stated on the leap day
        waits for 2029, which has none.
        """
        march, february = 3, 2
        leap_day = date(2028, 2, 29)
        assert rise_days(march, leap_day, date(2028, 3, 1)) == (date(2028, 3, 1),)
        assert not rise_days(march, date(2028, 2, 28), leap_day)
        assert not rise_days(february, leap_day, date(2029, 1, 31))
        assert rise_days(february, leap_day, date(2029, 2, 28)) == (
            date(2029, 2, 1),
        )

    def test_a_day_before_the_amount_was_stated_has_no_rises(self):
        """Priced before its own date the amount holds flat: no rise is undone."""
        assert not rise_days(OCTOBER, date(2028, 10, 14), date(2026, 12, 31))
        assert not rise_days(OCTOBER, date(2028, 10, 14), date(2028, 10, 2))
