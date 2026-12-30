"""What each goal a transfer names gets of its money: :mod:`app.services.goal_splits`.

step#7072's task#7657, **ruling#7654**'s 5B: he sends one amount for two goals.
"""

from decimal import Decimal

import pytest

from app.extensions import db
from app.services.goal_splits import shares, splits_of
from tests._empty import EMPTY_DICT
from tests._goal_splits import a_named_goal, a_split
from tests._test_helpers import create_savings_account


@pytest.fixture(name="goals")
def _goals(seed_user):
    """Two goals of one savings account, neither with the rest of it."""
    savings = create_savings_account(seed_user, db.session, "Savings", Decimal("0.00"))
    return savings, a_named_goal(savings, "Homeschool"), a_named_goal(savings, "Roof")


def _got(goals, amount, *parts):
    """What the two goals get of *amount*.

    Each of *parts* is an amount, None for what is left, or "-" for no part.
    """
    savings, *named = goals
    split = a_split(savings, *((goal, part) for goal, part in zip(named, parts) if part != "-"))
    got = shares(Decimal(amount), split)
    return [got.get(goal.id) for goal in named]


@pytest.mark.parametrize(("amount", "parts", "expected"), [
    # $50.00 of $250.00, and what is left.
    ("250.00", ("50.00", None), ("50.00", "200.00")),
    # The bank moved $10.00 less, so what is left is $10.00 less.
    ("240.00", ("50.00", None), ("50.00", "190.00")),
    # Less than the first part: 40.00 - 50.00.
    ("40.00", ("50.00", None), ("50.00", "-10.00")),
    # All of it for one goal, whatever the amount becomes.
    ("300.00", ("-", None), (None, "300.00")),
    # $130.00 is nobody's here: the goal with the rest of the account has it.
    ("250.00", ("50.00", "70.00"), ("50.00", "70.00")),
    # Money leaving takes each share the same way.
    ("-250.00", ("50.00", None), ("-50.00", "-200.00")),
])
def test_each_goal_gets_its_part(goals, amount, parts, expected):
    """A part with an amount is that much, and the one with none is what the others leave."""
    assert _got(goals, amount, *parts) == [
        None if share is None else Decimal(share) for share in expected
    ]


def test_naming_no_split_names_no_goal():
    """The money is then the goal's that has the rest of the account."""
    assert shares(Decimal("250.00"), None) == EMPTY_DICT


def test_an_accounts_splits_are_its_own(goals, seed_user):
    """Another account's is not among them, so a side that left it names none."""
    savings, trip, _roof = goals
    other = create_savings_account(seed_user, db.session, "Other", Decimal("0.00"))
    split = a_split(savings, (trip, None))
    elsewhere = a_split(other, (a_named_goal(other, "Car"), None))

    assert splits_of([savings.id]) == {split.id: split}
    assert splits_of([savings.id, other.id]) == {split.id: split, elsewhere.id: elsewhere}
