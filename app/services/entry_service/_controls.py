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
from app.services.money_moved import NamedMatch, matches_of, recorded_for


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
            (:func:`~app.services.entry_service._refusals.hand_purchase_refusal` and
            :func:`~app.services.entry_service._refusals.amount_stays_refusal`).  The add
            route refuses with it, and the owner's list prints it where the add form
            would stand, so the screen offers exactly what the doors admit
            (**ruling#4901**).
        card_item: The words of the card's own item the row is of (its Cash
            back, Interest or Fees; step#1038, step#1247), or ``None`` for any
            other row.  An item budgets nothing, so the list draws no Remaining
            for one, where money back would read as money left to spend.
    """

    matches: "dict[int, NamedMatch]"
    owner_viewing: bool
    closed: "str | None"
    card_item: "CardItemWords | None"


def purchase_controls(
    rows: "list[Transaction]", viewer: ListViewer,
) -> "dict[int, PurchaseControls]":
    """Return each envelope's :class:`PurchaseControls`, over ONE read.

    The one place the purchase lists learn both which purchases are matched and
    who is looking -- for the grid's every envelope
    (:func:`~app.services.entry_service._lines.build_entry_lists_dict`), for
    the fragment's one (``routes.entries._render_entry_list``) and for the add route's
    refusal alike.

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
    # An envelope's own amount beside its purchases: one a bank line is matched to stays.
    matches = matches_of([share.side.id for row in rows for share in recorded_for(row)])
    items = item_kinds_of_rows(rows)
    controls = {}
    for row in rows:
        owner_viewing = row.user_id == viewer.user_id
        controls[row.id] = PurchaseControls(
            matches=matches, owner_viewing=owner_viewing,
            closed=(
                hand_purchase_refusal(row, item=items.get(row.id))
                or amount_stays_refusal(
                    row, matched=matches,
                    reopen_refusals=None if owner_viewing else viewer.reopen_refusals,
                )
            ),
            card_item=CARD_ITEM_WORDS.get(items.get(row.id)),
        )
    return controls
