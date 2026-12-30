"""
Shekel Budget App -- Which goals each transfer of a definition is for

A repeating transfer says which goals of each account its money is for
(:mod:`app.models.goal_split`, step#7072, **ruling#7654**), and the answer is dated as its two
accounts are (:mod:`app.services.definition_accounts`): the goals it names from here on, and
each earlier set with the last day it held (a Decision on the card).  $250.00 a month with
$50.00 for Homeschool, raised to $300.00 with $100.00 for it "from Mar 1", is $50.00 of
February's $250.00 and $100.00 of March's $300.00.

**A change of goals can wait for a later day, and then stands until its owner enters that day
again** (another): what he picks before it holds until it.  His form shows today's goals and
each change still to come (:func:`goals_shown`).

**A goal is one of an account, so where the account changes the goals do**
(:func:`goals_left_by`): a transfer moved to another account is for the goals named with it, or
for the one that has the rest there.

**A transfer whose goals its owner picked keeps them** (:func:`goals_followed`, another): every
other takes its definition's, one held for an amount he typed among them.  Nothing stored says
"picked", so it is told by what the transfer names: what its definition named for its day, or
something else.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain values and rows in, plain
values out; no query, no write, no Flask symbol.
"""

from collections.abc import Mapping
from datetime import date, timedelta
from typing import NamedTuple

from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services.definition_accounts import MoneyAccounts, accounts_of
from app.services.goal_splits import SideGoals
from app.utils.by_day import ByDay

#: ``{a side's split, as a transfer names it: the account it is a split of}``.
_ACCOUNT_OF = {
    "from_goal_split_id": "from_account_id",
    "to_goal_split_id": "to_account_id",
}


class GoalsChange(NamedTuple):
    """What a save makes the goals of one side of a definition's transfers.

    Attributes:
        split_id: Their split, ``None`` for the goal that has the rest.
        starts: The first day due it is for, or ``None`` for every day.
        shown_on: The day whose goals its page showed, or ``None`` where no page did: a change
            made by then gives way to this one, and one still to come after it stands.
    """

    split_id: int | None
    starts: date | None = None
    shown_on: date | None = None


class GoalsShown(NamedTuple):
    """What a definition's form shows of the goals of one side of its transfers.

    Attributes:
        split_id: The split of today's, or of the first day from today on that the side is on
            the account it ends on, which is the one the form shows.
        planned: Each later change of the goals of that account: the first day due it is for,
            and its split.
    """

    split_id: int | None
    planned: tuple[tuple[date, int | None], ...]


class DefinitionSays(NamedTuple):
    """What a definition says of one of its transfers, by the day it is due.

    Attributes:
        accounts: The two accounts it is between.
        goals: Which goals of each it is for.
    """

    accounts: MoneyAccounts
    goals: SideGoals

    @classmethod
    def on(cls, definition: TransferTemplate, day: date) -> "DefinitionSays":
        """Return what *definition* says of a transfer due *day*, no card dating it later."""
        return cls(accounts_of(definition).on(day), goals_of(definition).on(day))


def goals_of(definition: TransferTemplate) -> ByDay[SideGoals]:
    """Return which goals *definition*'s transfers are for, by the day each is due.

    Args:
        definition: The definition, read off the columns an edit writes.

    Returns:
        The newest set and each earlier one.
    """
    # Sorted for the reason ``accounts_of`` sorts them.
    return ByDay.of(SideGoals.of(definition), [
        (ended.until_day, SideGoals.of(ended)) for ended in sorted(
            definition.ended_accounts, key=lambda ended: ended.until_day,
        )
    ])


