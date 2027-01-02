"""
Shekel Budget App -- Transaction Service: the day a matched bill was paid, corrected

Flask-isolated: plain data and ORM rows in, mutations applied in place, no commit.
"""

from datetime import date

from app.models.transaction import Transaction
from app.services import status_seam


def correct_day_paid(txn: Transaction, day: date) -> None:
    """Say the day he paid *txn*, or the day its money came in, where a bank line shows it.

    Args:
        txn: The row, already proven the caller's by the door.
        day: The day its page posted, which says nothing where it is the one drawn.

    Raises:
        ValidationError: When *txn* was paid in several, so the day could be any one's; and as
            :func:`app.services.status_seam.correct_day_paid`, a ``PageOutOfDate`` among them.
    """
    status_seam.correct_day_paid(status_seam.payment_corrected(txn), txn.user_id, day)
