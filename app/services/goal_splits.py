"""
Shekel Budget App -- Goal Splits: which goals of an account a transfer's money is for

A transfer and its definition each name a split for each side, or none
(:mod:`app.models.goal_split`, step#7072, **ruling#7654**), and this module reads them: which
ones a row names (:class:`SideGoals`), an account's splits (:func:`splits_of`), whether any
was made for a goal (:func:`has_named`), and what each goal gets of an amount (:func:`shares`).
**It makes one too** (:func:`split_for`), of the parts an owner chose, and is where they are
refused.  What a definition names on a day is :mod:`app.services.definition_goals`'s.

**One function shares out an amount**, whatever the amount is: what a transfer moved, what one
still planned will move, and what a repeat puts in each month.  A goal the split does not name
gets nothing from it here.  What no part takes is the goal's that has the rest of the account,
which is a subtraction made once for the whole account
(:mod:`app.services.savings_dashboard_service._goal_money`), never here.

No Flask imports.
"""

from collections.abc import Iterable, Sequence
from datetime import date
from decimal import Decimal
from typing import NamedTuple

from app.exceptions import NotFoundError, ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.goal_split import GoalSplit, GoalSplitPart
from app.models.savings_goal import SavingsGoal
from app.models.transfer import Transfer
from app.services.account_category import is_liability_account
from app.utils.money import ZERO, money_text


class SideGoals(NamedTuple):
    """The split each side of a transfer names, under the names a transfer holds them by.

    Attributes:
        from_goal_split_id: Which goals of the account the money leaves it is for; ``None`` for
            the one that has the rest of it.
        to_goal_split_id: Which goals of the account it goes to, likewise.
    """

    from_goal_split_id: int | None = None
    to_goal_split_id: int | None = None

    @classmethod
    def of(cls, row: object) -> "SideGoals":
        """Return the splits *row* names: a transfer, or a definition's earlier accounts."""
        return cls(*(getattr(row, side) for side in cls._fields))


class PartWanted(NamedTuple):
    """What an owner said one goal gets of a transfer.

    Attributes:
        goal_id: The goal.
        amount: What it gets, or ``None`` for what the other parts leave.
    """

    goal_id: int
    amount: Decimal | None


def side_split_id(named_by: Transfer | SideGoals, *, is_income: bool) -> int | None:
    """Return the split *named_by* names for the account its money goes to, or leaves.

    Args:
        named_by: A transfer, or what a definition names on the day one is due
            (:func:`app.services.definition_goals.goals_of`).
        is_income: Whether the side is the one the money arrives on.

    Returns:
        The split's id; ``None`` where the side names none, so its money is the goal's that
        has the rest of the account.
    """
    return named_by.to_goal_split_id if is_income else named_by.from_goal_split_id


def splits_of(account_ids: Iterable[int]) -> dict[int, GoalSplit]:
    """Return every split of *account_ids*, by its id, each with its parts.

    A side names a split of its own account by a key, but a definition moved to another account
    from a day on still has transfers on the one it left.  Those name none of the splits here,
    so a caller looks a side's up and takes a missing one as naming none.

    Args:
        account_ids: The accounts, each checked by the caller to be the owner's.
    """
    wanted = list(account_ids)
    if not wanted:
        return {}
    return {
        split.id: split for split in
        db.session.query(GoalSplit).filter(GoalSplit.account_id.in_(wanted))
    }


def parts_named(split_id: int | None) -> tuple[PartWanted, ...]:
    """Return what the split *split_id* gives each goal it names; nothing for ``None``."""
    if split_id is None:
        return ()
    return tuple(
        PartWanted(part.goal_id, part.amount)
        for part in db.session.query(GoalSplitPart).filter_by(goal_split_id=split_id)
    )


