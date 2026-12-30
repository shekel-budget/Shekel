"""
Shekel Budget App -- Which account each bill of an item moves money in

A bill moves money in one account and a transfer between two.  The item names the ones it is
on from here on, and keeps each earlier set with the last day it held
(:mod:`app.models.ended_accounts`, step#5218, **ruling#5374**).  So "which account" is two
questions, and a reader asks one of them by name:

* **The account the item is on once every change has started** (``newest``): what its form
  shows and an edit changes, and what a list of items names.
* **The account of ONE bill** (:meth:`~app.utils.by_day.ByDay.on`), by the day it is due: what
  a planned row is written on, and which account's balance counts it.

$1,200.00 of rent on the 1st, moved to Savings "from Mar 1", is on Savings, and February's,
due Feb 1, is on Checking.  **A screen that shows an item as it stands, with no bill's day in
hand, asks for today's** (a Decision on the card), as it asks for today's price: what Checking
must cover each month holds the rent until Mar 1.

**The day is the one its schedule gives it, before a card dates it later** (a Decision on the
card): whether it is on a card is what the answer says.  An occurrence nothing has saved is
asked by :meth:`~app.services.recurrence.ResolvedRecurrence.day_off_a_card`, and a row by its
own :attr:`~app.models._due_date.DueDatedMixin.day_off_a_card`.

**The item's own attributes are named** ``newest_...`` so that no reader takes one for the
other: a row says ``account_id`` and an item says ``newest_account_id``.  A form names an
account as a row does, and :func:`as_the_item_holds_them` is where what it posts takes the
item's names.

**What a save leaves is worked out once** (:func:`left_by`), for the page that lists what it
would do and the save alike, and written once (:func:`write_accounts`), with the goals a
transfer is for (:mod:`app.services.definition_goals`): an earlier set keeps both.

**A planned row is on the accounts its item gives the day it is due**, so a pass that moves
one or the other moves the row (:func:`accounts_taken`), but for a row that is its owner's to
move (:func:`keeps_its_accounts`).

Services-boundary discipline (``CLAUDE.md`` Architecture): plain values and rows in, plain
values out; no query of its own, no Flask symbol.  :func:`write_accounts` alone writes, to the
item it is handed, and does not flush.
"""

from collections.abc import Mapping
from datetime import date, timedelta
from typing import Any, NamedTuple

from sqlalchemy import ColumnElement, or_

from app.models.ended_accounts import BillEndedAccount, TransferEndedAccounts
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services._recurrence_common import holds_a_note
from app.services.goal_splits import SideGoals
from app.utils.by_day import ByDay

#: What a bill says of goals, which are a transfer's alone.
NO_GOALS = ByDay(SideGoals())

#: ``{an account as a row and a form name it: as an item holds the one it is on now}``.  A
#: bill has the first alone and a transfer the other two.
NEWEST_ACCOUNT_ATTRIBUTES = {
    "account_id": "newest_account_id",
    "from_account_id": "newest_from_account_id",
    "to_account_id": "newest_to_account_id",
}


class MoneyAccounts(NamedTuple):
    """The account or accounts one occurrence moves money in.

    Attributes:
        account_id: A bill's, or an income's; ``None`` for a transfer.
        from_account_id: The one a transfer's money leaves; ``None`` for a bill.
        to_account_id: The one it goes to; ``None`` for a bill.
    """

    account_id: int | None = None
    from_account_id: int | None = None
    to_account_id: int | None = None

    @property
    def ids(self) -> tuple[int, ...]:
        """The accounts named, a transfer's source first.  None for a form still blank."""
        return tuple(account_id for account_id in self if account_id is not None)

    @property
    def destination_id(self) -> int | None:
        """The account a card would count the money on: a transfer's destination, else its own.

        A card is refused as a transfer's source
        (``transfer_service._validation._reject_unmodeled_source``), so only the account the
        money arrives at can be one.  ``None`` where a form has named no account yet.
        """
        return self.account_id if self.to_account_id is None else self.to_account_id


class EndedSet(NamedTuple):
    """An earlier set of an item nothing stores yet, named as a stored one is.

    What a form's preview of an edit reads
    (:class:`~app.services.recurring_definition.UnsavedDefinition`).

    Attributes:
        until_day: The last day it held.
        account_id: See :class:`MoneyAccounts`, as the two below are.
        from_account_id: See :class:`MoneyAccounts`.
        to_account_id: See :class:`MoneyAccounts`.
    """

    until_day: date
    account_id: int | None = None
    from_account_id: int | None = None
    to_account_id: int | None = None


def pays_its_account_from(definition: object, day: date) -> date:
    """Return the first day from *day* on that a transfer pays the account it pays now.

    *day* itself, unless a move onto that account is still to come: $300.00 a month into
    Savings, moved to a loan from Mar 1, pays the loan from Mar 1.

    Args:
        definition: See :func:`accounts_of`.
        day: The first day asked about.

    Returns:
        The day.
    """
    accounts = accounts_of(definition)
    return accounts.first_day(
        day, lambda one: one.to_account_id == accounts.newest.to_account_id,
    )


