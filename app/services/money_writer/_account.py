"""Moving a record to another account: what "Paid from" and the CC tick do to money that moved."""

from datetime import date

from app.services.cash_ledger import reject_movement_before_books_open

from ._matched import BanksWord, reject_unsaying_the_bank
from ._records import raise_plans_version, records, transfer_of


def move_account(side_id: int, account_id: int, *, day: date | None) -> bool:
    """Move a purchase, or a bill's payment, to another account; say whether it moved.

    In this order, so a refused move writes nothing:

    * one a bank line is matched to is refused (**ruling#563**): the line is THIS account's,
      and money on another was shown by no such line;
    * the day it will END with is checked against the new account's opening;
    * the balance it was found in is forgotten: that balance was the old account's;
    * the account is written.

    A side of a transfer never moves here.  Its account is also the transfer's until
    step#6237, and a paid transfer's is refused a change (``transfer_service._endpoints``).

    Args:
        side_id: The record (``money_moved.Side.id``), already proven the caller's.
        account_id: The account it moves to, already checked
            (:mod:`app.services.movement_account`).
        day: The bank's day the same save leaves it with, which the caller writes: a bill's
            payment keeps its own, a purchase forgets it unless the owner gave a new one.
            ``None`` has nothing to check.

    Returns:
        ``False`` when it is there already, and nothing is written.

    Raises:
        MatchedToABankLine: When a bank line is matched to it.
        ValidationError: When *day* is on or before the new account's opening.
        ValueError: For a side of a transfer: a programming error.
    """
    (record,) = records([side_id])
    if record.account_id == account_id:
        return False
    if transfer_of(record) is not None:
        raise ValueError(
            f"Record {side_id} is one side of a transfer, whose account is the "
            "transfer's: it does not move alone."
        )
    reject_unsaying_the_bank([side_id], BanksWord.PLACE)
    if day is not None:
        reject_movement_before_books_open(account_id, day)
    record.reconciled_by_id = None
    record.account_id = account_id
    raise_plans_version(record)
    return True
