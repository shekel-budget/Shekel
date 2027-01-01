"""Tests for the centralized monetary rounding boundary (E-26, HIGH-04).

The audit (08_findings.md HIGH-04) identified 24 bare
``.quantize(Decimal("0.01"))`` sites in ``app/`` that silently fall back
to Python's default ``ROUND_HALF_EVEN`` (banker's), against the
``ROUND_HALF_UP`` convention every hand-computed financial test in this
project assumes. ``app/utils/money.py`` introduces the single boundary
helper E-26 requires. This file pins the helper's behavior at the
boundaries that matter:

- The half-up / banker's divergence at the ``Decimal("2.345")`` boundary
  (the canonical case where the two rounding modes produce different
  cents: half-up -> 2.35, banker's -> 2.34).
- Negative-number half-up semantics (away from zero on ties).
- Long-precision inputs typical of pre-quantize loan/interest math.
- ``ROUND_CEILING`` sanctioned variant for the savings-goal case (named
  at the call site to make the deviation from default rounding
  explicit).
- The whole-dollar variant North Carolina's withholding takes (NC-30,
  step#2682), half a dollar up and written at the cent.
- ``TypeError`` on ``float`` so callers cannot bypass the Decimal
  contract by accident.
- ``average_money`` (step#7650): the sum divided once and rounded once.
- ``percent_complete`` at a whole percent (task#5764): the ratio rounded
  once, half up, never its two-place figure rounded again.

Test IDs C1-1..C1-10 trace to remediation_plan.md Section 9 "Commit 1"
subsection E.
"""
from decimal import Decimal

import pytest

from app.utils.money import (
    average_money,
    percent_complete,
    round_money,
    round_money_ceiling,
    round_money_floor,
    round_money_to_dollar,
)


class TestRoundMoney:
    """Hand-computed golden-cents pins for ``round_money`` (ROUND_HALF_UP)."""

    def test_round_money_half_up_boundary(self):
        """C1-1: 2.345 -> 2.35 under HALF_UP.

        Half-up: ties round away from zero, so 2.345 -> 2.35. Banker's
        (ROUND_HALF_EVEN, Python's Decimal default) would round to the
        nearest even and produce 2.34. The whole point of E-26 is that
        this boundary case must never silently return 2.34.
        """
        assert round_money(Decimal("2.345")) == Decimal("2.35")

    def test_round_money_half_up_even_digit(self):
        """C1-2: 2.355 -> 2.36 under HALF_UP.

        Half-up: 2.355 ties at the cent boundary, rounds away from
        zero to 2.36. Documents the third-decimal-5 case symmetric
        to C1-1.
        """
        assert round_money(Decimal("2.355")) == Decimal("2.36")

    def test_round_money_negative_half_up(self):
        """C1-3: -2.345 -> -2.35 under HALF_UP (ties away from zero).

        ROUND_HALF_UP rounds ties away from zero, so the negative
        half-cent boundary goes to -2.35, not -2.34. Pins the sign
        behavior callers must rely on.
        """
        assert round_money(Decimal("-2.345")) == Decimal("-2.35")

    def test_round_money_already_two_places(self):
        """C1-4: 100.00 -> 100.00 (idempotent at the boundary)."""
        assert round_money(Decimal("100.00")) == Decimal("100.00")

    def test_round_money_long_precision(self):
        """C1-5: 1234.5650001 -> 1234.57.

        Past the half-cent boundary the input is strictly greater
        than 1234.565, so HALF_UP (and any reasonable rounding mode)
        rounds up to 1234.57. Documents the typical pre-quantize
        loan/interest intermediate precision.
        """
        assert round_money(Decimal("1234.5650001")) == Decimal("1234.57")

    def test_round_money_zero(self):
        """C1-6: 0 -> 0.00 (quantization expands to two places)."""
        assert round_money(Decimal("0")) == Decimal("0.00")

    def test_round_money_rejects_float(self):
        """C1-7: round_money(2.345) raises TypeError.

        Accepting a float here would let an upstream
        ``Decimal(float_value)`` -- or worse, a raw float -- bypass
        the Decimal-from-string contract and re-introduce the float
        imprecision the helper exists to eliminate. The boundary
        must refuse loud.
        """
        with pytest.raises(TypeError, match="round_money expects Decimal"):
            round_money(2.345)


class TestRoundMoneyCeiling:
    """Hand-computed pins for the sanctioned ``round_money_ceiling`` variant."""

    def test_round_money_ceiling_rounds_up(self):
        """C1-8: 2.341 -> 2.35 under ROUND_CEILING.

        Ceiling rounds toward positive infinity, so any fractional
        cent past 2.34 lifts to 2.35 -- the savings-goal monthly-
        contribution invariant (never under-fund by a sub-cent).
        """
        assert round_money_ceiling(Decimal("2.341")) == Decimal("2.35")

    def test_round_money_ceiling_exact(self):
        """C1-9: 2.340 -> 2.34 (exact two-place input is idempotent)."""
        assert round_money_ceiling(Decimal("2.340")) == Decimal("2.34")

    def test_round_money_ceiling_rejects_float(self):
        """C1-10: round_money_ceiling(2.34) raises TypeError.

        Same Decimal-only contract as ``round_money``; documented
        per-variant so a future caller cannot assume one helper is
        looser than the other.
        """
        with pytest.raises(TypeError, match="round_money_ceiling expects Decimal"):
            round_money_ceiling(2.34)


