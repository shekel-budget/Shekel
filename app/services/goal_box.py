"""
Shekel Budget App -- Goal Box: what a page asks of which goals a transfer is for

A transfer's forms ask which goal of a savings account the money is for, or comes out of, where
the account has more than one (step#7072, **ruling#7655**).  This module says what that box
shows (:func:`box_of`), which accounts have one (:func:`goal_boxes`), and what a save of it
states (:func:`goals_stated`).

**A repeat's form lists each change of goals still to come** beside its box, which shows
today's (:attr:`GoalBox.planned`, a Decision on the card).

**What the box shows is what is kept.**  A transfer made while it shows Emergency Fund, which has
everything no other goal has, names Emergency Fund and stays its own when another goal is given
the rest later (a Decision on the card).  Only a transfer that named nothing goes on naming
nothing, for as long as nobody changes what its box shows.

Routes read the form and answer the refusals; no Flask imports.
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import NamedTuple

from app.extensions import db
from app.models.account import Account
from app.models.savings_goal import SavingsGoal
from app.models.transfer_template import TransferTemplate
from app.services import template_amount_service
from app.services.account_category import is_liability_account
from app.services.definition_goals import goals_of
from app.services.goal_splits import PartWanted, parts_named, refuse_parts_over, split_for


class PlannedGoals(NamedTuple):
    """A change of a repeat's goals still to come, as its form lists it.

    Attributes:
        starts: The first day due it is for.
        says: What it gives each goal, in words (:func:`in_words`).
    """

    starts: date
    says: str


@dataclass(frozen=True)
class GoalBox:
    """What the box for one account shows.

    Attributes:
        goals: The account's active goals, in no order: the template sorts the names it draws.
        amounts: What a split gives each goal it names an amount for, by the goal's id; empty
            where the money is all one goal's.
        all_to: The goal that has all of it, or ``None``: where it is split, and where it is no
            goal's.
        left_to: The goal that has what a split's amounts leave, or ``None`` for no goal, where
            none takes the rest of the account.
        planned: Each change still to come, the soonest first; empty but on a repeat's form.
    """

    goals: tuple[SavingsGoal, ...]
    amounts: Mapping[int, Decimal]
    all_to: SavingsGoal | None
    left_to: SavingsGoal | None
    planned: tuple[PlannedGoals, ...] = ()

    @property
    def is_split(self) -> bool:
        """Whether it shows an amount for a goal rather than one goal."""
        return bool(self.amounts)

    @property
    def parts(self) -> tuple[PartWanted, ...]:
        """What a save of the box untouched says."""
        last = self.left_to if self.is_split else self.all_to
        return (
            *(PartWanted(goal_id, amount) for goal_id, amount in self.amounts.items()),
            *(() if last is None else (PartWanted(last.id, None),)),
        )


class SideSaid(NamedTuple):
    """What a save says of one side of a transfer.

    Attributes:
        account: The owner's account the side is left on.
        parts: What the page says each goal of it gets, or ``None`` where it does not ask.
    """

    account: Account
    parts: Sequence[PartWanted] | None


def box_of(goals: Sequence[SavingsGoal], named: Sequence[PartWanted]) -> GoalBox:
    """Return the box of the account whose active *goals* these are, for what is *named*.

    A part naming a goal that was deleted is left out: its money is the rest's
    (``savings_dashboard_service._goal_money._divide``).  So is an amount of the goal that gets
    what is left, one given everything else since: the two are one goal's money.

    Args:
        goals: Every active goal of one account.
        named: What the transfer names there; empty for one naming nothing.
    """
    by_id = {goal.id: goal for goal in goals}
    there = {part.goal_id: part.amount for part in named if part.goal_id in by_id}
    the_rest = next((goal for goal in goals if goal.takes_the_rest), None)
    takes = next((by_id[goal_id] for goal_id, amount in there.items() if amount is None), the_rest)
    amounts = {
        goal_id: amount for goal_id, amount in there.items()
        if amount is not None and (takes is None or goal_id != takes.id)
    }
    return GoalBox(
        goals=tuple(goals), amounts=amounts, all_to=None if amounts else takes,
        left_to=takes if amounts else the_rest,
    )


def in_words(box: GoalBox) -> str:
    """Return what *box* says, as "$50.00 for Homeschool and what is left for Emergency Fund"."""
    if not box.is_split:
        return "no goal" if box.all_to is None else f"all of it for {box.all_to.name}"
    given = [
        f"${box.amounts[goal.id]:,.2f} for {goal.name}"
        for goal in sorted(box.goals, key=lambda goal: goal.name) if goal.id in box.amounts
    ]
    left_to = "no goal" if box.left_to is None else box.left_to.name
    return f"{', '.join(given)} and what is left for {left_to}"


def goal_boxes(
    accounts: Iterable[Account], named: Mapping[int, Sequence[PartWanted]],
) -> dict[int, GoalBox]:
    """Return the box of each of *accounts* that has one, by the account's id.

    An account has one where it has more than one goal (**ruling#7655**), and a debt has none:
    its goals hold no money.

    Args:
        accounts: The owner's accounts a page offers.
        named: What the transfer names of an account it is on now, by the account's id.
    """
    return {
        account_id: box_of(goals, named.get(account_id, ()))
        for account_id, goals in _goals_of(accounts).items() if len(goals) > 1
    }


def _goals_of(accounts: Iterable[Account]) -> dict[int, list[SavingsGoal]]:
    """Return the active goals of each of *accounts* that is no debt and has any, by its id."""
    by_account: dict[int, list[SavingsGoal]] = defaultdict(list)
    for goal in db.session.query(SavingsGoal).filter(
        SavingsGoal.account_id.in_(
            {account.id for account in accounts if not is_liability_account(account)},
        ),
        SavingsGoal.is_active.is_(True),
    ).order_by(SavingsGoal.id):
        by_account[goal.account_id].append(goal)
    return dict(by_account)


def goals_stated(
    sides: Mapping[str, SideSaid], held: Mapping[str, tuple[int, int | None]],
) -> dict[str, int | None]:
    """Return the split each side of a transfer is given by a save, for those it changes.

    A side whose page asked nothing is not in the answer, and neither is one whose box was
    saved as it is drawn for what the side names now: a transfer naming nothing goes on naming
    nothing.

    Args:
        sides: What the save says, by the name a transfer holds the side's split under
            (:class:`~app.services.goal_splits.SideGoals`).
        held: What the transfer or its definition holds before it, by the same names: each
            side's account and split.  Empty for a new one.

    Returns:
        ``{the side: its split's id}``, ``None`` for no goal's; each split flushed.

    Raises:
        NotFoundError: As :func:`~app.services.goal_splits.split_for`.
        ValidationError: As there.
    """
    stated: dict[str, int | None] = {}
    for side, (account, parts) in sides.items():
        if parts is None:
            continue
        account_id, split_id = held.get(side, (None, None))
        if account_id == account.id:
            shown = box_of(_goals_of([account]).get(account.id, ()), parts_named(split_id))
            if set(shown.parts) == set(parts):
                continue
        split = split_for(account, parts)
        stated[side] = None if split is None else split.id
    return stated


def refuse_goals_over_its_price(definition: TransferTemplate, since: date) -> None:
    """Refuse *definition* where its goals' parts come to more than it moves, from *since* on.

    Every price and every set of goals from that day is asked, because either can change on a
    day of its own: $50.00 of each for Homeschool is too much of a transfer that is $40.00 from
    June 1, though it is $250.00 until then.  One whose amount is worked out states no price,
    and is not asked: any it holds is from before it was, and prices nothing.

    Args:
        definition: The definition as a save leaves it.
        since: The first day due the save is for.

    Raises:
        ValidationError: They come to more on some day.
    """
    if not template_amount_service.owns_its_amount(definition):
        return
    goals = goals_of(definition)
    later = {
        version.effective_date for version in template_amount_service.amount_versions(definition)
        if version.effective_date is not None
    } | {until_day + timedelta(days=1) for until_day, _ in goals.ended}
    for day in (since, *sorted(day for day in later if day > since)):
        for split_id in goals.on(day):
            refuse_parts_over(
                parts_named(split_id), template_amount_service.amount_as_of(definition, day),
                since=None if day == since else day,
            )


__all__ = [
    "GoalBox",
    "PlannedGoals",
    "SideSaid",
    "box_of",
    "goal_boxes",
    "goals_stated",
    "in_words",
    "refuse_goals_over_its_price",
]
