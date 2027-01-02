"""
Shekel Budget App -- Transfer Service: the day a matched transfer was paid, corrected

Flask-isolated: plain data in, no ``request`` / ``session`` imports.  Does NOT commit.
"""

from datetime import date

from app.services import status_seam
from app.services.money_moved import payment_of
from app.services.transfer_legs import preload_side_records, side_legs
from app.services.transfer_service._validation import _get_transfer_or_raise


def correct_day_paid(transfer_id: int, user_id: int, day: date) -> None:
    """Say the day he paid a transfer, where the account it left has its bank line.

    Both its sides count in that day's paycheck (step#6537).  Where that account has no line,
    the day typed for it says both, and is :func:`~._update.update_transfer`'s to save.

    Args:
        transfer_id: The transfer.
        user_id: The expected owner (defense-in-depth).
        day: The day its page posted, which says nothing where it is the one drawn.

    Raises:
        NotFoundError: If the transfer does not exist, does not belong to *user_id*, or is
            soft-deleted.
        ValidationError: As :func:`app.services.status_seam.correct_day_paid`, a
            ``PageOutOfDate`` among them.
    """
    transfer = _get_transfer_or_raise(transfer_id, user_id)
    preload_side_records((transfer,))
    status_seam.correct_day_paid(payment_of(side_legs(transfer)[0]), user_id, day)
