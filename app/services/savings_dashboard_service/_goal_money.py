"""
Shekel Budget App -- Savings Dashboard: what each goal has of its account's money.

The goals of one savings account divide it (step#7072, **ruling#7654**).  One goal has the rest:
the account's balance less what the others have.  Every other has what its owner put in it by
hand (:attr:`~app.models.savings_goal.SavingsGoal.put_in_by_hand`) and its share of each transfer
naming it (:mod:`app.services.goal_splits`).  An account of $2,150.00 with $600.00 put in Vacation
by hand and $50.00 of a $250.00 transfer sent for it is 650.00 for Vacation and 1,500.00 for the
goal with the rest.

**The goals come to the account because one of them is worked out from it.**  Money nobody named
a goal for, a dividend or a correction, is the rest's with nothing said.  Where the goal that had
the rest was deleted, what no goal has is :attr:`AccountGoals.left`.

**Both figures are the account's tile's**: the balance it shows, and the transfers inside that
balance on the day it is as of (:func:`~.._tile.tile_reading_on`,
:func:`app.services.balance_at.transfer_moves`).  So money is in no goal before it is in the
account, and is in one from the day it is.

**A month's money is divided the same way** (:func:`monthly_by_goal`): each repeating transfer
into the account by its own split, and the rest by subtraction.

No Flask imports.
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal

from app.extensions import db
from app.models.account import Account
from app.models.goal_split import GoalSplit
from app.models.savings_goal import SavingsGoal
from app.models.transfer_template import TransferTemplate
from app.services import balance_at, obligations_aggregator
from app.services.balance_at import BalanceContext
from app.services.definition_accounts import accounts_of, moves_money_in
from app.services.definition_goals import goals_of
from app.services.goal_splits import shares, side_split_id, splits_of
from app.services.savings_dashboard_service._tile import TileReading, tile_reading_on
from app.utils.money import ZERO, percent_complete, round_money


#: The order goals are drawn in: each account's together, the goal with the rest after those it
#: is the rest of, and otherwise as they were made.  Said, because PostgreSQL hands back a row
#: that was saved since after the others, so money moved between two goals would swap them.
GOAL_ORDER = (SavingsGoal.account_id, SavingsGoal.takes_the_rest, SavingsGoal.id)


@dataclass(frozen=True)
class GoalPart:
    """One stretch of an account's bar: a goal's part of its money, or the money no goal has.

    Attributes:
        goal: The goal, or ``None`` for the money no goal has.
        has: What it has, which can be below zero.
        width_pct: Its share of the bar, of 100: of what every part above zero has together, so
            a part below zero has none and the bar is never longer than it is drawn.
    """

    goal: SavingsGoal | None
    has: Decimal
    width_pct: Decimal


@dataclass(frozen=True)
class AccountGoals:
    """One savings account's money, divided between its active goals.

    Attributes:
        reading: The account's balance as its tile shows it, and the day it is as of.
        goals: Its active goals, as they are drawn: the one with the rest is last
            (:data:`GOAL_ORDER`).
        has: What each active goal has, by its id.  Any can be below zero: the goal with the
            rest, once the account holds less than the others have, and another once more has
            left it than it had.
        left: What no goal has: ``0.00`` where one takes the rest.
    """

    reading: TileReading
    goals: tuple[SavingsGoal, ...]
    has: dict[int, Decimal]
    left: Decimal

    @property
    def is_shared(self) -> bool:
        """Whether the account's money is in more than one place: two goals, or a goal and none.

        A goal alone that has all of its account needs nothing said of how they divide it.
        """
        return len(self.goals) > 1 or self.left != ZERO

    @property
    def parts(self) -> list[GoalPart]:
        """What the account's bar draws, in order: each goal, then what no goal has, if any."""
        held = [(goal, self.has[goal.id]) for goal in self.goals]
        if self.left != ZERO:
            held.append((None, self.left))
        whole = sum((has for _, has in held if has > ZERO), ZERO)
        return [
            GoalPart(goal=goal, has=has, width_pct=percent_complete(has, whole))
            for goal, has in held
        ]

    @property
    def the_rest(self) -> SavingsGoal | None:
        """The goal with everything no other has, or ``None`` where none takes it."""
        return next((goal for goal in self.goals if goal.takes_the_rest), None)

    @property
    def version(self) -> str:
        """Which goals these are and each one's version, as a form that moves money carries it.

        Another once any of them was saved, one was deleted or one was added, so a form drawn
        before that, a second press of its button included, can be told from one drawn since.
        """
        return ",".join(
            f"{goal.id}:{goal.version_id}" for goal in sorted(self.goals, key=lambda goal: goal.id)
        )

    @property
    def over(self) -> Decimal:
        """What the goals above zero have between them past what the account holds.

        ``0.00`` while nothing is below zero.  An account of $1,600.00 whose goals have 2,000.00
        and -400.00 is 400.00 over.
        """
        return -sum((has for has in (*self.has.values(), self.left) if has < ZERO), ZERO)


