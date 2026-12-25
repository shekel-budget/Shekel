"""The card's Interest and Fees items, as places a line of its statement can go.

step#1247, ruling#6720: *"Add two choices to that list, "Interest" and "Fee".
Neither uses an envelope or earns cash back, and a real interest charge
replaces the app's own figure."*  The list is the Reconcile page's "Where does
it go?".

A line recorded under one is a purchase from a line like any other (the ADD
tab's own act), but the row that takes it is the card's item for that paycheck
(:mod:`app.services.card_item_row`) and no envelope of the owner's.  What the
entry is then follows from the item it is under: it earns no cash back, and
interest a statement shows takes the place of the app's own figure for that
close (:mod:`app.services.balance_at`).

**Offered for money the card gives back too** (ruling#6862): a $29.00 late fee
given back goes under Fees, so the fees come to $0.00 and no envelope is raised.

**Offered on a credit card's statement alone** (:func:`item_choices_on`), since
only a card owns an item.  Everything that offers one, takes one or resolves a
rule naming one reads that single answer
(:attr:`~._rules.RuleView.item_choices`), so no control offers a choice its
door refuses.

**The card's third item, Cash back, is never one of these.**  Its lines are
known by the card's own words for them and recorded with no choice of the
owner's (ruling#5568, ruling#5675).

Services-boundary discipline (``CLAUDE.md`` Architecture): ids in, frozen
dataclasses out, no Flask import, no clock read.  It reads and never writes.
"""

from __future__ import annotations

from dataclasses import dataclass

from app import ref_cache
from app.enums import CardItemKindEnum
from app.extensions import db
from app.models.account import Account
from app.services.account_projection import is_revolving
from app.services.card_item import CARD_ITEM_WORDS, held_items_on
from app.utils.digit_strings import parse_row_id

#: What each choice is called, in the order a control lists them (ruling#6720's
#: words).  The second is one fee, where the item that holds them is "Fees".
#: Its keys are the kinds a line may be recorded under, which is every kind but
#: cash back.
ITEM_LABELS: "dict[CardItemKindEnum, str]" = {
    CardItemKindEnum.INTEREST: "Interest",
    CardItemKindEnum.FEE: "Fee",
}

#: The prefix of what a control submits for one of these, and the ONE spelling
#: of it: :func:`item_token` writes it and :func:`parse_item_token` reads it.
ITEM_PREFIX: str = "item:"


def item_token(kind: CardItemKindEnum) -> str:
    """Return what a control submits to record a line under the item of *kind*."""
    return f"{ITEM_PREFIX}{ref_cache.card_item_kind_id(kind)}"


def parse_item_token(value: object) -> "CardItemKindEnum | None":
    """Return the item a submitted value names, or ``None`` for any other value.

    Args:
        value: The submitted value.

    Returns:
        The kind, or ``None`` where *value* is no such token, where its id
        part is no row id, or where it names a kind no line may be recorded
        under by choice (cash back), so the field reading it refuses each as
        it refuses any other malformed value.
    """
    if not isinstance(value, str) or not value.startswith(ITEM_PREFIX):
        return None
    kind_id = parse_row_id(value[len(ITEM_PREFIX):])
    if kind_id is None:
        return None
    kind = ref_cache.card_item_kind_member(kind_id)
    return kind if kind in ITEM_LABELS else None


@dataclass(frozen=True)
class ItemChoice:
    """One of the card's items, as somewhere a line can be recorded.

    Attributes:
        kind: Which item.
        name: What the item is called: the owner's name for it once a charge
            has made it, else the name the first charge gives it.
        template_id: The item's definition, which is what tells an entry
            already under it (:class:`~._homes.EnvelopeHome`), or ``None``
            before the first charge makes it.
    """

    kind: CardItemKindEnum
    name: str
    template_id: "int | None"

    @property
    def label(self) -> str:
        """Return what a control calls this choice."""
        return ITEM_LABELS[self.kind]

    @property
    def select_value(self) -> str:
        """Return what a control submits for this choice."""
        return item_token(self.kind)

    @property
    def as_home(self) -> "dict[int, str]":
        """Return the item as the double-count search names an envelope.

        Returns:
            ``{definition id: its name}``, or empty before the item is made,
            when nothing can be under it.
        """
        return {} if self.template_id is None else {self.template_id: self.name}


def item_choices_on(account_id: int) -> "dict[CardItemKindEnum, ItemChoice]":
    """Return the card's items a line of this account's statement may go under.

    One read of the items, on a card; none on any other account.

    Args:
        account_id: The account the statement is for, owner-checked by the
            caller.

    Returns:
        ``{kind: ItemChoice}`` in the order a control lists them, for both
        kinds whether or not the card has the item yet.  Empty on an account
        that is no credit card, which is what withholds the choices there.
    """
    if not is_revolving(db.session.get(Account, account_id)):
        return {}
    held = held_items_on(account_id)
    choices = {}
    for kind in ITEM_LABELS:
        item = held.get(kind)
        choices[kind] = ItemChoice(
            kind=kind,
            name=CARD_ITEM_WORDS[kind].name if item is None else item.name,
            template_id=None if item is None else item.id,
        )
    return choices
