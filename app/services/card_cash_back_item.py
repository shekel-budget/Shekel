"""
Shekel Budget App -- Is this a card's Cash back item, and where does it count?  Reads alone.

step#1038, ruling#5812: a card's Cash back item is an ordinary spending
envelope but for what its entries are, the cash back the card has redeemed.
Every door and reader that offers something an ordinary envelope takes (a
purchase filed into it, a merchant's answer naming it, a repeat, a set back to
Projected) asks here whether the envelope in hand is that one, by its
definition's id and never by its name, which the owner may change.

**A leaf of its own, under the writers.**  What makes the item and records a
redemption is :mod:`app.services.card_cash_back`, which closes a row through
``transaction_service`` and adds its entry through ``entry_service``; both of
those ask this question too, so it stands beneath all three and imports none.

Boundary discipline (``CLAUDE.md`` Architecture): ids and ORM rows in, plain
data out, no Flask import, no writes.
"""

from collections.abc import Iterable

from sqlalchemy.sql import ColumnElement

from app.extensions import db
from app.models.account import Account
from app.models.card_cash_back_item import CardCashBackItem
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate


def is_a_cash_back_item(template_id: int) -> bool:
    """Return whether a card names *template_id* as its Cash back item.

    The question every door asks that must treat the item as what it is: the
    definition's own edit form (which may not move it off its card, make it
    income or give it a repeat) and the edit that files it under a category
    (which every row of it follows, ``definition_edit``).  One indexed read
    (``uq_card_cash_back_items_transaction_template_id``).

    Args:
        template_id: A transaction definition's id, owner-checked by the
            caller.

    Returns:
        Whether a card's Cash back item is that definition.
    """
    return db.session.query(
        db.session.query(CardCashBackItem.id)
        .filter(CardCashBackItem.transaction_template_id == template_id)
        .exists()
    ).scalar()


def rows_of_cash_back(rows: Iterable[Transaction]) -> "frozenset[int]":
    """Return the ids of the *rows* that are a card's Cash back item's, in ONE read.

    Asked of every row a screen draws at once, so a grid of envelopes costs
    one read of the items and not one a row.  A row that tracks no purchases
    is never one (the item is an envelope), so a list holding none reads
    nothing.

    Args:
        rows: The rows, each with its definition loaded or loadable,
            owner-checked by the caller.

    Returns:
        The ids of those whose definition is a card's Cash back item.
    """
    definitions = {
        row.id: row.template_id for row in rows if row.tracks_purchases
    }
    if not definitions:
        return frozenset()
    items = {
        template_id for (template_id,) in
        db.session.query(CardCashBackItem.transaction_template_id).filter(
            CardCashBackItem.transaction_template_id.in_(
                set(definitions.values()),
            ),
        )
    }
    return frozenset(
        row_id for row_id, template_id in definitions.items()
        if template_id in items
    )


def holds_cash_back(row: Transaction) -> bool:
    """Return whether *row* is a card's Cash back item's: its entries are redemptions.

    :func:`rows_of_cash_back` asked of one row, for a door acting on it.

    Args:
        row: The row, owner-checked by the caller.

    Returns:
        Whether its definition is a card's Cash back item.
    """
    return bool(rows_of_cash_back([row]))


def cash_back_category_id(card: Account) -> "int | None":
    """Return the category *card*'s cash back counts under, or ``None`` for Uncategorized.

    Its Cash back item's, which every recorded redemption follows (ruling#5812), so
    one the card makes by itself is booked where its record will be (task#6167).
    One read, joined on ``uq_card_cash_back_items_card_account_id``.

    Args:
        card: The card, owner-checked by the caller.

    Returns:
        The ``budget.categories`` id, or ``None`` where the owner has picked none
        for the item, and before the card has one.
    """
    return (
        db.session.query(TransactionTemplate.category_id)
        .join(
            CardCashBackItem,
            CardCashBackItem.transaction_template_id == TransactionTemplate.id,
        )
        .filter(
            CardCashBackItem.card_account_id == card.id,
            CardCashBackItem.user_id == card.user_id,
        )
        .scalar()
    )


def not_a_cash_back_item(template_id: ColumnElement) -> ColumnElement:
    """Return the clause keeping the rows whose *template_id* no card's Cash back item is.

    For the reads that list the envelopes a purchase, a refund or a
    merchant's answer may name: the item takes the card's own redemptions and
    nothing else, so none of them offers it.

    Args:
        template_id: The definition's id column in the query being narrowed.

    Returns:
        A ``NOT EXISTS`` clause.
    """
    return ~(
        db.session.query(CardCashBackItem.id)
        .filter(CardCashBackItem.transaction_template_id == template_id)
        .exists()
    )


__all__ = [
    "cash_back_category_id",
    "holds_cash_back",
    "is_a_cash_back_item",
    "not_a_cash_back_item",
    "rows_of_cash_back",
]