def goal_money_of(
    accounts: Iterable[Account], ctx: BalanceContext,
) -> dict[int, AccountGoals]:
    """Return the money of each of *accounts* divided between its active goals, by its id.

    :func:`divided` for a caller that holds neither the goals nor the balances: the goal form,
    and the acts on a goal's money.

    Args:
        accounts: Accounts of the pass's owner, none a debt.
        ctx: The read pass.
    """
    readings = {
        account.id: tile_reading_on(account, ctx, ctx.as_of) for account in accounts
    }
    if not readings:
        return {}
    return divided(
        db.session.query(SavingsGoal).filter(
            SavingsGoal.user_id == ctx.user_id,
            SavingsGoal.account_id.in_(readings),
            SavingsGoal.is_active.is_(True),
        ).order_by(*GOAL_ORDER),
        readings, ctx,
    )


def apart_from_transfers(goal: SavingsGoal, money: AccountGoals, ctx: BalanceContext) -> Decimal:
    """Return what *goal* has that no transfer naming it brought.

    What it must hold as put in by hand to go on showing the figure it shows, once it no longer
    has the rest: $1,207.16 of which $200.00 came by transfers marked for it is 1,007.16.

    Args:
        goal: One of the goals of *money*.
        money: Its account's money, read in *ctx* with nothing changed since.
        ctx: The read pass.
    """
    brought = _brought_by_transfers(
        goal.account, money.reading, splits_of([goal.account_id]), ctx,
    )
    return round_money(money.has[goal.id] - brought.get(goal.id, ZERO))


def divided(
    goals: Iterable[SavingsGoal], readings: Mapping[int, TileReading], ctx: BalanceContext,
) -> dict[int, AccountGoals]:
    """Return each account's money divided between its goals, by the account's id.

    Args:
        goals: Every active goal of each account in *readings*, none on a debt.  One left out
            would have its money counted as the rest's.
        readings: Each account's balance as its tile shows it, and the day.
        ctx: The read pass the readings were made in.

    Raises:
        AmountUnresolvable: As :func:`app.services.balance_at.transfer_moves`.
    """
    by_account: dict[int, list[SavingsGoal]] = {account_id: [] for account_id in readings}
    for goal in goals:
        by_account[goal.account_id].append(goal)
    splits = splits_of(readings)
    money: dict[int, AccountGoals] = {}
    for account_id, reading in readings.items():
        its_goals = by_account[account_id]
        has, left = _divide(
            reading.held, its_goals, _own_money(its_goals, reading, splits, ctx),
        )
        money[account_id] = AccountGoals(
            reading=reading, goals=tuple(its_goals), has=has, left=left,
        )
    return money


def _own_money(
    goals: list[SavingsGoal], reading: TileReading, splits: Mapping[int, GoalSplit],
    ctx: BalanceContext,
) -> dict[int, Decimal]:
    """Return what each goal of one account was given, by hand and by the transfers naming it.

    Args:
        goals: The account's active goals.
        reading: The account's balance and the day it is as of, which is the last day a
            transfer counts from.
        splits: The account's splits, by id.
        ctx: The read pass.

    Returns:
        ``{goal id: money}``, UNROUNDED, with a goal that was deleted among them where a
        transfer still names it.  Where the only goal takes the rest, nothing was asked: it has
        the balance.
    """
    own = {goal.id: goal.put_in_by_hand for goal in goals}
    if all(goal.takes_the_rest for goal in goals):
        return own
    brought = _brought_by_transfers(goals[0].account, reading, splits, ctx)
    return {
        goal_id: own.get(goal_id, ZERO) + brought.get(goal_id, ZERO)
        for goal_id in own.keys() | brought.keys()
    }