def accounts_of(definition: object) -> ByDay[MoneyAccounts]:
    """Return the accounts *definition* moves money in, for a bill due on any day.

    Args:
        definition: A transaction or transfer template, or what a form would leave one as
            (:class:`~app.services.recurring_definition.UnsavedDefinition`).  Read by the
            names all of them share, off the columns an edit writes and never a relationship
            it may have left stale.  ``None``, and anything that names no account (a payroll
            line, whose schedule says which paychecks carry it), moves none of its own.

    Returns:
        The newest set and each earlier one.  Two it keeps apart because a transfer's goals
        changed between them (:mod:`app.services.definition_goals`) are one here.
    """
    newest = MoneyAccounts(**{
        name: getattr(definition, attribute, None)
        for name, attribute in NEWEST_ACCOUNT_ATTRIBUTES.items()
    })
    # Sorted because a set the save in progress added stands last until the item is loaded
    # again.
    return ByDay.of(newest, [
        (ended.until_day, accounts_on(ended)) for ended in sorted(
            getattr(definition, "ended_accounts", ()), key=lambda ended: ended.until_day,
        )
    ])


def ended_sets(accounts: ByDay[MoneyAccounts]) -> tuple[EndedSet, ...]:
    """Return the earlier sets of *accounts*, named as an item keeps them."""
    return tuple(EndedSet(until_day, *held) for until_day, held in accounts.ended)


def moved(
    accounts: ByDay[MoneyAccounts], to: MoneyAccounts, starts: date | None,
) -> ByDay[MoneyAccounts]:
    """Return what an item on *accounts* is on once a save puts it on *to*.

    **With no day typed every bill of it moves** (**ruling#5375**), so nothing is kept of the
    account it was on.  **With one typed, those due from that day on do** (**ruling#5374**),
    and the account in force the day before is kept until then: that is the item's current one
    only where no other change was waiting.  "From Mar 12, Savings" and then "from Feb 10,
    Credit union" is Checking until Feb 9 and Credit union since.

    **Only the side its owner changed is changed**, in every stretch the save reaches (a
    Decision on the card).  $200.00 from Checking to Savings, to leave Credit union instead
    from May 1, sent to House fund with no day typed: Checking to House fund until Apr 30 and
    Credit union to House fund since.

    Args:
        accounts: What it is on before the save.
        to: What the save names.
        starts: The day typed, or ``None``.

    Returns:
        What it is on after it; *accounts* itself where the save changes neither side, so
        that a rename leaves a change still to come alone.
    """
    changed = {
        name: account_id for name, account_id in to._asdict().items()
        if account_id != getattr(accounts.newest, name)
    }
    if not changed:
        return accounts
    if starts is None:
        last_before, kept = date.min, ()
    else:
        last_before = starts - timedelta(days=1)
        kept = (
            *(ended for ended in accounts.ended if ended[0] < last_before),
            (last_before, accounts.on(last_before)),
        )
    return ByDay.of(to, (*kept, *(
        (until_day, held._replace(**changed))
        for until_day, held in accounts.ended if until_day > last_before
    )))


def left_by(
    definition: TransactionTemplate | TransferTemplate, stated: Mapping[str, Any],
) -> ByDay[MoneyAccounts]:
    """Return the accounts a save of *stated* leaves *definition* on (:func:`moved`).

    Args:
        definition: The item, before any write of the save.
        stated: What its form posted, by the names its controls have.  An account it does
            not mention stays, as one its form keeps locked does, and ``effective_from`` is
            the day typed beside the amount, absent where the box was left blank.
    """
    accounts = accounts_of(definition)
    return moved(accounts, MoneyAccounts(**{
        name: stated.get(name, held)
        for name, held in accounts.newest._asdict().items()
    }), stated.get("effective_from"))


def write_accounts(
    definition: TransactionTemplate | TransferTemplate, accounts: ByDay[MoneyAccounts],
    goals: ByDay[SideGoals],
) -> None:
    """Write *accounts* and *goals* onto *definition*, the one place an item's are written.

    **A set is kept for each last day of either**, since a goal is one of an account: which
    account the money was on and which goals of it are one fact of a day.

    A set kept under the day it had is written in place, since a new row for that day would
    meet the old one's key before it is deleted.

    Args:
        definition: The item.  Written through the ORM and not flushed.
        accounts: What it is on, every account the owner's.
        goals: Which goals of each a transfer is for, each a split of the account of its day;
            :data:`NO_GOALS` for a bill.
    """
    _set_those_it_has(definition, {
        NEWEST_ACCOUNT_ATTRIBUTES[name]: account_id
        for name, account_id in accounts.newest._asdict().items()
    } | goals.newest._asdict())
    stored = {ended.until_day: ended for ended in definition.ended_accounts}
    for until_day in sorted({day for one in (accounts, goals) for day, _ in one.ended}):
        row = stored.pop(until_day, None)
        if row is None:
            row = _ended_model(type(definition))(until_day=until_day)
            definition.ended_accounts.append(row)
        _set_those_it_has(
            row, accounts.on(until_day)._asdict() | goals.on(until_day)._asdict(),
        )
    for row in stored.values():
        definition.ended_accounts.remove(row)


