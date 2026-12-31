"""What a purchase list's controls may do and say, and to whom.

The X deletes a purchase and the edit form's CC tick moves it onto or off a card.  Neither
goes through while a bank line is matched to the purchase (**ruling#563**, refused in
:mod:`app.services.money_writer`), so the list draws a lock in their place and leads the owner
to the match, where it is undone (**ruling#7558**).  Which match that is comes from here, in ONE
read per screen however many purchase lists the screen draws: the grid draws every envelope's,
through :func:`~app.services.entry_service._lines.build_entry_lists_dict`.

Architecture:
  - No Flask imports.
  - Reads; never writes.
"""

from dataclasses import dataclass
from decimal import Decimal

from app.models.transaction import Transaction
from app.services.card_item import (
    CARD_ITEM_WORDS,
    CardItemWords,
    item_kinds_of_rows,
)
from app.services.entry_service._refusals import hand_purchase_refusal
from app.services.entry_service._sums import already_paid
from app.services.money_moved import NamedMatch, matches_of, purchases_of


@dataclass(frozen=True)
class PurchaseControls:
    """What one purchase list's controls may do and say, and to whom.

    Attributes:
        matches: The match each purchase is in, by the purchase's id, over at least the
            list's purchases: the screen's one read, shared by every list on it.  A
            purchase it does not name is matched to no bank line.
        owner_viewing: Whether the person the list is drawn for owns the row
            (rulings **R-CC130** / **R-CC132**): only the owner may be shown
            the owner's bank lines and led to the match, so a companion's list says
            only that a matched purchase is the owner's to change.  Decided from the
            SESSION's user by the route, never from a posted field: the phone card's
            ``can_edit`` comes back from the browser, and a crafted one must not draw the
            owner's statement for a companion.
        closed: Why the row takes no purchase added by hand, or ``None`` where
            it takes one
            (:func:`~app.services.entry_service._refusals.hand_purchase_refusal`,
            the add door's own answer): the list prints it where the add form
            would stand, so the screen offers exactly what the doors admit
            (**ruling#4901**).
        already_paid: What was recorded for the row as payments, in its own direction,
            or ``None`` where it holds none (:func:`~._sums.already_paid`).  A purchase
            counts on top of it, so the list says so above the add form, and the form
            sends it back for the add route to compare (two Decisions on step#6239).
        card_item: The words of the card's own item the row is of (its Cash
            back, Interest or Fees; step#1038, step#1247), or ``None`` for any
            other row.  An item budgets nothing, so the list draws no Remaining
            for one, where money back would read as money left to spend.
    """

    matches: "dict[int, NamedMatch]"
    owner_viewing: bool
    closed: "str | None"
    already_paid: "Decimal | None"
    card_item: "CardItemWords | None"


def purchase_controls(
    rows: "list[Transaction]", viewer_id: int,
) -> "dict[int, PurchaseControls]":
    """Return each envelope's :class:`PurchaseControls`, over ONE read.

    The one place the purchase lists learn both which purchases are matched and
    who is looking -- for the grid's every envelope
    (:func:`~app.services.entry_service._lines.build_entry_lists_dict`) and
    the fragment's one (``routes.entries._render_entry_list``) alike.

    Args:
        rows: The rows a screen draws, ``purchases`` accessible.  Every row, not
            only those that track purchases: the purchase list also draws a refusal
            on a row that tracks none (the add form refused, a crafted id).
        viewer_id: The id of the user the screen is drawn for -- the row's
            owner, or a companion (ruling **R-CC11**).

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
            matches=matches, owner_viewing=row.user_id == viewer_id,
            closed=hand_purchase_refusal(row, item=items.get(row.id)),
            already_paid=already_paid(row),
            card_item=CARD_ITEM_WORDS.get(items.get(row.id)),
        )
        for row in rows
    }
