"""
Shekel Budget App -- Which account each occurrence of an item moves money in

A bill moves money in one account and a transfer between two.  The item names the ones it is
on now, and its schedule keeps each earlier set with the last occurrence it held
(:mod:`app.models.ended_accounts`, step#5218, **ruling#5374**).  So "which account" is two
questions, and a reader asks one of them by name:

* **The account the item is on NOW** (:attr:`LineAccounts.newest`): what its form shows and an
  edit changes, what a list of items names, and what it moves in an ordinary month.
* **The account of ONE occurrence** (:meth:`LineAccounts.at`), by its place in the
  schedule's line: what a planned row is written on, and which account's balance counts it.

$1,200.00 of rent on the 1st, on Checking for its first two and on Savings from the third,
is on Savings now, and January's, at place 1, is on Checking.

**The item's own attributes are named** ``newest_...`` so that no reader takes one for the
other: a row says ``account_id`` and an item says ``newest_account_id``.  A form names an
account as a row does, and :func:`as_the_item_holds_them` is where what it posts takes the
item's names.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain values and rows in, plain
values out; no query, no write, no Flask symbol.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, NamedTuple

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


@dataclass(frozen=True)
class LineAccounts:
    """An item's accounts, for every occurrence of its line.

    Attributes:
        newest: The ones it is on now, for each occurrence past the last ended set.
        ended: Each earlier set as ``(the last place it held, the accounts)``, the earliest
            first.  Empty for an item that has never been moved, and for one that does not
            repeat, whose occurrences have no place.
    """

    newest: MoneyAccounts
    ended: tuple[tuple[int, MoneyAccounts], ...] = ()

    def at(self, place_in_line: int | None) -> MoneyAccounts:
        """Return the accounts of the occurrence at *place_in_line*.

        Args:
            place_in_line: Its place, or ``None`` for one its schedule does not name, which
                goes with the item.

        Returns:
            Those of the first set that had not ended by it, else :attr:`newest`.
        """
        if place_in_line is not None:
            for until_place, accounts in self.ended:
                if place_in_line <= until_place:
                    return accounts
        return self.newest


def accounts_of(definition: object) -> LineAccounts:
    """Return the accounts *definition* moves money in, now and at each earlier place.

    Args:
        definition: A transaction or transfer template, or what a form would leave one as
            (:class:`~app.services.recurring_definition.UnsavedDefinition`).  Read by the
            names all of them share, off the columns an edit writes and never a relationship
            it may have left stale.  ``None``, and anything that names no account (a payroll
            line, whose schedule says which paychecks carry it), moves none of its own.

    Returns:
        The :class:`LineAccounts`.
    """
    newest = MoneyAccounts(**{
        name: getattr(definition, attribute, None)
        for name, attribute in NEWEST_ACCOUNT_ATTRIBUTES.items()
    })
    rule = getattr(definition, "recurrence_rule", None)
    if rule is None:
        return LineAccounts(newest)
    # Only a bill's schedule can hold the first and only a transfer's the second.  Sorted
    # because a set the save in progress added stands last until the item is loaded again.
    return LineAccounts(newest, tuple(sorted(
        (ended.until_place, accounts_on(ended))
        for ended in (*rule.bill_ended_accounts, *rule.transfer_ended_accounts)
    )))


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
        model: ``Transaction`` or ``Transfer``.

    Returns:
        One column for a bill's row, two for a transfer's.
    """
    return tuple(
        getattr(model, name) for name in NEWEST_ACCOUNT_ATTRIBUTES if hasattr(model, name)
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
    "LineAccounts",
    "MoneyAccounts",
    "NEWEST_ACCOUNT_ATTRIBUTES",
    "accounts_of",
    "accounts_on",
    "as_the_item_holds_them",
    "newest_account_columns",
    "row_account_columns",
]
