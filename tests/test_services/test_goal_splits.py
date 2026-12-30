"""What each goal a transfer names gets of its money: :mod:`app.services.goal_splits`.

step#7072's task#7657, **ruling#7654**'s 5B: he sends one amount for two goals.
"""

import re
from datetime import date
from decimal import Decimal

import pytest

from app.exceptions import NotFoundError, ValidationError
from app.extensions import db
from app.models.goal_split import GoalSplit
from app.services.goal_splits import (
    PartWanted,
    refuse_parts_over,
    shares,
    split_for,
    splits_of,
)
from tests._card_terms import a_visa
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


def _wanted(goal, amount=None):
    """The part an owner chose for *goal*: *amount*, or what is left."""
    return PartWanted(goal.id, None if amount is None else Decimal(amount))


def _said_by(split):
    """What each goal gets of *split*, by goal id, read back from the database."""
    db.session.commit()
    return {part.goal_id: part.amount for part in split.parts}


class TestTheSplitForWhatHeChose:
    """One split says one thing, so choosing the same again names the one there is."""

    def test_made_once(self, goals):
        """$50.00 for Homeschool and the rest for the roof, chosen twice in either order."""
        savings, homeschool, roof = goals
        parts = [_wanted(homeschool, "50.00"), _wanted(roof)]

        made = split_for(savings, parts)
        assert _said_by(made) == {homeschool.id: Decimal("50.00"), roof.id: None}

        assert split_for(savings, parts[::-1]) is made
        assert db.session.query(GoalSplit).count() == 1

    @pytest.mark.parametrize("parts", [("60.00", None), (None, "50.00"), ("50.00", "-")])
    def test_another_choice_is_another(self, goals, parts):
        """Another amount, the two the other way round, or one goal fewer."""
        savings, *named = goals
        made = split_for(savings, [_wanted(named[0], "50.00"), _wanted(named[1])])

        other = split_for(savings, [
            _wanted(goal, part) for goal, part in zip(named, parts) if part != "-"
        ])

        assert other.id != made.id
        assert _said_by(other) == {
            goal.id: None if part is None else Decimal(part)
            for goal, part in zip(named, parts) if part != "-"
        }

    def test_nothing_chosen_names_none(self, goals):
        """The money is then the goal's with the rest of the account."""
        assert split_for(goals[0], []) is None
        assert db.session.query(GoalSplit).count() == 0


class TestWhatItRefuses:
    """Each before anything is written."""

    @pytest.mark.parametrize("whose", ["elsewhere", "deleted", "a debt's", "no one's"])
    def test_a_goal_that_is_not_the_accounts(self, goals, seed_user, whose):
        """Another account's, one deleted, one on a card, and one there is not."""
        savings, _homeschool, roof = goals
        account, goal_id = savings, roof.id
        if whose == "elsewhere":
            other = create_savings_account(seed_user, db.session, "Other", Decimal("0.00"))
            goal_id = a_named_goal(other, "Car").id
        elif whose == "deleted":
            roof.is_active = False
        elif whose == "a debt's":
            account = a_visa(seed_user)
            goal_id = a_named_goal(account, "Pay down").id
        else:
            goal_id = roof.id + 1000
        db.session.flush()

        with pytest.raises(NotFoundError):
            split_for(account, [PartWanted(goal_id, None)])
        assert db.session.query(GoalSplit).count() == 0

    def test_another_owners_goal(self, goals, seed_second_user):
        """His account and the other's goal: 404, as for one that is not there."""
        theirs = create_savings_account(
            seed_second_user, db.session, "Theirs", Decimal("0.00"),
        )

        with pytest.raises(NotFoundError):
            split_for(goals[0], [_wanted(a_named_goal(theirs, "Boat"))])

    @pytest.mark.parametrize(("parts", "said"), [
        ([(0, "50.00"), (0, None)], "Each goal can be named once."),
        ([(0, None), (1, None)], "Only one goal can have what is left"),
        ([(0, "0.00"), (1, None)], "more than $0.00"),
        ([(0, "-5.00")], "more than $0.00"),
    ])
    def test_parts_that_say_one_thing_twice_or_nothing(self, goals, parts, said):
        """One goal twice, two of what is left, and a part of nothing or less."""
        savings, *named = goals

        with pytest.raises(ValidationError, match=re.escape(said)):
            split_for(savings, [_wanted(named[which], amount) for which, amount in parts])
        assert db.session.query(GoalSplit).count() == 0


@pytest.mark.parametrize("parts", [("150.00", "100.00"), ("250.00", None), ("50.00", None)])
def test_parts_no_more_than_the_transfer(goals, parts):
    """Of $250.00: all of it in two parts, all in one with nothing left, and some of it."""
    refuse_parts_over(
        [_wanted(goal, part) for goal, part in zip(goals[1:], parts)], Decimal("250.00"),
    )


def test_parts_of_more_than_the_transfer(goals):
    """$150.00 and $100.01 of $250.00: the refusal says both sums."""
    _savings, homeschool, roof = goals

    with pytest.raises(ValidationError, match=re.escape(
        "The goals' parts come to $250.01, more than the transfer's $250.00. "
        "Lower a part, or raise the amount."
    )):
        refuse_parts_over(
            [_wanted(homeschool, "150.00"), _wanted(roof, "100.01")], Decimal("250.00"),
        )


def test_parts_of_more_than_it_is_from_a_later_day(goals):
    """The page shows today's amount, so the refusal says which day's it means."""
    _savings, homeschool, _roof = goals

    with pytest.raises(ValidationError, match=re.escape(
        "come to $50.00, more than the transfer's $40.00 from Jun 1, 2026. Lower"
    )):
        refuse_parts_over(
            [_wanted(homeschool, "50.00")], Decimal("40.00"), since=date(2026, 6, 1),
        )
