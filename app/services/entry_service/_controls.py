"""What a purchase list's controls may do and say.

The X deletes a purchase and the edit form's CC tick moves it onto or off a card.  Neither
goes through while a bank line is matched to the purchase (**ruling#563**, refused in
:mod:`app.services.money_writer`), so the list draws a lock in their place and leads the owner
to the match, where it is undone (**ruling#7558**).  Which match that is comes from here, in ONE
read per screen however many purchase lists the screen draws: a companion's page draws every
envelope's, through :func:`~app.services.entry_service._lines.build_entry_lists_dict`.

Architecture:
  - No Flask imports.
  - Reads; never writes.
"""

from dataclasses import dataclass

from app.models.transaction import Transaction
from app.services.card_item import (
    CARD_ITEM_WORDS,
    CardItemWords,
    item_kinds_of_rows,
)
from app.services.entry_service._refusals import hand_purchase_refusal
from app.services.money_moved import NamedMatch, matches_of, purchases_of


@dataclass(frozen=True)
class PurchaseControls:
    """What one purchase list's controls may do and say.

    Attributes:
        matches: The match each purchase is in, by the purchase's id, over at least the
            list's purchases: the screen's one read, shared by every list on it.  A
            purchase it does not name is matched to no bank line.
        closed: Why the row takes no purchase added by hand, or ``None`` where
            it takes one
            (:func:`~app.services.entry_service._refusals.hand_purchase_refusal`,
            the add door's own answer): the list prints it where the add form
            would stand, so the screen offers exactly what the doors admit
            (**ruling#4901**).
        card_item: The words of the card's own item the row is of (its Cash
            back, Interest or Fees; step#1038, step#1247), or ``None`` for any
            other row.
    """

    matches: "dict[int, NamedMatch]"
    closed: "str | None"
    card_item: "CardItemWords | None"


def purchase_controls(
    rows: "list[Transaction]",
) -> "dict[int, PurchaseControls]":
    """Return each envelope's :class:`PurchaseControls`, over ONE read.

    The one place the purchase lists learn which purchases are matched: for a companion's
    page's every envelope
    (:func:`~app.services.entry_service._lines.build_entry_lists_dict`) and
    the one of a window or a fragment (``routes._purchase_list.purchase_list_of``) alike.

    Args:
        rows: The rows a screen draws, ``purchases`` accessible.  Every row, not
            only those that track purchases: the purchase list also draws a refusal
            on a row that tracks none (the add form refused, a crafted id).

    Returns:
        ``{row id: PurchaseControls}``.
    """
    rows = list(rows)
    matches = matches_of(
        [purchase.side.id for row in rows for purchase in purchases_of(row)],
    )
    items = item_kinds_of_rows(rows)
    return {
        row.id: PurchaseControls(
            matches=matches,
            closed=hand_purchase_refusal(row, item=items.get(row.id)),
            card_item=CARD_ITEM_WORDS.get(items.get(row.id)),
        )
        for row in rows
    }
