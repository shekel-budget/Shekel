"""What a bank line says of a record, which no act changes while a match names it.

A match says that these records ARE this bank line, so how much moved and the day the bank
took it are the line's to say, on the account whose line it is, and that it moved at all
(**ruling#563**).  Another amount or day beside it would be saved and contradict the bank; a
record removed, or moved to another account, would leave the line explained by less than it is.
Each is refused here, in the one writer of money that moved, so no door has to remember it:
undo the match, and the record is the owner's to change.

What a record is called, its category, paycheck and envelope say nothing of the bank's line and
stay open, and so does the day a purchase was made, which the line only bounds.  An amount,
day or account posted back as it stands is no change: every form posts its boxes on every Save.
"""

from collections.abc import Collection
from enum import StrEnum

from app.exceptions import MatchedToABankLine
from app.extensions import db
from app.services.money_moved import explained


class BanksWord(StrEnum):
    """What the bank's line says of a record, as its refusal names it."""

    AMOUNT = "its amount comes from the bank.  To change it"
    DAY = "the day the money moved comes from the bank.  To change it"
    PLACE = "it cannot be removed or moved to another account.  To do that"


def reject_unsaying_the_bank(side_ids: Collection[int], word: BanksWord) -> None:
    """Refuse to change what a bank line says of these records, where one is matched to them.

    Asked only of a real change, by the act about to write it.

    Args:
        side_ids: The records the change is to (``money_moved.Side.id``): both sides of a
            transfer for its amount, which is one, and the side alone for its day.
        word: Which of them would change.

    Raises:
        MatchedToABankLine: When a match names one of them.  It names no line, since a
            companion may read it (ruling **R-CC130**).
    """
    # Not saved by asking: a purchase's two days, and a payment's account and day, are each
    # written one after the other, and the database refuses one without the other.
    with db.session.no_autoflush:
        matched = explained(side_ids)
    if matched:
        raise MatchedToABankLine(
            "Nothing was saved: this is matched to a line on the bank statement, so "
            f"{word}, undo the match first."
        )
