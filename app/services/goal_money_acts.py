"""
Shekel Budget App -- The Acts on a Goal's Money

What an owner does with the money of one savings account's goals, apart from any transfer
(step#7072, **ruling#7654**): move some between two of them (:func:`move`), and choose which of
them has everything no other has (:func:`hand_over_the_rest`).  What a goal starts with is said
as it is made, so the goal door judges that (:mod:`app.services.savings_goal_door`).

**Neither moves anything at the bank**, so neither changes the account's balance: each writes
:attr:`~app.models.savings_goal.SavingsGoal.put_in_by_hand` of the goals it is about, and the
goal with the rest is what those leave.

No Flask imports.  The caller commits.
"""

from decimal import Decimal

from app.extensions import db
from app.models.account import Account
from app.models.savings_goal import SavingsGoal
from app.services.balance_at import BalanceContext
from app.services.savings_dashboard_service import apart_from_transfers, goal_money_of
from app.utils.money import ZERO


def hand_over_the_rest(goal: SavingsGoal, takes: bool, ctx: BalanceContext) -> None:
    """Give *goal* everything in its account that no other goal has, or let it go.

    **No goal's figure moves as it is saved.**  Whichever had the rest keeps what it shows, as
    money put in by hand, and only what comes later goes elsewhere: with $1,207.16 in Emergency
    Fund and $500.00 in Homeschool, giving Homeschool the rest leaves both as they are.  Money
    no goal had is *goal*'s once it takes the rest.

    Args:
        goal: The goal, in the account it is staying in.
        takes: Whether it is to have the rest.  The caller asks only for a change.
        ctx: A read pass made since the account's goals last changed.

    Raises:
        StaleDataError: Another save changed the goal that had the rest.
    """
    money = goal_money_of([goal.account], ctx)[goal.account_id]
    holder = money.the_rest
    if holder is not None:
        holder.put_in_by_hand = apart_from_transfers(holder, money, ctx)
        holder.takes_the_rest = False
        # Written before the other takes it: an account never has two that do, in any order.
        db.session.flush()
    if takes:
        goal.put_in_by_hand = ZERO
        goal.takes_the_rest = True


def move(
    account: Account, amount: Decimal, ends: tuple[int | None, int | None], *,
    drawn_at: str, ctx: BalanceContext,
) -> str | None:
    """Move *amount* from one goal of *account* to another, or say why not.

    Args:
        account: The owner's account.
        amount: What to move, above zero.
        ends: The id of the goal it comes out of, then of the goal it goes into.  ``None`` is
            the money no goal has, where no goal takes the rest.
        drawn_at: The ``version`` of :func:`goal_money_of`'s answer the form was drawn with.
        ctx: The read pass.

    Returns:
        ``None`` once it is written, or the refusal, with nothing written: the goals changed
        since the form was drawn, an end is no goal of this account, both are one, or the first
        has less than *amount*.
    """
    money = goal_money_of([account], ctx)[account.id]
    if drawn_at != money.version:
        return (
            f"The goals of {account.name} changed after this page was opened, so nothing was "
            "moved. Look at what each one has now, and move it again if it still needs it."
        )
    by_id = {goal.id: goal for goal in money.goals}
    if money.the_rest is None:
        by_id[None] = None
    out_of, into = ends
    if out_of not in by_id or into not in by_id:
        return f"Choose two goals of {account.name}."
    if out_of == into:
        return "Choose two different goals."
    has = money.left if out_of is None else money.has[out_of]
    if amount > has:
        return _too_much(account, by_id[out_of], has)
    for goal, change in ((by_id[out_of], -amount), (by_id[into], amount)):
        if goal is not None and not goal.takes_the_rest:
            goal.put_in_by_hand += change
    return None


def _too_much(account: Account, goal: SavingsGoal | None, has: Decimal) -> str:
    """Say that a goal, or the money no goal has, holds only *has*."""
    if has <= ZERO:
        whose = f"No money of {account.name} is outside its goals" if goal is None else (
            f"{goal.name} has no money"
        )
        return f"{whose}, so there is none to move."
    whose = f"${has:,.2f} of {account.name} is in no goal" if goal is None else (
        f"{goal.name} has ${has:,.2f}"
    )
    return f"{whose}, so no more than that can move out of it."
