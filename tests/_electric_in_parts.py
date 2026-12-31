"""The bill paid in parts that several test files read: Electric, ``$120.00``, due Jan 16.

``$70.00`` of it is paid on Jan 17 and ``$50.00`` is left, read on Jan 20 (step#6239).  The
calendar is ``seed_periods``': paydays Jan 2, Jan 16, Jan 30 and fortnightly on.
"""

from datetime import date
from decimal import Decimal

from app.extensions import db
from tests._events import paid_in_part
from tests._test_helpers import add_txn

JAN_16 = date(2026, 1, 16)
JAN_17 = date(2026, 1, 17)
JAN_20 = date(2026, 1, 20)

FIFTY = Decimal("50.00")
SEVENTY = Decimal("70.00")


def electric_planned(seed_user, seed_periods):
    """The $120.00 bill due Jan 16, with nothing paid yet, committed."""
    row = add_txn(
        db.session, seed_user, seed_periods[1], "Electric", "120.00", due_date=JAN_16,
    )
    db.session.commit()
    return row


def seventy_paid(row):
    """Pay $70.00 of Electric on Jan 17, committed; Electric again."""
    paid_in_part(row, SEVENTY, on=JAN_17)
    db.session.commit()
    return row