class TestRoundMoneyFloor:
    """Hand-computed pins for the sanctioned ``round_money_floor`` variant.

    The largest-remainder cent-allocation base (escrow display rows,
    deep-hunt #17): every row starts from its floor so the leftover
    cents can be distributed without any row overshooting its exact
    value by more than a cent.
    """

    def test_round_money_floor_rounds_down(self):
        """2.349 -> 2.34 under ROUND_FLOOR.

        Floor drops any fractional cent, even .009 -- the allocation
        hands the dropped cents back explicitly, never implicitly.
        """
        assert round_money_floor(Decimal("2.349")) == Decimal("2.34")

    def test_round_money_floor_exact(self):
        """2.340 -> 2.34 (exact two-place input is idempotent)."""
        assert round_money_floor(Decimal("2.340")) == Decimal("2.34")

    def test_round_money_floor_negative_goes_down(self):
        """-2.341 -> -2.35: floor moves toward negative infinity.

        Distinguishes ROUND_FLOOR from truncation (ROUND_DOWN would
        give -2.34); pinned so the allocation's remainder arithmetic
        (exact - base >= 0) holds for negative amounts too.
        """
        assert round_money_floor(Decimal("-2.341")) == Decimal("-2.35")

    def test_round_money_floor_rejects_float(self):
        """round_money_floor(2.34) raises TypeError.

        Same Decimal-only contract as ``round_money``; documented
        per-variant so a future caller cannot assume one helper is
        looser than the other.
        """
        with pytest.raises(TypeError, match="round_money_floor expects Decimal"):
            round_money_floor(2.34)


class TestRoundMoneyToDollar:
    """Hand-computed pins for the sanctioned ``round_money_to_dollar`` variant.

    The whole-dollar rounding North Carolina's withholding takes, "the final
    amount to the nearest whole dollar" (NC-30, step#2682), half a dollar up
    and the dollar written at the cent as every money figure is.
    """

    def test_round_money_to_dollar_half_up_boundary(self):
        """94.50 -> 95.00, where banker's rounding would give 94.00."""
        assert round_money_to_dollar(Decimal("94.50")) == Decimal("95.00")

    def test_round_money_to_dollar_below_half_goes_down(self):
        """94.49 -> 94.00; 102.6433 (NC-30's 2026 single filer on $3,000.00) -> 103.00."""
        assert round_money_to_dollar(Decimal("94.49")) == Decimal("94.00")
        assert round_money_to_dollar(Decimal("102.6433")) == Decimal("103.00")

    def test_round_money_to_dollar_is_written_at_the_cent(self):
        """The dollar keeps two places, ``103.00`` and never ``103``: equal, but not one figure."""
        assert str(round_money_to_dollar(Decimal("102.64"))) == "103.00"

    def test_round_money_to_dollar_rejects_float(self):
        """round_money_to_dollar(94.5) raises TypeError, as each sibling helper does."""
        with pytest.raises(TypeError, match="round_money_to_dollar expects Decimal"):
            round_money_to_dollar(94.5)


class TestAverageMoney:
    """Hand-computed pins for the one average of what something came to (step#7650)."""

    def test_half_a_cent_rounds_up(self):
        """(10.10 + 0.00 + 0.00 + 0.00) / 4 = 2.525 -> 2.53."""
        assert average_money([Decimal("10.10"), *[Decimal("0.00")] * 3]) == Decimal("2.53")

    def test_is_rounded_once(self):
        """Three of 0.005 and one of 0.001 average 0.004 -> 0.00.

        Each rounded first they would be 0.03 / 4 = 0.0075 -> 0.01.
        """
        assert average_money([*[Decimal("0.005")] * 3, Decimal("0.001")]) == Decimal("0.00")

    def test_there_is_none_of_nothing(self):
        """No figure is no average, and never $0.00."""
        assert average_money([]) is None


class TestPercentCompleteWhole:
    """Hand-computed pins for ``percent_complete`` asked for a whole percent.

    A card's credit used is printed as a whole percent (task#5764), rounded
    half up once from the ratio, as the two-place figure is.
    """

    WHOLE = Decimal("1")

    def test_half_rounds_up(self):
        """125.00 / 1,000.00 = 12.5% -> 13, where banker's rounding would give 12."""
        assert str(percent_complete(Decimal("125.00"), Decimal("1000.00"), self.WHOLE)) == "13"

    def test_the_ratio_is_rounded_once(self):
        """124.95 / 1,000.00 = 12.495% -> 12; its two places, 12.50, would round to 13."""
        assert percent_complete(Decimal("124.95"), Decimal("1000.00")) == Decimal("12.50")
        assert str(percent_complete(Decimal("124.95"), Decimal("1000.00"), self.WHOLE)) == "12"

    def test_over_the_target_is_100_at_its_quantum(self):
        """1,000.00 / 600.00 = 166.67% clamps to 100, written at the quantum asked for."""
        assert str(percent_complete(Decimal("1000.00"), Decimal("600.00"), self.WHOLE)) == "100"
        assert str(percent_complete(Decimal("1000.00"), Decimal("600.00"))) == "100.00"
