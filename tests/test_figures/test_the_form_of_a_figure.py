"""A figure's name and its value's text, and the page a cell is read off."""

from datetime import date
from decimal import Decimal

import pytest

from tests.figures.names import NothingMeasured, figure_name, figure_text, owners_words
from tests.figures.page import parsed


def test_a_name_is_its_family_then_its_parts():
    """An id, a day as its ISO date, and a word, in the order given."""
    assert figure_name("paycheck", 7, date(2026, 1, 2), "net") == "paycheck/7/2026-01-02/net"


@pytest.mark.parametrize("part", ["", "Rent/Food"])
def test_a_part_that_could_make_two_names_one_is_refused(part):
    """An empty part, or one holding the separator."""
    with pytest.raises(ValueError, match="no figure can be named by"):
        figure_name("cell", 1, part)


@pytest.mark.parametrize("amount, text", [
    ("5.1", "5.10"),
    ("5.10", "5.10"),
    ("5.1000", "5.10"),
    ("5.101", "5.101"),
    ("-1234.5", "-1234.50"),
    ("100", "100.00"),
    ("1E+3", "1000.00"),
    ("0", "0.00"),
    ("-0.00", "0.00"),
    ("-0.001", "-0.001"),
    ("12345678901234567890123456789.01", "12345678901234567890123456789.01"),
])
def test_two_amounts_have_one_text_only_when_they_are_equal(amount, text):
    """Padded to the cent, never rounded, and longer than the arithmetic's 28 digits kept."""
    assert figure_text(Decimal(amount)) == text
    assert Decimal(text) == Decimal(amount)


def test_words_are_kept_as_they_are():
    """A cell's sentence is its own text."""
    assert figure_text("Rent: $5.1") == "Rent: $5.1"


def test_an_owner_s_words_that_differ_name_two_figures():
    """The separator is escaped, and so is the sign that escapes it."""
    named = [owners_words(words) for words in ("Home/Car", "Home%2FCar", "Home Car")]
    assert named == ["Home%2FCar", "Home%252FCar", "Home Car"]


@pytest.mark.parametrize("value, refusal", [
    (5.1, TypeError), (None, TypeError), (7, TypeError),
    (Decimal("NaN"), ValueError), (Decimal("Infinity"), ValueError),
])
def test_what_is_no_amount_is_refused(value, refusal):
    """A float's digits are not the amount's, and a missing one is not a figure."""
    with pytest.raises(refusal, match="a figure is a"):
        figure_text(value)


def test_a_pages_text_is_read_in_order_with_its_white_space_closed():
    """An element HTML never closes holds nothing, and an entity is its character."""
    page = parsed("<p class='a b'>One <b>two</b><br>\n  three&nbsp;&amp; <i>four</i></p>")
    assert [element.text() for element in page.inside("b")] == ["One two three & four"]


def test_a_page_that_does_not_nest_is_refused():
    """A cell closed by another element would be read in the wrong column."""
    with pytest.raises(NothingMeasured, match="</td> closes <span>"):
        parsed("<table><tr><td><span>1</td></tr></table>")
