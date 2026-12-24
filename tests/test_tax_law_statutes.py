"""
Shekel Budget App -- Tests for the figures a statute fixes (step#3408).

A statute's figure is stated once, with the years each of its values holds and
the latest year its statute was read for, and every tax year is assembled from
it.  What these grade is that shape: which value a year gets, that a malformed
figure cannot load, and that an amendment moves only the years it reaches.
"""

from decimal import Decimal

import pytest

from app.tax_law import EnactedValue, StatutoryFigure

_FIRST = EnactedValue(2020, Decimal("0.0400"), "Made-up Code sec. 1")
_SECOND = EnactedValue(2024, Decimal("0.0300"), "Made-up Code sec. 1 as amended")


def _figure(**overrides):
    """Return a made-up figure, 4% from 2020 and 3% from 2024, with *overrides* applied."""
    fields = {"what": "made-up rate", "read_for": 2030, "enacted": (_FIRST, _SECOND)}
    fields.update(overrides)
    return StatutoryFigure(**fields)


class TestAYearGetsTheValueInForce:
    """A value holds from its first year until the next value's first year."""

    @pytest.mark.parametrize(("tax_year", "value"), [
        (2020, "0.0400"),  # the first value's first year
        (2023, "0.0400"),  # the last year before the second starts
        (2024, "0.0300"),  # the second's first year
        (2099, "0.0300"),  # no later value, so it holds on
    ])
    def test_each_side_of_a_change(self, tax_year, value):
        """4% through 2023, 3% from 2024, and nothing ends the 3%."""
        assert _figure().in_force(tax_year).value == Decimal(value)

    def test_a_year_before_the_first_value_is_refused(self):
        """No value is guessed for it: the earliest does not reach backwards."""
        with pytest.raises(
            ValueError, match="made-up rate: no value is stated for 2019, only from 2020",
        ):
            _figure().in_force(2019)

    def test_a_year_the_statute_was_not_read_for_still_has_a_value(self):
        """Whether an unread year may be priced is the caller's question, not the figure's."""
        assert _figure(read_for=2024).in_force(2025) is _SECOND

    def test_the_source_line_cites_the_provision_in_force_that_year(self):
        """The provision and what the figure is, never the figure itself (ruling#6776)."""
        figure = _figure()
        assert figure.source_line(2023) == "Made-up Code sec. 1 (made-up rate)"
        assert figure.source_line(2024) == "Made-up Code sec. 1 as amended (made-up rate)"


class TestAMalformedFigureCannotLoad:
    """Each refusal is its override's: :func:`_figure` loads as written, above."""

    def test_a_figure_with_no_value_is_refused(self):
        """It would have nothing to price any year on."""
        with pytest.raises(ValueError, match="made-up rate: .* at least one value"):
            _figure(enacted=())

    @pytest.mark.parametrize("enacted", [(_SECOND, _FIRST), (_FIRST, _FIRST)])
    def test_values_out_of_order_or_sharing_a_first_year_are_refused(self, enacted):
        """Two values starting in one year are two answers to one question."""
        with pytest.raises(ValueError, match="made-up rate: each value's first year is after"):
            _figure(enacted=enacted)

    def test_a_value_citing_nothing_is_refused(self):
        """Nobody could check it, though the figure's other value cites its own."""
        uncited = EnactedValue(2026, Decimal("0.0200"), "  ")
        with pytest.raises(ValueError, match="made-up rate: each value cites the provision"):
            _figure(enacted=(_FIRST, uncited))

    def test_a_figure_with_no_name_is_refused(self):
        """Its source line would read "sec. 1 ()"."""
        with pytest.raises(ValueError, match="says what it is"):
            _figure(what=" ")
