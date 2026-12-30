"""Goals of one savings account, and splits saying which of them a transfer's money is for."""

from decimal import Decimal

from app.extensions import db
from app.models.goal_split import GoalSplit, GoalSplitPart
from app.models.savings_goal import SavingsGoal


def a_goal(account, name, **said):
    """Add one goal of *account*, aiming at $1,000.00 where nothing says otherwise."""
    goal = SavingsGoal(
        user_id=account.user_id, account_id=account.id, name=name,
        **{"target_amount": Decimal("1000.00")} | said,
    )
    db.session.add(goal)
    db.session.flush()
    return goal


def a_named_goal(account, name, put_in="0.00", **said):
    """Add one goal of *account* with *put_in* of its own, which another has the rest beside."""
    return a_goal(
        account, name, takes_the_rest=False, put_in_by_hand=Decimal(put_in), **said,
    )


def a_split(account, *parts):
    """Add a split of *account*, of (goal, amount or None for what is left) *parts*."""
    split = GoalSplit(user_id=account.user_id, account_id=account.id)
    db.session.add(split)
    db.session.flush()
    db.session.add_all(
        GoalSplitPart(
            goal_split_id=split.id, account_id=account.id, goal_id=goal.id,
            amount=None if amount is None else Decimal(amount),
        )
        for goal, amount in parts
    )
    db.session.flush()
    return split