def _brought_by_transfers(
    account: Account, reading: TileReading, splits: Mapping[int, GoalSplit], ctx: BalanceContext,
) -> dict[int, Decimal]:
    """Return what the transfers naming each goal of *account* moved, by *reading*'s day.

    Returns:
        ``{goal id: money}``, less than nothing where more left it than came, and nothing for a
        goal no transfer names.
    """
    brought: dict[int, Decimal] = defaultdict(Decimal)
    for move in balance_at.transfer_moves(account, reading.on, ctx):
        for goal_id, share in shares(move.amount, splits.get(move.split_id)).items():
            brought[goal_id] += share
    return dict(brought)


def monthly_by_goal(goals: Iterable[SavingsGoal], ctx: BalanceContext) -> dict[int, Decimal]:
    """Return what the repeating transfers into its account put in each goal a month.

    Every definition priced and filtered as the Recurring page's totals are
    (:func:`app.services.obligations_aggregator.committed_monthly_shares`), on the pass's one
    day, which also says which account each goes to and which goals it is for.  A transfer out
    of the account lowers no goal's figure here, as it never lowered the account's.

    Args:
        goals: Every active goal of each of their accounts, none on a debt.
        ctx: The read pass.

    Returns:
        ``{goal id: monthly}``, ``0.00`` where nothing repeats into it.

    Raises:
        AmountUnresolvable: A definition has no price on the pass's day.
    """
    by_account: dict[int, list[SavingsGoal]] = defaultdict(list)
    for goal in goals:
        by_account[goal.account_id].append(goal)
    splits = splits_of(by_account)

    def _into(template: TransferTemplate) -> int:
        """The account *template* pays into on the pass's day."""
        return accounts_of(template).on(ctx.as_of).to_account_id

    def _share_out(template: TransferTemplate, amount: Decimal) -> dict[tuple, Decimal]:
        """Key the whole of *amount* by the account, and each goal's share by the goal."""
        account_id = _into(template)
        split = splits.get(
            side_split_id(goals_of(template).on(ctx.as_of), is_income=True),
        )
        return {(account_id, None): amount} | {
            (account_id, goal_id): share for goal_id, share in shares(amount, split).items()
        }

    totals = obligations_aggregator.committed_monthly_shares(
        _transfers_into(by_account, ctx), ctx, _share_out,
    )
    monthly: dict[int, Decimal] = {}
    for account_id, its_goals in by_account.items():
        own = {goal.id: totals.get((account_id, goal.id), ZERO) for goal in its_goals}
        monthly |= _divide(totals.get((account_id, None), ZERO), its_goals, own)[0]
    return monthly


def _transfers_into(
    account_ids: Iterable[int], ctx: BalanceContext,
) -> list[TransferTemplate]:
    """Return the owner's active transfer definitions paying into *account_ids* on the pass's day.

    One statement for every account, so a page of goals costs one.
    """
    wanted = set(account_ids)
    if not wanted:
        return []
    return [
        template for template in db.session.query(TransferTemplate).filter(
            TransferTemplate.user_id == ctx.user_id,
            moves_money_in(TransferTemplate, *wanted),
            TransferTemplate.is_active.is_(True),
        )
        if accounts_of(template).on(ctx.as_of).to_account_id in wanted
    ]


def _divide(
    whole: Decimal, goals: Iterable[SavingsGoal], own: Mapping[int, Decimal],
) -> tuple[dict[int, Decimal], Decimal]:
    """Divide *whole* between *goals*: each its own, and the rest to the goal that takes it.

    What *own* holds for a goal not in *goals*, one deleted, is the rest's, and so is what it
    holds for the goal that takes the rest, which has that by the subtraction.

    Returns:
        What each goal has, by its id, in whole cents; and what is left where none takes the
        rest.  The two come to *whole*, in whole cents, exactly.
    """
    has = {
        goal.id: round_money(own[goal.id]) for goal in goals if not goal.takes_the_rest
    }
    left = round_money(whole) - sum(has.values(), ZERO)
    for goal in goals:
        if goal.takes_the_rest:
            has[goal.id], left = left, round_money(ZERO)
    return has, left
