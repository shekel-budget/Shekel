"""Moving a record to another account: what "Paid from" and the CC tick do to money that moved."""

from datetime import date

from app.services.cash_ledger import reject_movement_before_books_open
from app.services.match_press import Press

from ._freeing import MOVED_ACCOUNTS, free_lines
from ._records import raise_plans_version, records, transfer_of


def move_account(
    side_id: int, account_id: int, *, day: date | None, press: Press | None,
) -> bool:
    """Move a purchase, or a bill's payment, to another account; say whether it moved.

    In this order:

    * the day it will END with is checked against the new account's opening, so a refused
      move writes nothing;
    * its bank lines are freed (ruling **R-CC46**): a match says that THIS account's bank
      line is the money, and money on another account was shown by no such line;
    * the balance it was found in is forgotten, for the same reason: that balance was the
      old account's;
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
        press: The save's open press, or ``None`` for a page that named nothing.

    Returns:
        ``False`` when it is there already, and nothing is written.

    Raises:
        ValidationError: When *day* is on or before the new account's opening, or a
            companion's press would free a line (ruling **R-CC130**).
        PageOutOfDate: When this would free a line the page did not name (ruling
            **R-CC127**).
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
    if day is not None:
        reject_movement_before_books_open(account_id, day)
    free_lines([side_id], record.owner_id, because=MOVED_ACCOUNTS, press=press)
    record.reconciled_by_id = None
    record.account_id = account_id
    raise_plans_version(record)
    return True
