"""Goals of one savings account, and splits saying which of them a transfer's money is for."""

from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models.goal_split import GoalSplit, GoalSplitPart
from app.models.savings_goal import SavingsGoal
from tests._test_helpers import create_savings_account, freeze_today

#: The day :func:`shared_savings` is read on, in the fifth of ``seed_periods``' ten paychecks,
#: 2026-02-27 to 03-12.
READ_ON = date(2026, 3, 1)


def shared_savings(monkeypatch, request, seed_user):
    """The account the goals share, for a fixture: $900.00 since 2026-01-02, read on READ_ON."""
    freeze_today(monkeypatch, READ_ON)
    request.getfixturevalue("seed_periods")
    return create_savings_account(
        seed_user, db.session, "Savings", Decimal("900.00"), observed_on=date(2026, 1, 2),
    )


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


def goal_fields(side, account, picked, *amounts, left_to=None):
    """What a transfer page's box for *account* posts, on the *side* ("from" or "to") it is.

    *picked* is a goal, "split", or None for no goal; each of *amounts* is a (goal, what is typed
    for it) pair, and *left_to* the goal that gets what they leave.
    """
    return {
        f"{side}_goal-{account.id}": getattr(picked, "id", picked) or "",
        f"{side}_goal_left-{account.id}": "" if left_to is None else left_to.id,
    } | {
        f"{side}_goal_amount-{account.id}-{goal.id}": typed for goal, typed in amounts
    }


def parts_by_name(split_id):
    """What the split *split_id* gives each goal, by its name: an amount, or None for the rest."""
    if split_id is None:
        return None
    db.session.expire_all()
    return {
        db.session.get(SavingsGoal, part.goal_id).name: part.amount
        for part in db.session.get(GoalSplit, split_id).parts
    }
