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
due Feb 1, is on Checking.

**The day is the one its schedule gives it, before a card dates it later** (a Decision on the
card): whether it is on a card is what the answer says.  An occurrence nothing has saved is
asked by :meth:`~app.services.recurrence.ResolvedRecurrence.day_off_a_card`, and a row by its
own :attr:`~app.models._due_date.DueDatedMixin.day_off_a_card`.

**The item's own attributes are named** ``newest_...`` so that no reader takes one for the
other: a row says ``account_id`` and an item says ``newest_account_id``.  A form names an
account as a row does, and :func:`as_the_item_holds_them` is where what it posts takes the
item's names.

**What a save leaves is worked out once** (:func:`moved`), for the page that lists what it
would do and the save alike, and written once (:func:`write_accounts`).

Services-boundary discipline (``CLAUDE.md`` Architecture): plain values and rows in, plain
values out; no query of its own, no Flask symbol.  :func:`write_accounts` alone writes, to the
item it is handed, and does not flush.
"""

from collections.abc import Mapping
from datetime import date, timedelta
from typing import Any, NamedTuple

from sqlalchemy import ColumnElement, or_

from app.models.ended_accounts import BillEndedAccount, TransferEndedAccounts
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.utils.by_day import ByDay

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


def accounts_of(definition: object) -> ByDay[MoneyAccounts]:
    """Return the accounts *definition* moves money in, for a bill due on any day.

    Args:
        definition: A transaction or transfer template, or what a form would leave one as
            (:class:`~app.services.recurring_definition.UnsavedDefinition`).  Read by the
            names all of them share, off the columns an edit writes and never a relationship
            it may have left stale.  ``None``, and anything that names no account (a payroll
            line, whose schedule says which paychecks carry it), moves none of its own.

    Returns:
        The newest set and each earlier one.
    """
    newest = MoneyAccounts(**{
        name: getattr(definition, attribute, None)
        for name, attribute in NEWEST_ACCOUNT_ATTRIBUTES.items()
    })
    # Sorted because a set the save in progress added stands last until the item is loaded
    # again.
    return ByDay(newest, tuple(
        (ended.until_day, accounts_on(ended)) for ended in sorted(
            getattr(definition, "ended_accounts", ()), key=lambda ended: ended.until_day,
        )
    ))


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


def write_accounts(
    definition: TransactionTemplate | TransferTemplate, accounts: ByDay[MoneyAccounts],
) -> None:
    """Write *accounts* onto *definition*, the one place an item's are written.

    A set kept under the day it had is written in place, since a new row for that day would
    meet the old one's key before it is deleted.

    Args:
        definition: The item.  Written through the ORM and not flushed.
        accounts: What it is on, every account the owner's.
    """
    for name, account_id in accounts.newest._asdict().items():
        attribute = NEWEST_ACCOUNT_ATTRIBUTES[name]
        if hasattr(type(definition), attribute):
            setattr(definition, attribute, account_id)
    stored = {ended.until_day: ended for ended in definition.ended_accounts}
    for until_day, held in accounts.ended:
        row = stored.pop(until_day, None)
        if row is None:
            row = _ended_model(type(definition))(until_day=until_day)
            definition.ended_accounts.append(row)
        for name, account_id in held._asdict().items():
            if hasattr(type(row), name):
                setattr(row, name, account_id)
    for row in stored.values():
        definition.ended_accounts.remove(row)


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
    model: type[TransactionTemplate] | type[TransferTemplate], account_id: int,
) -> ColumnElement[bool]:
    """Return the criterion for *model*'s items with a bill on *account_id*, now or before.

    Args:
        model: The kind of item.
        account_id: The account.

    Returns:
        True of an item that is on it, and of one that was up to a day.
    """
    ended = _ended_model(model)
    return or_(
        *(column == account_id for column in newest_account_columns(model)),
        model.ended_accounts.any(or_(*(
            column == account_id for column in row_account_columns(ended)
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
    "accounts_of",
    "accounts_on",
    "as_the_item_holds_them",
    "ended_sets",
    "moved",
    "moves_money_in",
    "newest_account_columns",
    "row_account_columns",
    "write_accounts",
]