def goals_shown(definition: TransferTemplate, side: str, today: date) -> GoalsShown:
    """Return what *definition*'s form shows of the goals of *side* on *today*.

    $50.00 for Homeschool now and $100.00 from Mar 1 is the $50.00, with the $100.00 planned.
    One that does not repeat has no days: it is the one set it names.

    Args:
        definition: The definition, before any write.
        side: The side's split, as a transfer names it.
        today: The owner's day.
    """
    named = goals_of(definition).map(lambda goals: getattr(goals, side))
    if not definition.recurs:
        return GoalsShown(named.newest, ())
    on = accounts_of(definition).map(lambda accounts: getattr(accounts, _ACCOUNT_OF[side]))
    first = on.first_day(today, lambda account_id: account_id == on.newest)
    changes = ((until_day, until_day + timedelta(days=1)) for until_day, _split in named.ended)
    return GoalsShown(named.on(first), tuple(
        (day, named.on(day)) for before, day in changes
        if day > first and on.on(before) == on.on(day) == on.newest
    ))


def goals_left_by(
    definition: TransferTemplate, accounts: ByDay[MoneyAccounts],
    changes: Mapping[str, GoalsChange], *, of: MoneyAccounts,
) -> ByDay[SideGoals]:
    """Return the goals a save leaves *definition*'s transfers for, by day.

    **Each day keeps what it had, but for two kinds of day.**  One whose account the save
    changed takes the goals named for the new one, whatever day it is, or none.  One on the same
    account takes them from the day the change starts until the next change still to come.

    Args:
        definition: The definition, before any write of the save.
        accounts: What it is on after it (:func:`~app.services.definition_accounts.left_by`).
        changes: What the save makes each side's goals, by the name a transfer has its split
            under.  A side it does not hold is one the save says nothing of.
        of: The accounts those are splits of: the ones it is on from here on, for a save of the
            definition.

    Returns:
        The goals, by day.
    """
    held, named = accounts_of(definition), goals_of(definition)

    def _is_for(side: str, change: GoalsChange, day: date) -> bool:
        """Whether *change* is for a transfer due *day*, on the account it was on before."""
        if change.starts is None:
            return True
        if day < change.starts:
            return False
        account = _ACCOUNT_OF[side]
        begins = accounts.first_day(
            change.starts, lambda one: getattr(one, account) == getattr(of, account),
        )
        return named.map(lambda goals: getattr(goals, side)).since(day) <= max(
            begins, change.shown_on or begins,
        )

    def _side(side: str, day: date) -> int | None:
        """The split *side* names for a transfer due *day*."""
        on, was_on = (getattr(one.on(day), _ACCOUNT_OF[side]) for one in (accounts, held))
        change = changes.get(side)
        if change is not None and on == getattr(of, _ACCOUNT_OF[side]) and (
            on != was_on or _is_for(side, change, day)
        ):
            return change.split_id
        return getattr(named.on(day), side) if on == was_on else None

    def _on(day: date) -> SideGoals:
        """What a transfer due *day* is for."""
        return SideGoals(*(_side(side, day) for side in SideGoals._fields))

    last_days = {until_day for one in (held, accounts, named) for until_day, _ in one.ended} | {
        change.starts - timedelta(days=1)
        for change in changes.values() if change.starts is not None
    }
    return ByDay.of(_on(date.max), [(day, _on(day)) for day in sorted(last_days)])


def goals_followed(
    xfer: Transfer, on: MoneyAccounts, was: SideGoals, says: DefinitionSays,
) -> dict[str, int | None]:
    """Return the goals transfer *xfer* takes from its definition, of each side that takes them.

    A side takes them where it is left on the account they are goals of, and it either came there
    now or names what its definition named for it before.  One naming anything else was picked by
    its owner and is not in the answer.

    Args:
        xfer: A transfer of the definition, before any write.
        on: The accounts it is left on.
        was: What its definition named for it, on the day it was due.
        says: What its definition says of the day it is left due.

    Returns:
        ``{a side's split, as a transfer names it: the split}``.
    """
    return {
        side: getattr(says.goals, side) for side, account in _ACCOUNT_OF.items()
        if getattr(on, account) == getattr(says.accounts, account) and (
            getattr(xfer, account) != getattr(on, account)
            or getattr(xfer, side) == getattr(was, side)
        )
    }


__all__ = [
    "DefinitionSays",
    "GoalsChange",
    "GoalsShown",
    "goals_followed",
    "goals_left_by",
    "goals_of",
    "goals_shown",
]
