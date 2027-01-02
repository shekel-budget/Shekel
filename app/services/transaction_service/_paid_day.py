"""
Shekel Budget App -- Transaction Service: the day matched payments were made, corrected

Flask-isolated: plain data and ORM rows in, mutations applied in place, no commit.
"""

from collections.abc import Mapping
from datetime import date

from app.models.transaction import Transaction
from app.services import status_seam
from app.services.money_moved import payments_of


def correct_days_paid(txn: Transaction, days: Mapping[int, date]) -> None:
    """Say the day he made payments of *txn*, or its money came in, where a bank line shows each.

    Each names its payment: the bank takes some bills in two charges (step#8039), each paid on a
    day of its own.

    Args:
        txn: The row, already proven the caller's by the door.
        days: The day its page posted for each payment, by the payment (``money_moved.Side.id``).
            One that is the day drawn says nothing.

    Raises:
        ValidationError: As :func:`app.services.status_seam.correct_day_paid`, a
            ``PageOutOfDate`` among them where *txn* no longer holds a payment named.
    """
    held = {payment.side.id: payment for payment in payments_of(txn)}
    for payment_id, day in days.items():
        status_seam.correct_day_paid(held.get(payment_id), txn.user_id, day)
