"""
Shekel Budget App -- One item of a name: how every door that adds money finds it

ruling#6571: "One row per name ... one item and one leftover amount in each account and
category".  ruling#7985: two purchases of one name show "in the same row and if in the same
paycheck the same box with their total".  So a door that adds money under a name asks here for
the item of that name before it makes one (step#6532).

**One name is one owner, account, direction, category and name**, letter case and outer
spaces aside (:func:`item_named`).  An item moved to another account is of the one it is on
now.  **An archived one still holds its name**: what is added under it goes on its row, and it
stays archived.

**Nothing else takes a name its owner has given an item** (:func:`name_in_use`): neither one
Shekel makes for itself, as a card's Interest, nor one being renamed.

Boundary discipline (``CLAUDE.md`` Architecture): plain data in, ORM rows and sentences out, no
Flask import, no write.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import ColumnElement, func

from app.extensions import db
from app.models.transaction_template import TransactionTemplate


@dataclass(frozen=True)
class ItemName:
    """What makes an item the one of its name.

    Attributes:
        user_id: Its owner.
        account_id: The account it is on now.
        transaction_type_id: Whether its money is spent or received.
        category_id: Its category, or ``None`` for one that has none yet.
        name: What it is called, as typed or as the bank says it.
    """

    user_id: int
    account_id: int
    transaction_type_id: int
    category_id: int | None
    name: str

    @classmethod
    def of(cls, item: TransactionTemplate) -> "ItemName":
        """Return what makes *item* the one of its name, made already or about to be."""
        return cls(
            user_id=item.user_id, account_id=item.newest_account_id,
            transaction_type_id=item.transaction_type_id,
            category_id=item.category_id, name=item.name,
        )


def _as_compared(name: ColumnElement[str] | str) -> ColumnElement[str]:
    """Return *name* as two names are compared: letter case and outer spaces aside."""
    return func.lower(func.btrim(name))


def item_named(
    wanted: ItemName, *, besides: TransactionTemplate | None = None,
) -> TransactionTemplate | None:
    """Return the item that is *wanted*, archived or not, or ``None`` where there is none.

    Args:
        wanted: The name asked for, its account and category the owner's own, which the door
            has checked.
        besides: One that is not asked about, being the one that takes the name.

    Returns:
        The item.  Of several, which only items made before step#6532 can be, the one that
        repeats, else the newest: the one that stays when they are joined.
    """
    return max(
        db.session.query(TransactionTemplate).filter(
            TransactionTemplate.user_id == wanted.user_id,
            TransactionTemplate.newest_account_id == wanted.account_id,
            TransactionTemplate.transaction_type_id == wanted.transaction_type_id,
            TransactionTemplate.category_id.is_not_distinct_from(wanted.category_id),
            _as_compared(TransactionTemplate.name) == _as_compared(wanted.name),
            TransactionTemplate.id.is_distinct_from(None if besides is None else besides.id),
        ),
        key=lambda item: (item.recurs, item.id),
        default=None,
    )


def name_in_use(
    wanted: ItemName, *, typed: bool, besides: TransactionTemplate | None = None,
) -> str | None:
    """Return why no item can be made, or renamed, to be *wanted*, or ``None``.

    Args:
        wanted: What the item would be.
        typed: Whether its owner typed the name and can type another.  Shekel names a card's
            own items and a tax return's itself, so there the item that holds the name has to
            give it up, or, archived, come back in the new one's place.
        besides: The item being renamed, which may keep its own name.

    Returns:
        The sentence, where the owner has another item of that name, archived or not.
    """
    held = item_named(wanted, besides=besides)
    if held is None:
        return None
    if held.is_active:
        have = f"You already have {held.name} on {held.newest_account.name}."
        way_out = "Rename it, then try again."
    else:
        have = f"You already have {held.name} in the Archived list on the Recurring page."
        way_out = "Bring it back or delete it there, then try again."
    return f"{have} {'Use another name.' if typed else way_out}"


__all__ = [
    "ItemName",
    "item_named",
    "name_in_use",
]
