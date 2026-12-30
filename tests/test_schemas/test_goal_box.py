"""What a transfer's form says of which goals its money is for (step#7072)."""

from datetime import date
from decimal import Decimal

import pytest
from marshmallow import ValidationError

from app.schemas.validation.goal_box import SPLIT, goal_box_said, goals_start_said
from app.services.goal_splits import PartWanted

#: Savings is account 7: its goals are 1, 2 and 3.  The house fund is account 8.
_SPLIT_THREE_WAYS = {
    "to_goal-7": SPLIT, "to_goal_left-7": "1",
    "to_goal_amount-7-2": "50.00", "to_goal_amount-7-3": "25.5",
}


def _said(form, side="to", account_id=7):
    """What *form* says, whatever the order of its parts."""
    said = goal_box_said(form, side, account_id)
    return None if said is None else set(said)


@pytest.mark.parametrize("form", [{}, {"to_goal-8": "4"}, {"from_goal-7": "1"}])
def test_a_page_with_no_box_for_the_account_says_nothing(form):
    """None at all, another account's, and the other side's."""
    assert _said(form) is None


def test_one_goal_has_all_of_it():
    """The amounts under it are not shown then, and say nothing."""
    assert _said(_SPLIT_THREE_WAYS | {"to_goal-7": "2"}) == {PartWanted(2, None)}


def test_no_goal():
    """Offered where no goal of the account has everything else."""
    assert _said({"to_goal-7": ""}) == set()


def test_split_between_goals():
    """$50.00 and $25.50, and what is left for goal 1."""
    assert _said(_SPLIT_THREE_WAYS) == {
        PartWanted(2, Decimal("50.00")), PartWanted(3, Decimal("25.50")), PartWanted(1, None),
    }


def test_a_goal_with_no_amount_typed_gets_none_of_it():
    """An empty box, and one of spaces, is no part; what is left can be no goal's."""
    form = _SPLIT_THREE_WAYS | {
        "to_goal_amount-7-2": "", "to_goal_amount-7-3": "  ", "to_goal_left-7": "",
    }

    assert _said(form) == set()


def test_another_accounts_amounts_are_not_read():
    """The house fund's box is on the page too, and holds what was typed before he chose Savings.

    Account 77's fields start as 7's do.
    """
    form = _SPLIT_THREE_WAYS | {
        "to_goal-8": SPLIT, "to_goal_amount-8-4": "10.00", "to_goal_amount-77-9": "10.00",
        "from_goal_amount-7-2": "10.00",
    }

    assert _said(form) == _said(_SPLIT_THREE_WAYS)


@pytest.mark.parametrize("wrong", [
    {"to_goal-7": "Homeschool"},
    {"to_goal-7": "0"},
    {"to_goal_left-7": "the first"},
    {"to_goal_amount-7-2": "fifty"},
    {"to_goal_amount-7-2": "NaN"},
    {"to_goal_amount-7-x": "50.00"},
    {"to_goal_amount-7-2": "10000000000000.00"},
])
def test_what_no_browser_posts(wrong):
    """Refused, never read as something else."""
    with pytest.raises(ValidationError):
        goal_box_said(_SPLIT_THREE_WAYS | wrong, "to", 7)


@pytest.mark.parametrize("form", [
    {}, {"to_goal_starts-7": ""}, {"to_goal_starts-7": "  "},
    {"to_goal_starts-8": "2026-03-01"}, {"from_goal_starts-7": "2026-03-01"},
])
def test_no_day_for_the_goals_to_start(form):
    """No box for one, an empty one, another account's, and the other side's."""
    assert goals_start_said(form, "to", 7) is None


def test_the_day_the_goals_start():
    """The day typed."""
    assert goals_start_said({"to_goal_starts-7": "2026-03-01"}, "to", 7) == date(2026, 3, 1)


@pytest.mark.parametrize("typed", ["March", "2026-02-30", "1900-01-01"])
def test_a_day_the_goals_cannot_start(typed):
    """No date, a day February has not, and one before any amount can start."""
    with pytest.raises(ValidationError):
        goals_start_said({"to_goal_starts-7": typed}, "to", 7)
