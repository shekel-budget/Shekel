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

from collections.abc import Mapping
from dataclasses import dataclass, field

from app.models.transaction import Transaction
from app.services.card_item import (
    CARD_ITEM_WORDS,
    CardItemWords,
    item_kinds_of_rows,
)
from app.services.entry_service._refusals import (
    amount_stays_refusal,
    hand_purchase_refusal,
)
from app.services.money_moved import NamedMatch, Share, matches_of, recorded_for_each


@dataclass(frozen=True)
class ListViewer:
    """Who a screen draws its purchase lists for.

    Attributes:
        user_id: The SESSION's user: the rows' owner, or a companion (ruling **R-CC11**).
        reopen_refusals: ``{row id: why they may not reopen it, or None}`` of every closed row
            the screen draws a COMPANION (``transaction_service.companion_reopen_refusals``):
            an amount they could not take back stays where they would add a purchase.  An
            owner's says none, and a companion's that leaves a closed row out raises.
    """

    user_id: int
    reopen_refusals: "Mapping[int, str | None]" = field(default_factory=dict)


@dataclass(frozen=True)
class PurchaseControls:
    """What one purchase list's controls may do and say.

    Attributes:
        recorded: What was recorded for the row, in the order a list shows: the screen's one
            read of it, which the list draws its purchases from.
        matches: The match each purchase is in, by the purchase's id, over at least the
            list's purchases: the screen's one read, shared by every list on it.  A
            purchase it does not name is matched to no bank line.
        closed: Why the row takes no purchase added by hand, or ``None`` where
            it takes one
            (:func:`~app.services.entry_service._refusals.hand_purchase_refusal` and
            :func:`~app.services.entry_service._refusals.amount_stays_refusal`).  The add
            route refuses with it, and the owner's list prints it where the add form
            would stand, so the screen offers exactly what the doors admit
            (**ruling#4901**).
        card_item: The words of the card's own item the row is of (its Cash
            back, Interest or Fees; step#1038, step#1247), or ``None`` for any
            other row.
    """

    recorded: "list[Share]"
    matches: "dict[int, NamedMatch]"
    closed: "str | None"
    card_item: "CardItemWords | None"


def purchase_controls(
    rows: "list[Transaction]", viewer: ListViewer,
) -> "dict[int, PurchaseControls]":
    """Return each envelope's :class:`PurchaseControls`, over ONE read.

    The one place the purchase lists learn which purchases are matched and whether another
    may be added: for a companion's page's every envelope
    (:func:`~app.services.entry_service._lines.build_entry_lists_dict`), for
    the one of a window or a fragment, and for the add route's refusal alike
    (``routes._purchase_list``).

    Args:
        rows: The rows a screen draws, what moved for each accessible.  Every row, not
            only those that track purchases: the purchase list also draws a refusal
            on a row that tracks none (the add form refused, a crafted id).
        viewer: Who the screen is drawn for.

    Returns:
        ``{row id: PurchaseControls}``.

    Raises:
        KeyError: A companion's row closed at one amount that *viewer* says nothing of.
    """
    rows = list(rows)
    of_each = recorded_for_each(rows)
    # An envelope's own amount beside its purchases: one a bank line is matched to stays.
    matches = matches_of([share.side.id for recorded in of_each for share in recorded])
    items = item_kinds_of_rows(rows)
    return {
        row.id: PurchaseControls(
            recorded=recorded,
            matches=matches,
            closed=(
                hand_purchase_refusal(row, item=items.get(row.id))
                or amount_stays_refusal(
                    row, matched=matches,
                    reopen_refusals=(
                        None if row.user_id == viewer.user_id else viewer.reopen_refusals
                    ),
                )
            ),
            card_item=CARD_ITEM_WORDS.get(items.get(row.id)),
        )
        for row, recorded in zip(rows, of_each, strict=True)
    }