def _set_those_it_has(row: object, values: Mapping[str, int | None]) -> None:
    """Set each of *values* on *row* that its table has a column for: a bill's has one account."""
    for name, value in values.items():
        if hasattr(type(row), name):
            setattr(row, name, value)


def _ended_model(model: type) -> type:
    """Return the table that keeps the earlier accounts of *model*'s items."""
    return TransferEndedAccounts if model is TransferTemplate else BillEndedAccount


def accounts_on(row: object) -> MoneyAccounts:
    """Return the accounts *row* sits on.

    Args:
        row: A ``Transaction``, a ``Transfer``, or a value that says where a pass leaves one:
            anything that names its accounts as a row does.

    Returns:
        The :class:`MoneyAccounts`.
    """
    return MoneyAccounts(**{
        name: getattr(row, name, None) for name in NEWEST_ACCOUNT_ATTRIBUTES
    })


def keeps_its_accounts(row: Transaction | Transfer) -> bool:
    """Whether *row* stays where it is when its item, or a new day, would move it.

    Args:
        row: An unpaid row of an item.

    Returns:
        ``True`` for one its owner changed by hand, which is asked about first
        (**ruling#3230**), and for a transfer holding a note, which a save keeps and names
        (step#6577 owns that).
    """
    return row.is_override or (isinstance(row, Transfer) and holds_a_note(row))


def accounts_taken(row: Transaction | Transfer, due: date) -> MoneyAccounts:
    """Return the accounts a pass leaves unpaid *row* on, *due* once it has run.

    Args:
        row: A row of an item, before any write.
        due: The day it is due then with no card dating it later.

    Returns:
        The item's for that day, or the row's own where it keeps them.
    """
    if keeps_its_accounts(row):
        return accounts_on(row)
    return accounts_of(row.template).on(due)


def newest_account_columns(model: type) -> tuple:
    """Return *model*'s columns naming an account its items are on now.

    Args:
        model: ``TransactionTemplate`` or ``TransferTemplate``.

    Returns:
        One column for a bill's, two for a transfer's, for a query that finds the items of
        an account.
    """
    return tuple(
        getattr(model, attribute) for attribute in NEWEST_ACCOUNT_ATTRIBUTES.values()
        if hasattr(model, attribute)
    )


def row_account_columns(model: type) -> tuple:
    """Return *model*'s columns naming an account its rows sit on.

    Args:
        model: ``Transaction`` or ``Transfer``, or the table of either's earlier accounts,
            which names them as a row does.

    Returns:
        One column for a bill's row, two for a transfer's.
    """
    return tuple(
        getattr(model, name) for name in NEWEST_ACCOUNT_ATTRIBUTES if hasattr(model, name)
    )


def moves_money_in(
    model: type[TransactionTemplate] | type[TransferTemplate], *account_ids: int,
) -> ColumnElement[bool]:
    """Return the criterion for *model*'s items with a bill on *account_ids*, now or before.

    Args:
        model: The kind of item.
        account_ids: The accounts, one or more.

    Returns:
        True of an item that is on one of them, and of one that was up to a day.  Which day is
        asked of the item itself (:func:`accounts_of`).
    """
    ended = _ended_model(model)
    return or_(
        *(column.in_(account_ids) for column in newest_account_columns(model)),
        model.ended_accounts.any(or_(*(
            column.in_(account_ids) for column in row_account_columns(ended)
        ))),
    )


def as_the_item_holds_them(stated: Mapping[str, Any]) -> dict[str, Any]:
    """Return *stated* with each account under the name an item holds it by.

    **A definition is written from a form through here**: an ``account_id`` set on one
    would be kept nowhere and raise nothing, since a mapped class takes any attribute.

    Args:
        stated: What a form posted, by the names its controls have.

    Returns:
        The same, every other field as it was.
    """
    return {
        NEWEST_ACCOUNT_ATTRIBUTES.get(name, name): value for name, value in stated.items()
    }


__all__ = [
    "EndedSet",
    "MoneyAccounts",
    "NEWEST_ACCOUNT_ATTRIBUTES",
    "NO_GOALS",
    "accounts_of",
    "accounts_on",
    "accounts_taken",
    "as_the_item_holds_them",
    "ended_sets",
    "keeps_its_accounts",
    "left_by",
    "moved",
    "moves_money_in",
    "newest_account_columns",
    "row_account_columns",
    "write_accounts",
]
