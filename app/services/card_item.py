"""
Shekel Budget App -- A card's own items: which definitions they are, their words, their maker

A credit card owns up to three items (:class:`~app.models.card_item.CardItem`):
its Cash back (step#1038, ruling#5568), its Interest and its Fees (step#1247,
ruling#6719: "One table and one set of rules for all three").  Each is an
ordinary spending envelope but for what its entries are, money the card itself
moved.  Every door and reader that offers something an ordinary envelope takes
(a purchase filed into it, a merchant's answer naming it, a repeat, a set back
to Projected) asks here which of a card's items the envelope in hand is, by its
definition's id and never by its name, which the owner may change.

**One lookup and one maker for the three.**  What tells them apart is the kind
(:class:`~app.enums.CardItemKindEnum`) and nothing else here asks more: the
kind picks the words a sentence is said in (:data:`CARD_ITEM_WORDS`), and a
rule that holds for one kind alone stands with that kind's own code
(:mod:`app.services.card_cash_back`).

**What the three share** (step#1247's decision on it): an item stays on its
card, budgets nothing, never repeats, and its rows stay paid.  A row still
Projected holds back what is left of its budget, and money coming back raises
what is left: a $29.00 late fee given back under a $0.00 row would hold $29.00
back again, and the card would owe $29.00 too much.

**A leaf, under the writers.**  What records a redemption is
:mod:`app.services.card_cash_back`, which closes a row through
``transaction_service`` and adds its entry through ``entry_service``; both of
those ask which item a row is of, so this stands beneath all three and imports
none.

Boundary discipline (``CLAUDE.md`` Architecture): ids and ORM rows in, plain
data out, no Flask import.  :func:`card_item_for` alone writes: it MUTATES and
FLUSHES and does NOT commit.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy.sql import ColumnElement

from app import ref_cache
from app.enums import CardItemKindEnum, LeftoverAnswerEnum, TxnTypeEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.card_item import CardItem
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services.account_projection import is_revolving
from app.services.item_of_a_name import ItemName, name_in_use

#: What a row of an item budgets: nothing, so it costs what its entries come
#: to.
NO_PRICE = Decimal("0.00")


@dataclass(frozen=True)
class CardItemWords:
    """How the app words one of a card's own items, for every sentence that names it.

    Attributes:
        name: What the item is called when it is made, and what the app calls
            it: "Cash back".  The owner may rename theirs; nothing reads the
            name to find it.
        money: What its entries are, inside a sentence: "cash back".
        done: What the card did with it: "redeemed", "charged".
        entry: What one entry is called: "redemption", "charge".
        lists: The verb between a row's name and :attr:`money`: "Cash back is
            cash back your card has redeemed", "Fees lists fees ...".
        only_a_card_holds: What a door says no other account holds.
    """

    name: str
    money: str
    done: str
    entry: str
    lists: str
    only_a_card_holds: str

    @property
    def entries(self) -> str:
        """Return what its entries are called: "redemptions", "charges"."""
        return f"{self.entry}s"


#: Each kind's words, the one place a sentence about a card's item takes them.
CARD_ITEM_WORDS: dict[CardItemKindEnum, CardItemWords] = {
    CardItemKindEnum.CASH_BACK: CardItemWords(
        name="Cash back", money="cash back", done="redeemed",
        entry="redemption", lists="is", only_a_card_holds="cash back",
    ),
    CardItemKindEnum.INTEREST: CardItemWords(
        name="Interest", money="interest", done="charged",
        entry="charge", lists="lists",
        only_a_card_holds="interest it has charged",
    ),
    CardItemKindEnum.FEE: CardItemWords(
        name="Fees", money="fees", done="charged",
        entry="charge", lists="lists",
        only_a_card_holds="fees it has charged",
    ),
}


def item_kinds_of(template_ids: Collection[int]) -> "dict[int, CardItemKindEnum]":
    """Return which of their cards' own items each of *template_ids* is, in ONE read.

    One indexed read (``uq_card_items_transaction_template_id``), and none for no ids.

    Args:
        template_ids: Transaction definitions' ids, owner-checked by the caller.

    Returns:
        ``{definition id: kind}``, holding a card's items alone.
    """
    if not template_ids:
        return {}
    return {
        template_id: ref_cache.card_item_kind_member(kind_id)
        for template_id, kind_id in db.session.query(
            CardItem.transaction_template_id, CardItem.kind_id,
        ).filter(CardItem.transaction_template_id.in_(template_ids))
    }


def item_kind_of(template_id: int) -> "CardItemKindEnum | None":
    """Return which of its card's own items *template_id* is, or ``None`` for no card's.

    The question every door asks that must treat an item as what it is: the
    definition's own edit form (which may not move it off its card, make it
    income or give it a repeat) and the edit that files it under a category
    (which every row of it follows, ``definition_edit``).
    :func:`item_kinds_of` asked of one.

    Args:
        template_id: A transaction definition's id, owner-checked by the
            caller.

    Returns:
        The kind, or ``None``.
    """
    return item_kinds_of({template_id}).get(template_id)


def item_kinds_of_rows(
    rows: Iterable[Transaction],
) -> "dict[int, CardItemKindEnum]":
    """Return which card's item each of the *rows* is a row of, in ONE read.

    Asked of every row a screen draws at once, so a grid of envelopes costs
    one read of the items and not one a row.  A row that tracks no purchases
    is never one (an item is an envelope), so a list holding none reads
    nothing.

    Args:
        rows: The rows, each with its definition loaded or loadable,
            owner-checked by the caller.

    Returns:
        ``{row id: kind}``, holding the rows of a card's items alone.
    """
    definitions = {
        row.id: row.template_id for row in rows if row.tracks_purchases
    }
    kinds = item_kinds_of(set(definitions.values()))
    return {
        row_id: kinds[template_id] for row_id, template_id in definitions.items()
        if template_id in kinds
    }


def item_kind_of_row(row: Transaction) -> "CardItemKindEnum | None":
    """Return which card's item *row* is a row of, or ``None`` for an ordinary one.

    :func:`item_kinds_of_rows` asked of one row, for a door acting on it.

    Args:
        row: The row, owner-checked by the caller.

    Returns:
        The kind, or ``None``.
    """
    return item_kinds_of_rows([row]).get(row.id)


def item_kind_held_by(account_id: int) -> "CardItemKindEnum | None":
    """Return an item the account *account_id* holds, or ``None`` when it holds none.

    Asked by the account re-type door, which refuses to make such an account
    anything but a credit card (the rule
    :mod:`app.card_only_infrastructure` backstops) and names what it holds.
    One indexed read (``uq_card_items_card_account_id_kind_id``).

    Args:
        account_id: The account, owner-checked by the caller.

    Returns:
        The kind of the first it was given, of the up to three.
    """
    kind_id = (
        db.session.query(CardItem.kind_id)
        .filter(CardItem.card_account_id == account_id)
        .order_by(CardItem.id)
        .limit(1)
        .scalar()
    )
    return None if kind_id is None else ref_cache.card_item_kind_member(kind_id)


def held_item(
    card_id: int, kind: CardItemKindEnum,
) -> "TransactionTemplate | None":
    """Return the item of *kind* the card *card_id* holds, or ``None``.

    The READ half of :func:`card_item_for`, which makes nothing: a page that
    names the item it would record an entry under reads it here, so a page
    load writes nothing.  One indexed read
    (``uq_card_items_card_account_id_kind_id``) and the definition by its key.

    Args:
        card_id: The card, owner-checked by the caller.
        kind: Which of its items.

    Returns:
        The item, or ``None`` before the card's first entry of the kind made
        one (or after its last row went, and the item with it).
    """
    held = (
        db.session.query(CardItem.transaction_template_id)
        .filter(
            CardItem.card_account_id == card_id,
            CardItem.kind_id == ref_cache.card_item_kind_id(kind),
        )
        .scalar()
    )
    return None if held is None else db.session.get(TransactionTemplate, held)


def held_items_on(
    card_id: int,
) -> "dict[CardItemKindEnum, TransactionTemplate]":
    """Return every item the card *card_id* holds, by its kind, in ONE read.

    :func:`held_item` asked of the three at once, for a page that names more
    than one of them.  It makes nothing.

    Args:
        card_id: The card, owner-checked by the caller.

    Returns:
        ``{kind: item}``, a kind absent before its first entry.
    """
    rows = (
        db.session.query(CardItem.kind_id, TransactionTemplate)
        .join(
            TransactionTemplate,
            TransactionTemplate.id == CardItem.transaction_template_id,
        )
        .filter(CardItem.card_account_id == card_id)
        .all()
    )
    return {
        ref_cache.card_item_kind_member(kind_id): item for kind_id, item in rows
    }


def item_category_id(card: Account, kind: CardItemKindEnum) -> "int | None":
    """Return the category *card*'s money of *kind* counts under, or ``None`` for Uncategorized.

    Its item's, which every recorded entry follows (ruling#5812), so one the
    app works out is booked where its record will be: a redemption the card
    makes by itself (task#6167), the interest of a close no statement has
    shown (step#1247).  One read, joined on
    ``uq_card_items_card_account_id_kind_id``.

    Args:
        card: The card, owner-checked by the caller.
        kind: Which of its items.

    Returns:
        The ``budget.categories`` id, or ``None`` where the owner has picked
        none for the item, and before the card has one.
    """
    return (
        db.session.query(TransactionTemplate.category_id)
        .join(
            CardItem,
            CardItem.transaction_template_id == TransactionTemplate.id,
        )
        .filter(
            CardItem.card_account_id == card.id,
            CardItem.user_id == card.user_id,
            CardItem.kind_id == ref_cache.card_item_kind_id(kind),
        )
        .scalar()
    )


def item_rows_on(card_id: int, user_id: int) -> "dict[int, CardItemKindEnum]":
    """Return the rows of the card's own items, by id, each with its item's kind.

    What an entry under one of them is: cash back redeemed, interest charged
    or a fee.  In every scenario (an id names one row, so a walk's facts and
    the plan's entries in flight each find their own).  Empty for a card that
    has no item yet.  One read for the three.

    Args:
        card_id: The card, owner-checked by the caller.
        user_id: Its owner, which the items' rows are held to.

    Returns:
        ``{row id: kind}``.
    """
    rows = (
        db.session.query(Transaction.id, CardItem.kind_id)
        .join(
            CardItem,
            CardItem.transaction_template_id == Transaction.template_id,
        )
        .filter(
            CardItem.card_account_id == card_id,
            CardItem.user_id == user_id,
        )
        .all()
    )
    return {
        row_id: ref_cache.card_item_kind_member(kind_id)
        for row_id, kind_id in rows
    }


def not_a_card_item(template_id: ColumnElement) -> ColumnElement:
    """Return the clause keeping the rows whose *template_id* is no card's own item.

    For the reads that list the envelopes a purchase, a refund or a
    merchant's answer may name: an item takes the card's own money of its kind
    and nothing else, so none of them offers it.

    Args:
        template_id: The definition's id column in the query being narrowed.

    Returns:
        A ``NOT EXISTS`` clause.
    """
    return ~(
        db.session.query(CardItem.id)
        .filter(CardItem.transaction_template_id == template_id)
        .exists()
    )


def card_item_for(card: Account, kind: CardItemKindEnum) -> TransactionTemplate:
    """Return *card*'s item of *kind*, making it the first time a write needs it.

    The ONE producer of an item, for write doors only: a page reads
    :func:`held_item` and never calls this, so a page load writes nothing.
    What an item is when it is made:

    * named :attr:`CardItemWords.name`, with **no category**: the app does not
      know which of the owner's categories its entries belong under, and saying
      so is what books them to the per-owner Uncategorized fallback until they
      give it one (ruling **R-FN**'s rule, which
      ``statement_match._uncategorized`` states for the row a bank line
      requires);
    * with **no price**: nobody plans to be paid back or charged, so each of its rows
      budgets $0.00 (:data:`NO_PRICE`), costs what its entries come to and holds
      nothing in reserve;
    * **an envelope, and not a companion's**: its entries are the card's own,
      and the companion sees what the owner shows them.

    **It goes with its last row** (ruling **R-BAL27**: a rule-less definition
    with no row defines nothing), and its link with it (``CASCADE``); the next
    entry makes it again.

    **Two requests at once make one item**: every write a signed-in request
    makes waits for its owner's write lock before it reads any of their data
    (:mod:`app.db_transaction`), so the second, a press of Redeem or an
    import alike, finds the item the first committed and records under it.
    ``uq_card_items_card_account_id_kind_id`` is the backstop for a writer
    that takes no lock.

    Does NOT commit.  FLUSHES when it makes the item, so the caller reads a
    definition with an id.

    Args:
        card: The account the entry is on, owner-checked by the caller.
        kind: Which of its items.

    Returns:
        The card's item of that kind.

    Raises:
        ValidationError: When *card* is not a credit card, before anything is
            written: only a card owns one, the rule the database also refuses
            at commit (:mod:`app.card_only_infrastructure`).  Or when its owner
            has an item of that name on the card, in no category too: one name
            is one item (step#6532), and theirs takes their own purchases.
    """
    words = CARD_ITEM_WORDS[kind]
    if not is_revolving(card):
        raise ValidationError(
            f"Only a credit card holds {words.only_a_card_holds}, and "
            f"{card.name} is not one. Nothing was changed."
        )
    held = held_item(card.id, kind)
    if held is not None:
        return held
    item = TransactionTemplate(
        user_id=card.user_id,
        newest_account_id=card.id,
        category_id=None,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        name=words.name,
        # What every envelope but two starts as (ruling#6448).
        leftover_answer_id=ref_cache.leftover_answer_id(
            LeftoverAnswerEnum.CARRIES_OVER,
        ),
        companion_visible=False,
    )
    refusal = name_in_use(ItemName.of(item), typed=False)
    if refusal is not None:
        raise ValidationError(refusal)
    db.session.add(item)
    db.session.flush()
    db.session.add(CardItem(
        card_account_id=card.id,
        transaction_template_id=item.id,
        kind_id=ref_cache.card_item_kind_id(kind),
        user_id=card.user_id,
    ))
    db.session.flush()
    return item


__all__ = [
    "CARD_ITEM_WORDS",
    "NO_PRICE",
    "CardItemWords",
    "card_item_for",
    "held_item",
    "held_items_on",
    "item_category_id",
    "item_kind_held_by",
    "item_kind_of",
    "item_kind_of_row",
    "item_kinds_of",
    "item_kinds_of_rows",
    "item_rows_on",
    "not_a_card_item",
]