def split_for(account: Account, parts: Sequence[PartWanted]) -> GoalSplit | None:
    """Return the split of *account* that says *parts*, the one there is or a new one.

    **Found before it is made**, since a split is a value (:mod:`app.models.goal_split`): a
    transfer whose goals were not touched names the split it named, and is not written.

    Args:
        account: The owner's account the parts divide the money of.
        parts: What each goal gets, in any order.

    Returns:
        The split, flushed; ``None`` for no parts, which is the goal's that has the rest.

    Raises:
        NotFoundError: A part names a goal that is not one of *account*'s, is deleted, or is a
            debt's, which holds no money.
        ValidationError: One goal is named twice, two parts are what is left, or a part is no
            more than ``$0.00``.
    """
    if not parts:
        return None
    _refuse_parts(account, parts)
    wanted = set(parts)
    for split in splits_of([account.id]).values():
        if {PartWanted(part.goal_id, part.amount) for part in split.parts} == wanted:
            return split
    made = GoalSplit(user_id=account.user_id, account_id=account.id)
    db.session.add(made)
    # The parts name it, and its account, by its id.
    db.session.flush()
    made.parts = [
        GoalSplitPart(account_id=account.id, goal_id=part.goal_id, amount=part.amount)
        for part in parts
    ]
    db.session.flush()
    return made


def _refuse_parts(account: Account, parts: Sequence[PartWanted]) -> None:
    """Refuse *parts* that name a goal they may not, or say one thing twice (:func:`split_for`)."""
    named = {part.goal_id for part in parts}
    there = set() if is_liability_account(account) else {
        goal_id for (goal_id,) in db.session.query(SavingsGoal.id).filter(
            SavingsGoal.id.in_(named),
            SavingsGoal.account_id == account.id,
            SavingsGoal.user_id == account.user_id,
            SavingsGoal.is_active.is_(True),
        )
    }
    if named - there:
        raise NotFoundError(f"No savings goal {min(named - there)} on account {account.id}.")
    if len(named) < len(parts):
        raise ValidationError("Each goal can be named once. Give it one amount and save again.")
    amounts = [part.amount for part in parts if part.amount is not None]
    if len(amounts) < len(parts) - 1:
        raise ValidationError("Only one goal can have what is left of the transfer.")
    if any(amount <= ZERO for amount in amounts):
        raise ValidationError("Each goal's part has to be more than $0.00.")


def refuse_parts_over(
    parts: Sequence[PartWanted], amount: Decimal, *, since: date | None = None,
) -> None:
    """Refuse *parts* that come to more than the *amount* they are parts of.

    Asked where an owner types either one.  A transfer the bank took less of is not asked: what
    is left is then less, which :func:`shares` says.

    Args:
        parts: What each goal gets.
        amount: What the transfer moves, a magnitude.
        since: The day it moves that from, where the page shows another amount.

    Raises:
        ValidationError: They come to more.
    """
    taken = sum((part.amount for part in parts if part.amount is not None), ZERO)
    if taken > amount:
        raise ValidationError(
            f"The goals' parts come to {money_text(taken)}, more than the transfer's "
            f"{money_text(amount)}{'' if since is None else f' from {since:%b %-d, %Y}'}. "
            "Lower a part, or raise the amount."
        )


def has_named(goal: SavingsGoal) -> bool:
    """Whether any split was ever made with a part for *goal*, so a transfer was marked for it."""
    return db.session.query(GoalSplitPart.id).filter_by(goal_id=goal.id).first() is not None


def shares(amount: Decimal, split: GoalSplit | None) -> dict[int, Decimal]:
    """Return what each goal *split* names gets of *amount*.

    A part with an amount is that much of it, and the part with none is what the others leave.
    $250.00 split as $50.00 for one goal and what is left for another is 50.00 and 200.00; where
    the bank moved $240.00 it is 50.00 and 190.00.  Parts that come to more than the amount
    leave less than nothing: of $40.00, 50.00 and -10.00.

    Args:
        amount: What moved, signed into the account: money leaving is negative, and so is each
            share of it.
        split: The split the side names, or ``None``.

    Returns:
        ``{goal id: share}``, empty where the side names no split.  What no part takes is not in
        it.
    """
    if split is None:
        return {}
    sign = 1 if amount >= ZERO else -1
    got = {part.goal_id: sign * part.amount for part in split.parts if part.amount is not None}
    left = amount - sum(got.values(), ZERO)
    return got | {part.goal_id: left for part in split.parts if part.amount is None}
