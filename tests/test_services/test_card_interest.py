"""One day's card interest, and the walk of a cycle's days (step#1246, ruling#6125).

:func:`app.utils.money.daily_interest` and
:func:`app.services.card_interest.cycle_interest`: Capital One's "Average Daily
Balance (including new transactions)", each day's balance taking in the
previous day's interest, rounded once at the close.  What accrues on a day is
stated by each test, since the walk decides no grace.

**Every figure is worked by hand** from the day rate ``r = 0.29 / 365 =
0.000794520548`` and ``n`` days' growth of one balance, ``(1 + r)^n - 1 = n r +
C(n,2) r^2 + C(n,3) r^3 + ...``, summed to the digits shown:

====  ===============
days  growth at 29%
====  ===============
3     0.002385456
6     0.004776602
9     0.007173453
15    0.011984319
16    0.012788361
22    0.017626049
25    0.020053551
28    0.022486844
29    0.023299231
31    0.024925941
====  ===============

The cycle is Jan 5 through Feb 4, 2026, a card closing on the 4th, 31 days with
both ends in it, but where a test states another.

Pure: no database, no app context.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.services.card_apr import CardApr
from app.services.card_interest import AprNotStated, cycle_interest
from app.services.card_statement import CycleWindow
from app.utils.money import daily_interest, round_money

_JAN_5 = date(2026, 1, 5)
_JAN_8 = date(2026, 1, 8)
_JAN_20 = date(2026, 1, 20)
_JAN_27 = date(2026, 1, 27)
_JAN_30 = date(2026, 1, 30)
_FEB_4 = date(2026, 2, 4)
_CYCLE = CycleWindow(previous_close=date(2026, 1, 4), closes=_FEB_4)
_ZERO = Decimal("0.00")


def _apr(rate, effective_date=date(2025, 1, 1)):
    """One APR row of *rate*, a fraction, in force from *effective_date*."""
    return CardApr(row_id=1, effective_date=effective_date, apr=Decimal(rate))


def _from(cycle, *steps):
    """What accrues each day of *cycle*: each ``(day, balance)`` holds until the next."""
    accruing = {}
    held = _ZERO
    day = cycle.opens
    while cycle.contains(day):
        held = dict(steps).get(day, held)
        accruing[day] = Decimal(held)
        day += timedelta(days=1)
    return accruing


class TestOneDaysInterest:
    """``balance * annual_rate / 365``, unrounded, multiplied before it is divided."""

    def test_a_day_is_a_365th_of_the_annual_rate(self):
        """$365.00 at 29%: 365 x 0.29 / 365 = $0.29."""
        assert daily_interest(Decimal("365.00"), Decimal("0.29")) == Decimal("0.29")

    def test_an_exact_half_cent_is_not_cut_below_it(self):
        """$912.50 at 39.80%: 912.50 x 0.398 = 363.175, / 365 = 0.995 exactly, $1.00.

        The rate divided first is 0.00109041095890410958904109589, whose
        product with 912.50 falls short of 0.995 at the 28th digit: $0.99.
        """
        interest = daily_interest(Decimal("912.50"), Decimal("0.3980"))
        assert interest == Decimal("0.995")
        assert round_money(interest) == Decimal("1.00")

    @pytest.mark.parametrize(("balance", "rate"), [
        ("0.00", "0.29"), ("-50.00", "0.29"), ("800.00", "0"), ("800.00", "-0.01"),
    ])
    def test_a_non_positive_balance_or_rate_accrues_nothing(self, balance, rate):
        """A card in credit, owing nothing, or at 0% accrues ``0``, never less."""
        assert daily_interest(Decimal(balance), Decimal(rate)) == Decimal("0")


class TestACyclesInterest:
    """Each day's interest joins the next day's balance; the total rounds once."""

    @pytest.mark.parametrize(("steps", "charge"), [
        # 800 x 0.024925941 = 19.940753.  Simple interest is 800 x 31r = 19.70.
        pytest.param([(_JAN_5, "800.00")], "19.94", id="one-balance-all-cycle"),
        # 300 x 0.024925941 = 7.477782.
        pytest.param([(_JAN_5, "300.00")], "7.48", id="the-part-left-unpaid"),
        # 15 days: 800 x 0.011984319 = 9.587455.  Then 16 days of 300 +
        # 9.587455: x 0.012788361 = 3.959116.  Together 13.546571.
        pytest.param(
            [(_JAN_5, "800.00"), (_JAN_20, "300.00")], "13.55", id="paid-in-part",
        ),
        # 22 days: 800 x 0.017626049 = 14.100839.  Then 9 days on that interest
        # alone: x 0.007173453 = 0.101152.  Together 14.201991.
        pytest.param(
            [(_JAN_5, "800.00"), (_JAN_27, "0.00")], "14.20", id="paid-in-full",
        ),
        # 25 days: 800 x 0.020053551 = 16.042841.  Then 6 days on it:
        # x 0.004776602 = 0.076630.  Together 16.119471.
        pytest.param(
            [(_JAN_5, "800.00"), (_JAN_30, "0.00")], "16.12", id="paid-late",
        ),
        # 3 days: 800 x 0.002385456 = 1.908365.  Then 28 days of 900 + that:
        # x 0.022486844 = 20.281073.  Together 22.189438.
        pytest.param(
            [(_JAN_5, "800.00"), (_JAN_8, "900.00")], "22.19", id="a-new-purchase",
        ),
        # 15 days: 300 x 0.011984319 = 3.595296.  The $2.00 credit then leaves
        # 1.595296 for 16 days: x 0.012788361 = 0.020401.  Together 3.615697;
        # the credit ignored would leave 3.595296 accruing, $3.64.
        pytest.param(
            [(_JAN_5, "300.00"), (_JAN_20, "-2.00")], "3.62", id="a-small-credit",
        ),
        pytest.param([(_JAN_5, "-50.00")], "0.00", id="in-credit"),
        pytest.param([(_JAN_5, "0.00")], "0.00", id="nothing-accrues"),
    ])
    def test_the_days_are_walked(self, steps, charge):
        """Each case's arithmetic is beside it."""
        assert cycle_interest(
            _CYCLE, _from(_CYCLE, *steps), [_apr("0.29")],
        ) == Decimal(charge)

    def test_a_day_the_cycle_does_not_hold_accrues_nothing_in_it(self):
        """$300.00 for the cycle and $10,000.00 the day after its last: still $7.48.

        That day's own interest on 10,000 would add 7.95.
        """
        accruing = _from(_CYCLE, (_JAN_5, "300.00"))
        accruing[_FEB_4 + timedelta(days=1)] = Decimal("10000.00")
        assert cycle_interest(_CYCLE, accruing, [_apr("0.29")]) == Decimal("7.48")

    def test_a_leap_year_divides_by_365_too(self):
        """$800.00 on the 29 days Feb 5 through Mar 4, 2028: x 0.023299231 = $18.64.

        Divided by 366, the savings account's rule across a Feb 29, it is $18.59.
        """
        cycle = CycleWindow(previous_close=date(2028, 2, 4), closes=date(2028, 3, 4))
        assert cycle_interest(
            cycle, _from(cycle, (cycle.opens, "800.00")), [_apr("0.29")],
        ) == Decimal("18.64")

    def test_the_total_rounds_once_and_never_a_day(self):
        """$1.00 for 31 days: 0.024925941, $0.02, where each day's 0.0008 rounds to $0."""
        assert cycle_interest(
            _CYCLE, _from(_CYCLE, (_JAN_5, "1.00")), [_apr("0.29")],
        ) == Decimal("0.02")

    def test_a_day_with_no_figure_is_refused(self):
        """Jan 20 missing from what accrues is a ``KeyError``, not a day owing nothing."""
        accruing = _from(_CYCLE, (_JAN_5, "300.00"))
        del accruing[_JAN_20]
        with pytest.raises(KeyError):
            cycle_interest(_CYCLE, accruing, [_apr("0.29")])


