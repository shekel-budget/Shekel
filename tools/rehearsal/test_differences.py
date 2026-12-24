"""Where two readings part (task#6260): by name, counted by family, and said a line a figure."""
from __future__ import annotations

import pytest

from tools.rehearsal.differences import Parted, parted, said, summary

_BEFORE = {"balance/1/2026-01-05": "10.00", "balance/1/2026-01-06": "12.50",
           "line/cash/2026-01-05": "1.00, 2.00, 3.00", "plan/row-7/left": "0.00"}


def test_two_readings_that_hold_the_same_figures_do_not_part():
    """Whatever order each holds them in."""
    assert not parted(_BEFORE, dict(reversed(_BEFORE.items())))


def test_a_changed_a_gone_and_a_new_figure_each_part_in_the_order_of_their_names():
    """A value one cent off, a name only the first holds and one only the second does."""
    after = {**_BEFORE, "balance/1/2026-01-06": "12.51", "balance/1/2026-01-07": "0.00"}
    del after["plan/row-7/left"]
    assert parted(_BEFORE, after) == [
        Parted("balance/1/2026-01-06", "12.50", "12.51"),
        Parted("balance/1/2026-01-07", None, "0.00"),
        Parted("plan/row-7/left", "0.00", None)]


def test_a_family_s_figures_are_counted_and_none_of_them_is_named():
    """What is printed on a run holds no figure and no name."""
    found = [Parted("balance/1/a", "1.00", "2.00"), Parted("balance/1/b", "1.00", None),
             Parted("balance/2/c", "3.00", "4.00"), Parted("plan/row-7/left", None, "5.00")]
    assert summary(found) == ["  balance: 2 changed, 1 gone", "  plan: 1 new"]


@pytest.mark.parametrize("before, after, line", [
    ("12.50", "12.51", "12.50 -> 12.51"),
    (None, "0.00", "(no such figure) -> 0.00"),
    ("0.00", None, "0.00 -> (no such figure)"),
    ("1.00, 2.00, 3.00, 4.00", "1.00, 2.00, 9.00, 4.00", "[from 3 of 4] 3.00 -> 9.00"),
    ("1.00, 2.00, 3.00", "1.00, 3.00", "[from 2 of 3] 2.00 -> nothing"),
    ("1.00, 3.00", "1.00, 2.00, 3.00", "[from 2 of 2] nothing -> 2.00"),
    ("1.00, 2.00, 3.00, 4.00", "7.00, 2.00, 3.00, 8.00",
     "[from 1 of 4] 1.00 -> 7.00; [from 4 of 4] 4.00 -> 8.00"),
    ("5.00", "5.00, 6.00", "[from 2 of 1] nothing -> 6.00"),
], ids=["one amount", "new", "gone", "one of several", "one less", "one more", "two apart",
        "one becomes two"])
def test_a_figure_is_said_by_its_name_and_the_part_of_it_that_differs(before, after, line):
    """The two values, or where either lists several amounts, only the run that differs."""
    assert list(said([Parted("page/grid", before, after)])) == [f"page/grid: {line}"]
