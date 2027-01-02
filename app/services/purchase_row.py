"""
Shekel Budget App -- A name or category typed on one purchase: which row it goes in

**Only that purchase moves** (step#6532, a Decision): one Amazon purchase renamed Books leaves
the other eight in the Amazon row, where a rename used to take all nine.  The row it goes in is
the item of that name (:mod:`app.services.item_of_a_name`), made where there is none.  The whole
row is renamed on a page of its own (:mod:`app.routes.templates.whole_row`).

**An item's only purchase keeps its item, renamed**, unless another has the name already: the
two would be one row of two items.  So does a name that differs in letter case alone, which is
still its item's, and any on an item Shekel runs itself, as a card's Interest is one item
whatever it is called (ruling#5812).

**What was paid, and when, stays as it is.**  A purchase takes its new item's name, category and
answer for money left over, and nothing recorded of its money changes.

**Money carried in or out holds a purchase where it is** (:func:`is_held_by_a_carry`): the two
paychecks' amounts are one item's (``fk_transactions_rolled_into``), and a name typed on one
asks nothing of the other.

Boundary discipline (``CLAUDE.md`` Architecture): ORM rows in, sentences out, no Flask import.
:func:`put_in` MUTATES and FLUSHES and does NOT commit.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services import definition_delete, recurrence_engine, statement_match
from app.services.item_of_a_name import ItemName, item_named
from app.services.leftover_setting_service import what_only_an_envelope_holds
from app.services.one_off import (
    OneOffToPlace,
    item_for,
    refusal_of_one_it_runs,
    refusal_to_add_to,
)
from app.utils.balance_predicates import is_projected

#: What a save can type of a purchase that says which row it is in.
ROW_FIELDS = frozenset({"name", "category_id"})


@dataclass(frozen=True)
class RowAskedFor:
    """The row a name or category typed on a purchase puts it in.

    Attributes:
        typed: What the save changes of the two, by field.
        name: The name it then has.
        category_id: The category it then has, or ``None`` where it has none yet.
        another: The item that has them and is not the purchase's own, or ``None``.
        renames_its_item: Whether the purchase stays in its item, which takes *typed*.
    """

    typed: Mapping[str, object]
    name: str
    category_id: int | None
    another: TransactionTemplate | None
    renames_its_item: bool

    @property
    def joins_another(self) -> bool:
        """Whether the purchase goes in an item there already, whose settings it takes."""
        return self.another is not None and not self.renames_its_item


@dataclass(frozen=True)
class SavedWith:
    """What else the save of a name leaves the purchase with.

    Attributes:
        day: The day it is due with no card dating it later.
        is_envelope: Whether it is money set aside there, by the item it ends in.
        leftover_answer_id: What a new item says happens to money left over.
        companion_visible: Whether a companion sees a new item's rows.
    """

    day: date
    is_envelope: bool
    leftover_answer_id: int
    companion_visible: bool


def is_held_by_a_carry(purchase: Transaction) -> bool:
    """Whether *purchase* has to stay in its row, money left over having moved in or out.

    Args:
        purchase: A row no schedule wrote.

    Returns:
        ``True`` where another paycheck's amount of its item is tied to it, but for an item
        Shekel runs itself, whose every row takes the name typed on one.
    """
    if is_one_shekel_runs(purchase):
        return False
    return purchase.rolled_into_id is not None or bool(purchase.carried_from)


def is_one_shekel_runs(purchase: Transaction) -> bool:
    """Whether the one-time item of *purchase* is one Shekel makes and prices the rows of.

    A name typed on any of its rows is the item's (ruling#5812).

    Args:
        purchase: The row.
    """
    item = purchase.template
    return not item.recurs and refusal_of_one_it_runs(item) is not None


def row_asked_for(
    purchase: Transaction, typed: Mapping[str, object],
) -> RowAskedFor | None:
    """Return the row a save puts *purchase* in, or ``None`` where it stays in its own.

    Args:
        purchase: A row no schedule wrote, before any write.
        typed: What the save states, by field.  A form posts back the name and category it
            was drawn with, which state nothing.
    """
    changed = {
        field: typed[field] for field in ROW_FIELDS
        if field in typed and typed[field] != getattr(purchase, field)
    }
    if not changed:
        return None
    name = changed.get("name", purchase.name)
    category_id = changed.get("category_id", purchase.category_id)
    found = item_named(ItemName(
        user_id=purchase.user_id, account_id=purchase.account_id,
        transaction_type_id=purchase.transaction_type_id,
        category_id=category_id, name=name,
    ))
    its_own = found is not None and found.id == purchase.template_id
    another = None if its_own else found
    return RowAskedFor(
        typed=changed, name=name, category_id=category_id, another=another,
        renames_its_item=is_one_shekel_runs(purchase) or its_own or (
            another is None and definition_delete.is_last_row_of_its_definition(purchase)
        ),
    )


def refusal_to_put_in(
    purchase: Transaction, row: RowAskedFor, saved: SavedWith,
) -> str | None:
    """Return why *purchase* cannot go in *row*, or ``None`` where it can.

    Args:
        purchase: The purchase, before any write.
        row: Where the save puts it.
        saved: What else the save leaves it with.
    """
    if row.renames_its_item:
        return None if row.another is None else (
            f"You already have {row.another.name} on {row.another.newest_account.name}. "
            "Use another name."
        )
    if is_held_by_a_carry(purchase):
        return (
            "Money left over was carried between this and another paycheck's "
            f"{purchase.name}, so the two stay in one row. You can rename the whole row."
        )
    if row.another is not None:
        refusal = refusal_to_add_to(
            row.another, account_id=purchase.account_id, day=saved.day,
        )
        if refusal is not None:
            return refusal
    held = None if saved.is_envelope else what_only_an_envelope_holds(purchase)
    return None if held is None else (
        f"{purchase.name} {held.by_the_row}, and {row.name} is a bill there, which holds "
        "none. Use another name."
    )


def put_in(purchase: Transaction, row: RowAskedFor, saved: SavedWith) -> None:
    """Take *purchase* out of its item and put it in *row*'s, dropping one left empty.

    For a row it leaves its own for: one that :attr:`~RowAskedFor.renames_its_item` is an edit
    of the item (:mod:`app.services.definition_edit`).

    **A merchant's answer that named the item left empty goes back to what its owner said**, a
    new envelope of the old name, before the item goes.

    Args:
        purchase: The purchase, which :func:`refusal_to_put_in` lets go there, where the save
            leaves it and on its day.
        row: Where it goes.
        saved: What else the save leaves it with.
    """
    left = purchase.template
    item = row.another
    if item is None:
        item = item_for(OneOffToPlace(
            user_id=purchase.user_id, account_id=purchase.account_id,
            transaction_type_id=purchase.transaction_type_id,
            name=row.name, category_id=row.category_id,
            leftover_answer_id=saved.leftover_answer_id,
            companion_visible=saved.companion_visible,
        ), saved.day)
    was_its_last = definition_delete.is_last_row_of_its_definition(purchase)
    purchase.template = item
    purchase.name, purchase.category_id = item.name, item.category_id
    db.session.flush()
    # Keyed by the item, and read through it: the choice made for a paycheck of the item left
    # is that item's still.
    db.session.expire(purchase, ["leftover_choice"])
    if is_projected(purchase):
        recurrence_engine.propagate_to_unruled_definition(item, [purchase])
    if was_its_last:
        statement_match.answer_by_name_again(left)
        definition_delete.permanently_delete_definition(left)


__all__ = [
    "ROW_FIELDS",
    "RowAskedFor",
    "SavedWith",
    "is_held_by_a_carry",
    "is_one_shekel_runs",
    "put_in",
    "refusal_to_put_in",
    "row_asked_for",
]