class TestTheAprOfEachDay:
    """Each accruing day reads the APR in effect on it, and none stated is no figure."""

    def test_a_change_of_apr_governs_from_its_day(self):
        """$300.00, 29% to 27% on Jan 20: 3.595296, then 16 days at 27%.

        At 27% the day rate is 0.000739726 and 16 days grow 0.011835616 +
        0.0000656634 + 0.000000226673 = 0.011901506.  303.595296 x that =
        3.613241; together 7.208537.
        """
        aprs = [_apr("0.27", _JAN_20), _apr("0.29")]
        assert cycle_interest(
            _CYCLE, _from(_CYCLE, (_JAN_5, "300.00")), aprs,
        ) == Decimal("7.21")

    def test_the_first_accruing_day_with_no_apr_is_named(self):
        """Stated from Jan 20, with $300.00 accruing from Jan 8: Jan 8 has no APR."""
        assert cycle_interest(
            _CYCLE, _from(_CYCLE, (_JAN_8, "300.00")), [_apr("0.29", _JAN_20)],
        ) == AprNotStated(on=_JAN_8)

    def test_a_cycle_nothing_accrues_in_needs_no_apr(self):
        """A card in grace with no APR stated is charged $0.00."""
        assert cycle_interest(_CYCLE, _from(_CYCLE), []) == _ZERO

    def test_a_stated_zero_is_a_rate(self):
        """A 0% APR charges $0.00 on $800.00, where none stated is no figure."""
        assert cycle_interest(
            _CYCLE, _from(_CYCLE, (_JAN_5, "800.00")), [_apr("0")],
        ) == _ZERO
