"""
Shekel Budget App -- Goal Splits: which goals of an account a transfer's money is for

A transfer and its definition each name a split for each side, or none
(:mod:`app.models.goal_split`, step#7072, **ruling#7654**), and this module reads them: which
one a side names (:func:`side_split_id`), an account's splits (:func:`splits_of`), whether any
was made for a goal (:func:`has_named`), and what each goal gets of an amount (:func:`shares`).

**One function shares out an amount**, whatever the amount is: what a transfer moved, what one
still planned will move, and what a repeat puts in each month.  A goal the split does not name
gets nothing from it here.  What no part takes is the goal's that has the rest of the account,
which is a subtraction made once for the whole account
(:mod:`app.services.savings_dashboard_service._goal_money`), never here.

No Flask imports.
"""

from collections.abc import Iterable
from decimal import Decimal

from app.extensions import db
from app.models.goal_split import GoalSplit, GoalSplitPart
from app.models.savings_goal import SavingsGoal
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.utils.money import ZERO


def side_split_id(named_by: Transfer | TransferTemplate, *, is_income: bool) -> int | None:
    """Return the split *named_by* names for the account its money goes to, or leaves.

    Args:
        named_by: A transfer, or the definition of one.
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
