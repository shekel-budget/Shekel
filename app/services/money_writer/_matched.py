"""What a bank line says of a record, which no act changes while a match names it.

A match says that these records ARE this bank line, so how much moved and the day the bank
took it are the line's to say (**ruling#563**).  Another amount or day beside it would be
saved and contradict the bank, and an item taken out of a line it shares would leave the
others explaining less than the line.  Each is refused here, in the one writer of money that
moved, so no door has to remember it: undo the match, and the record is the owner's to change.

What a record is called, its category, paycheck and envelope say nothing of the bank's line and
stay open, and so does the day a purchase was made, which the line only bounds.  An amount or
day posted back as it stands is no change: every form posts its boxes on every Save.
"""

from collections.abc import Collection, Sequence
from enum import StrEnum

from app.exceptions import ValidationError
from app.extensions import db
from app.models.statement_match import StatementMatch
from app.services.money_moved import explained


class BanksWord(StrEnum):
    """What the bank's line says of a record, as its refusal names it."""

    AMOUNT = "its amount"
    DAY = "the day the money moved"


def reject_unsaying_the_bank(side_ids: Collection[int], word: BanksWord) -> None:
    """Refuse another amount or day for records a bank line is matched to.

    Asked only of a real change, by the act about to write it.

    Args:
        side_ids: The records the change is to (``money_moved.Side.id``): both sides of a
            transfer for its amount, which is one, and the side alone for its day.
        word: Which of the two would change.

    Raises:
        ValidationError: When a match names one of them.  It names no line, since a
            companion may read it (ruling **R-CC130**).
    """
    # Not saved by asking: a purchase's two days, and a payment's account and day, are each
    # written one after the other, and the database refuses one without the other.
    with db.session.no_autoflush:
        matched = explained(side_ids)
    if matched:
        raise ValidationError(
            "Nothing was saved: this is matched to a line on the bank statement, so "
            f"{word} comes from the bank.  To change it, undo the match first."
        )


def reject_leaving_others(
    kept: Sequence[StatementMatch], going: Collection[int],
) -> None:
    """Refuse to take some of a line's items out and leave the rest explaining it.

    Args:
        kept: The matches that would keep another record, none where every match goes whole.
        going: The records leaving.

    Raises:
        ValidationError: When *kept* holds a match, saying how many items stay on the
            first one's line.
    """
    if not kept:
        return
    others = sum(
        1 for member in kept[0].members
        if member.transaction_entry_id is not None
        and member.transaction_entry_id not in going
    )
    raise ValidationError(
        "Nothing was saved: this shares a line on the bank statement with "
        f"{others} other item{'' if others == 1 else 's'}.  To take it out, undo the "
        "match first."
    )
