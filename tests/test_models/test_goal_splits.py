"""What the goals of one savings account, and the splits naming them, cannot be stored as.

step#7072's task#7656, **ruling#7654**: one goal of an account has what no other has, and a
transfer's side names goals of its own account alone (:mod:`app.models.goal_split`).
"""

from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models.goal_split import GoalSplit, GoalSplitPart
from app.models.savings_goal import SavingsGoal
from app.models.transfer_template import TransferTemplate
from tests._test_helpers import constraint_name_from, create_savings_account


def _goal(account, name, **said):
    """Add one goal of *account*, aiming at $1,000.00."""
    goal = SavingsGoal(
        user_id=account.user_id, account_id=account.id, name=name,
        target_amount=Decimal("1000.00"), **said,
    )
    db.session.add(goal)
    db.session.flush()
    return goal


def _split(account, *parts):
    """Add a split of *account*, of (goal, amount or None) *parts*."""
    split = GoalSplit(user_id=account.user_id, account_id=account.id)
    db.session.add(split)
    db.session.flush()
    db.session.add_all(
        GoalSplitPart(
            goal_split_id=split.id, account_id=account.id, goal_id=goal.id, amount=amount,
        )
        for goal, amount in parts
    )
    db.session.flush()
    return split


def _refused(act):
    """Run *act*, and return the name of the constraint that refuses it."""
    with pytest.raises(IntegrityError) as caught:
        act()
        db.session.flush()
    name = constraint_name_from(caught.value)
    db.session.rollback()
    return name


@pytest.fixture(name="savings")
def _savings(seed_user):
    """The account the goals share."""
    account = create_savings_account(seed_user, db.session, "Savings", Decimal("900.00"))
    db.session.commit()
    return account


@pytest.fixture(name="other")
def _other(seed_user):
    """Another savings account of the same owner."""
    account = create_savings_account(seed_user, db.session, "Other", Decimal("0.00"))
    db.session.commit()
    return account


@pytest.fixture(name="goals")
def _goals(savings):
    """The goal with the rest of the account, and one with money of its own."""
    rest = _goal(savings, "Emergency")
    trip = _goal(savings, "Trip", takes_the_rest=False, put_in_by_hand=Decimal("200.00"))
    db.session.commit()
    return rest, trip


def test_a_goal_made_with_nothing_said_takes_the_rest(savings):
    """What every goal was before: the whole account, and no figure of its own."""
    goal = _goal(savings, "Emergency")

    assert goal.takes_the_rest is True
    assert goal.put_in_by_hand == Decimal("0.00")


@pytest.mark.usefixtures("goals")
def test_one_goal_of_an_account_takes_the_rest(savings, other):
    """A second is refused; one on another account, or one retired, is not."""
    assert _refused(
        lambda: _goal(savings, "Car"),
    ) == "uq_savings_goals_account_takes_the_rest"

    _goal(other, "Car")
    _goal(savings, "Old", is_active=False)
    db.session.commit()


def test_the_rest_holds_no_figure_of_its_own(goals):
    """Its money is what the others leave, so an amount beside that is refused."""
    rest, trip = goals
    trip.put_in_by_hand = Decimal("-50.00")
    db.session.commit()

    def _give_the_rest_a_figure():
        rest.put_in_by_hand = Decimal("1.00")

    assert _refused(_give_the_rest_a_figure) == "ck_savings_goals_the_rest_holds_no_figure"


@pytest.mark.parametrize(("amounts", "refused_by"), [
    ((None, None), "uq_goal_split_parts_what_is_left"),
    ((Decimal("0.00"), None), "ck_goal_split_parts_positive_amount"),
    ((Decimal("-5.00"), None), "ck_goal_split_parts_positive_amount"),
])
def test_a_split_has_one_part_for_what_is_left(savings, goals, amounts, refused_by):
    """And every other part has an amount above zero."""
    rest, trip = goals

    assert _refused(
        lambda: _split(savings, (rest, amounts[0]), (trip, amounts[1])),
    ) == refused_by


def test_a_split_names_a_goal_once(savings, goals):
    """Two parts for one goal would be two answers to what it gets."""
    trip = goals[1]

    assert _refused(
        lambda: _split(savings, (trip, Decimal("5.00")), (trip, Decimal("6.00"))),
    ) == "uq_goal_split_parts_split_goal"


def test_a_part_names_a_goal_of_the_splits_account(savings, other):
    """A goal of another account has no part of this one's money."""
    elsewhere = _goal(other, "Car")
    db.session.commit()

    assert _refused(
        lambda: _split(savings, (elsewhere, None)),
    ) == "fk_goal_split_parts_goal"


@pytest.mark.parametrize("side", ["from", "to"])
def test_a_transfers_side_names_a_split_of_its_own_account(
    side, savings, other, goals, seed_user,
):
    """Money that never touches the account can go to none of its goals."""
    split = _split(savings, (goals[1], None))
    db.session.commit()

    def _between(from_account, to_account):
        """Add a transfer's definition naming the split on *side*."""
        db.session.add(TransferTemplate(
            user_id=savings.user_id, name="Put by",
            newest_from_account_id=from_account.id, newest_to_account_id=to_account.id,
            **{f"{side}_goal_split_id": split.id},
        ))

    pair = (other, seed_user["account"]) if side == "from" else (seed_user["account"], other)
    assert _refused(
        lambda: _between(*pair),
    ) == f"fk_transfer_templates_{side}_goal_split"

    pair = (savings, other) if side == "from" else (other, savings)
    _between(*pair)
    db.session.commit()


def test_a_split_a_transfer_names_cannot_go(savings, other, goals):
    """What a transfer was for is never lost under it."""
    split = _split(savings, (goals[1], None))
    db.session.add(TransferTemplate(
        user_id=savings.user_id, name="Put by", newest_from_account_id=other.id,
        newest_to_account_id=savings.id, to_goal_split_id=split.id,
    ))
    db.session.commit()

    assert _refused(
        lambda: db.session.delete(split),
    ) == "fk_transfer_templates_to_goal_split"
