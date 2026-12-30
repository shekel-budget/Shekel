"""
Shekel Budget App -- Transfer Service: which goals of each account a transfer is for

A transfer names a split of each of its two accounts, or none
(:mod:`app.models.goal_split`, step#7072, **ruling#7654**).  Four acts write it:

* **An update states one** (:func:`write_goals`), the owner's or his repeat's, after any change
  of account, which lets go of the split of a side it changes
  (``_endpoints._apply_endpoint_move``).
* **A save of the definition hands its new goals on** (:func:`write_definition_sides`), to
  each unpaid transfer that names what the definition named; one its owner picked goals for
  keeps them (:func:`~app.services.definition_goals.goals_followed`, a Decision on the card).
* **A goal picked on a one-time transfer is its definition's too**
  (:func:`restate_definition_goals`), as its category and its amount are.
* **One planned again takes its repeat's** (:func:`take_its_repeats_goals`, two Decisions):
  its payment undone, or cancelled until now.

**A paid transfer keeps the goals it was paid for** (another), whatever its definition says
next, but for the one transfer of a definition that never repeated: that is one item, paid or
not.

Which splits are there to name is :mod:`app.services.goal_splits`'s, and it refuses a goal that
is not the account's.  Flask-isolated like the rest of the package; nothing is flushed here.
"""

from collections.abc import Mapping

from app.extensions import db
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services.definition_accounts import (
    MoneyAccounts,
    accounts_of,
    accounts_on,
    write_accounts,
)
from app.services.definition_goals import (
    DefinitionSays,
    GoalsChange,
    goals_followed,
    goals_left_by,
    goals_of,
)
from app.services.goal_splits import SideGoals
from app.utils.balance_predicates import is_projected_clause
from app.utils.by_day import ByDay


def write_goals(xfer: Transfer, updates: Mapping[str, object]) -> None:
    """Write the splits *updates* states onto *xfer*; a side it does not state is left alone.

    Args:
        xfer: The transfer, on the accounts the act leaves it on.
        updates: What the act writes, by column name, each split one of its side's account.
    """
    for side in SideGoals._fields:
        if side in updates:
            setattr(xfer, side, updates[side])


def take_its_repeats_goals(xfer: Transfer) -> None:
    """Give *xfer*, about to be planned again, the goals its repeat has for its day.

    A change of a repeat's goals passes over a paid transfer and a cancelled one.  Paid early
    with $50.00 for Homeschool, its repeat made $100.00 since, and undone: $100.00.

    One its owner changed by hand keeps what it has, since nothing stored says whether that was
    its goals or its amount.  So does a side on an account the repeat has left, and one whose
    item does not repeat, which nothing marks as changed by hand.

    Args:
        xfer: The transfer, on the accounts and the day the act leaves it.
    """
    if not xfer.recurs or xfer.is_override:
        return
    write_goals(xfer, goals_followed(
        xfer, accounts_on(xfer), SideGoals.of(xfer),
        DefinitionSays.on(xfer.template, xfer.day_off_a_card),
    ))


def _those_it_speaks_for(definition: TransferTemplate) -> list[Transfer]:
    """Return *definition*'s transfers a change of its goals can reach, one hidden among them.

    The unpaid ones, and a paid one where it does not repeat and has no other.
    """
    every = db.session.query(Transfer).filter(
        Transfer.transfer_template_id == definition.id,
    ).order_by(Transfer.id)
    if not definition.recurs:
        first_two = every.limit(2).all()
        if len(first_two) == 1:
            return first_two
    return every.filter(is_projected_clause(Transfer)).all()


def write_definition_sides(
    definition: TransferTemplate, accounts: ByDay[MoneyAccounts],
    changes: Mapping[str, GoalsChange], *, of: MoneyAccounts,
) -> None:
    """Write a save's accounts and goals onto *definition*, its transfers' goals with them.

    Args:
        definition: The definition, before any write of either.  Written through the ORM.
        accounts: See :func:`~app.services.definition_goals.goals_left_by`, which works out the
            goals, as the two below are.
        changes: See there.
        of: See there.
    """
    goals = goals_left_by(definition, accounts, changes, of=of)
    _hand_goals_on(definition, accounts, goals)
    write_accounts(definition, accounts, goals)


def _hand_goals_on(
    definition: TransferTemplate, accounts: ByDay[MoneyAccounts], goals: ByDay[SideGoals],
) -> None:
    """Give *definition*'s transfers the goals a save leaves it naming, before it is written.

    **Before**, because which of them follow it is told by what it named until now.  $50.00 a
    transfer for Homeschool made $100.00: March's, whose amount he typed over, named the
    $50.00 and takes the $100.00, and April's, which he gave wholly to Homeschool, keeps that.

    A transfer the save moves to another account takes the goals of that one with it, from the
    pass that moves it.

    Args:
        definition: The definition, before any write of its accounts or its goals.
        accounts: What it is on after the save.
        goals: Which goals its transfers are for after it.
    """
    if goals == goals_of(definition):
        return
    for xfer in _those_it_speaks_for(definition):
        due = xfer.day_off_a_card
        write_goals(xfer, goals_followed(
            xfer, accounts_on(xfer), goals_of(definition).on(due),
            DefinitionSays(accounts.on(due), goals.on(due)),
        ))


def restate_definition_goals(
    xfer: Transfer, updates: Mapping[str, object], *, placed: bool,
) -> None:
    """Take the goals picked on a placed transfer to its definition and its unpaid siblings.

    A no-op for one already paid that is one of several: what it was for is its own.  And for
    one that states what the definition already says of its day, as an edit of the definition
    does through this door.

    Before the transfer's own fields are written, like ``_placed.refile_definition``, so the
    reads here flush no half-applied transfer.

    Args:
        xfer: The transfer being updated, before any write.
        updates: The update kwargs, read for the splits they state.
        placed: Whether *xfer* is a rule-less definition's, read by the caller before any write.
    """
    if not placed or updates.keys().isdisjoint(SideGoals._fields):
        return
    definition = xfer.template
    named = goals_of(definition).on(xfer.day_off_a_card)
    changes = {
        side: GoalsChange(updates[side]) for side in SideGoals._fields
        if side in updates and updates[side] != getattr(named, side)
    }
    if not changes or xfer not in _those_it_speaks_for(definition):
        return
    write_definition_sides(
        definition, accounts_of(definition), changes, of=accounts_on(xfer),
    )
