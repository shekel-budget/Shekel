"""Which rows one card is asking about, as its form stands (ruling#7804).

A card asks whether its line is money the books already hold, and names the
rows it could be.  MATCH is where the owner says *yes, it is that one*, so its
list opens on those rows too, beside the line's own pay period: pay that lands
the day before payday is asked about against the pay planned from payday, which
is in the paycheck after the line's own.

**Which rows are named turns on what is picked** (a Decision on step#5198).
ADD searches the envelope it would file the line in, and TRANSFER the transfers
with the account it would name.  So this is asked of the form and not of the
page as it was drawn.

**It searches for nothing itself.**  Each question's own producer answers
(:meth:`~._reads.ReviewSet.held_on_add`, :func:`~._transfer.transfer_question`),
so MATCH cannot list one set of rows while the card names another.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, plain
data out, no Flask import.  It reads and never writes.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.exceptions import NotFoundError, ValidationError

from ._transfer import transfer_question

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from ._already_held import AlreadyHeld
    from ._creations import PurchaseCreation
    from ._offers import BankLine
    from ._reads import ReviewSet
    from ._scope import ReviewScope
    from ._subjects import RowKind


@dataclass(frozen=True)
class CardPicks:
    """What one card's ADD and TRANSFER tabs hold, as its form stands.

    Attributes:
        creation: Where ADD would file the line
            (:class:`~._creations.PurchaseCreation`), or ``None`` where it is
            picked nowhere: the card then names the rows it was drawn with.
        other_account_id: The account TRANSFER names, or ``None`` where none
            is picked: TRANSFER then asks nothing.
    """

    creation: "PurchaseCreation | None" = None
    other_account_id: "int | None" = None


def named_rows(
    scope: "ReviewScope", review: "ReviewSet", line: "BankLine",
    picks: CardPicks,
) -> "frozenset[tuple[RowKind, int]]":
    """Return the ``(kind, row_id)`` of every row *line*'s card is asking about.

    Args:
        scope: The pass.
        review: The pass's review.
        line: The bank line the card is about.
        picks: What its ADD and TRANSFER tabs hold.

    Returns:
        The subjects of ADD's rows and of TRANSFER's.  A row on another
        account is among them, since the card names it, and no line may be
        matched to one: what MATCH may offer is
        :meth:`~._already_held.HeldRows.offered_to`'s answer, which holds none.
    """
    return frozenset(
        (row.kind, row.row_id)
        for held in (
            review.held_on_add(line.line_id, picks.creation),
            _held_on_transfer(scope, review, line, picks.other_account_id),
        )
        if held is not None
        for row in held.rows
    )


def _held_on_transfer(
    scope: "ReviewScope", review: "ReviewSet", line: "BankLine",
    other_account_id: "int | None",
) -> "AlreadyHeld | None":
    """Return what TRANSFER names for the account picked, or ``None``.

    Args:
        scope: The pass.
        review: The pass's review.
        line: The bank line the card is about.
        other_account_id: The account, as submitted.

    Returns:
        Its :class:`~._already_held.AlreadyHeld`; ``None`` where no account is
        picked, no row could be the line, or the door refuses the account,
        whose refusal is then all the Transfer tab says.
    """
    if other_account_id is None:
        return None
    try:
        return transfer_question(scope, review, line, other_account_id).held
    except (NotFoundError, ValidationError):
        return None
