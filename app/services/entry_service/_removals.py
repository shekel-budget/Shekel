"""What removing each purchase would WITHDRAW -- the purchase list's captions.

Plan step ``credit_card:CC-5-4a-5``, rulings **R-CC80** (developer
2026-09-23, "Every door warns": *"The purchase X and all three card-payback
buttons name the bank line before you press, using the same data the button
acts on, as the popovers do"*), **R-CC127** (the press sends back what its
page named) and **R-CC132** (developer 2026-10-04, "Refuse, shown first": *"On
the companion page a matched purchase has no X"*).  Two controls on an
envelope's purchase list take a purchase out of its matches and can leave a
bank line unexplained: the X, which deletes the purchase, and the edit form's
CC tick, which moves it onto or off a card
(``money_writer.move_account``, task#3142).  Both free exactly the
purchase's own matches, and the list names them before the press, from this
read.  Until step#1034 the X on an envelope's last card purchase and the CC
un-tick of an old flagged line also deleted its CC payback, whose matches
they freed too.

**The package's third leaf, and the only one that READS the matches.**
:mod:`._doors` writes and :mod:`._sums`' reductions read no table; this asks
the statement matches ONCE per screen however many purchase lists the screen
draws (the grid draws every envelope's, through
:func:`~app.services.entry_service._lines.build_entry_lists_dict`), by
:func:`app.services.match_withdrawal.pending_for_each`.

**The same derivation the press makes.**  Each removal is the one movement
the door hands the removal act or the move: the purchase itself.

Architecture:
  - No Flask imports.
  - Reads; never writes.
"""

from dataclasses import dataclass

from app.models.transaction import Transaction
from app.services import match_withdrawal
from app.services.card_item import (
    CARD_ITEM_WORDS,
    CardItemWords,
    item_kinds_of_rows,
)
from app.services.entry_service._refusals import hand_purchase_refusal
from app.services.match_withdrawal import MatchWithdrawal
from app.services.money_moved import purchases_of


@dataclass(frozen=True)
class PurchaseControls:
    """What one purchase list's controls may do and say, and to whom.

    Attributes:
        removals: :func:`purchase_removals` over at least the list's
            purchases -- the screen's one read, shared by every list on it.
            The owner's X and CC tick name each purchase's lines (ruling
            **R-CC80**) and send them back (ruling **R-CC127**); a
            companion's list withholds the X where they free a line (ruling
            **R-CC132**): the line is the purchase's own, so the list can say
            so before the press.
        owner_viewing: Whether the person the list is drawn for owns the row
            (rulings **R-CC130** / **R-CC132**): only the owner may be shown
            the owner's bank lines, so only the owner's X and CC un-tick name
            them, and a companion's X is withheld over a purchase whose own
            line it would free.  Decided from the SESSION's user by the
            route, never from a posted field: the phone card's ``can_edit``
            comes back from the browser, and a crafted one must not draw the
            owner's statement for a companion.
        closed: Why the row takes no purchase added by hand, or ``None`` where
            it takes one
            (:func:`~app.services.entry_service._refusals.hand_purchase_refusal`,
            the add door's own answer): the list prints it where the add form
            would stand, so the screen offers exactly what the doors admit
            (**ruling#4901**).
        card_item: The words of the card's own item the row is of (its Cash
            back, Interest or Fees; step#1038, step#1247), or ``None`` for any
            other row.  An item budgets nothing, so the list draws no Remaining
            for one, where money back would read as money left to spend.
    """

    removals: "dict[int, MatchWithdrawal]"
    owner_viewing: bool
    closed: "str | None"
    card_item: "CardItemWords | None"


def purchase_controls(
    rows: "list[Transaction]", viewer_id: int,
) -> "dict[int, PurchaseControls]":
    """Return each envelope's :class:`PurchaseControls`, over ONE read.

    The one place the purchase lists learn both what each control frees and
    who is looking -- for the grid's every envelope
    (:func:`~app.services.entry_service._lines.build_entry_lists_dict`) and
    the fragment's one (``routes.entries._render_entry_list``) alike.

    Args:
        rows: The rows a screen draws (:func:`purchase_removals`' reason for
            taking every one).
        viewer_id: The id of the user the screen is drawn for -- the row's
            owner, or a companion (ruling **R-CC11**).

    Returns:
        ``{row id: PurchaseControls}``.
    """
    rows = list(rows)
    removals = purchase_removals(rows)
    items = item_kinds_of_rows(rows)
    return {
        row.id: PurchaseControls(
            removals=removals, owner_viewing=row.user_id == viewer_id,
            closed=hand_purchase_refusal(row, item=items.get(row.id)),
            card_item=CARD_ITEM_WORDS.get(items.get(row.id)),
        )
        for row in rows
    }


def purchase_removals(
    rows: "list[Transaction]",
) -> "dict[int, MatchWithdrawal]":
    """Return what taking each purchase of *rows* out of its matches would withdraw, in ONE read.

    What the X frees by deleting a purchase and the CC tick by moving it
    (``money_writer.move_account``): the purchase's own matches,
    each purchase answered alone, as its press would be
    (:func:`~app.services.match_withdrawal.pending_for_each`).

    Args:
        rows: The rows a screen draws, ``purchases`` accessible.  Every row,
            not only those that track purchases: the purchase list also
            draws a refusal on a row that tracks none (the add form refused,
            a crafted id), and its purchases -- none, nearly always -- are
            answered like any others.

    Returns:
        ``{purchase id: MatchWithdrawal}`` for every purchase of every row
        in *rows*.
    """
    return match_withdrawal.pending_for_each(
        {
            purchase.side.id: [purchase.side.id]
            for row in rows for purchase in purchases_of(row)
        },
    )
